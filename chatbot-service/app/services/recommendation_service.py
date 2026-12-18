from __future__ import annotations

import logging
import re
from dataclasses import replace

from app.clients.catalog_api_client import CatalogApiError, get_public_detail
from app.clients.recommendation_api_client import RecommendationApiError, get_product_recommendations
from app.schemas.product import RecommendedProductItem, RecommendationResult
from app.config.settings import settings

logger = logging.getLogger(__name__)

# recommendation-service tags every item with the layer that produced it.
REASONS = {
    "ASSOCIATION_RULE": "Thường được mua cùng",
    "SIMILAR_CONTENT": "Hợp với sản phẩm bạn đang xem",
    "POPULARITY": "Đang được nhiều người mua",
    "PRIORITY": "Cửa hàng đang ưu tiên giới thiệu",
}


def _related_item(row: dict) -> RecommendedProductItem:
    return RecommendedProductItem(
        productId=str(row["id"]), name=row.get("name") or "", slug=row.get("slug") or str(row["id"]),
        categoryName=(row.get("category") or {}).get("name"),
        priceMin=float(row["minPrice"]) if row.get("minPrice") is not None else None,
        primaryImage=row.get("thumbnail"), reason="Sản phẩm liên quan",
    )


def _recommended_item(item: dict) -> RecommendedProductItem:
    product = item.get("product") or {}
    return RecommendedProductItem(
        productId=str(product["id"]), name=product.get("name") or "", slug=product.get("slug") or str(product["id"]),
        priceMin=float(product["minPrice"]) if product.get("minPrice") is not None else None,
        primaryImage=product.get("thumbnail") or product.get("thumbnailUrl"),
        reason=REASONS.get(item.get("algorithm") or "", "Sản phẩm liên quan"),
    )


async def recommend_related(product_id: str, limit: int = 4, query: str = "") -> RecommendationResult:
    if not product_id:
        return RecommendationResult(items=[], basedOnProductId=None, mode="related",
                                    error="Bạn muốn tìm mẫu tương tự sản phẩm nào? Bạn có thể tìm theo tên mẫu rồi chọn sản phẩm để mình dựa vào đó gợi ý.")
    try:
        body = await get_product_recommendations(product_id, limit)
        candidates = [item for item in (body or {}).get("items") or [] if item.get("product")]
        if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
            reasons = {
                str(item["product"]["id"]): REASONS.get(item.get("algorithm") or "", "Sản phẩm liên quan")
                for item in candidates
            }
            items = await _verify_related(list(reasons), query, limit, reasons)
        else:
            items = [_recommended_item(item) for item in candidates]
        if items:
            return RecommendationResult(items=items[:limit], basedOnProductId=product_id, mode="related",
                                        requestId=str(body["requestId"]) if body.get("requestId") else None)
    except (RecommendationApiError, CatalogApiError, KeyError, TypeError, ValueError) as exc:
        logger.warning("related recommendations fell back to catalog: %s", exc)
    # Fallback: the Catalog detail's relatedProducts (behaviour before recommendation-service was wired in).
    try:
        detail = await get_public_detail(product_id)
    except CatalogApiError:
        return RecommendationResult(items=[], basedOnProductId=product_id, mode="related",
                                    error="Chưa lấy được gợi ý, bạn thử lại sau nhé.")
    rows = (detail or {}).get("relatedProducts") or []
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        try:
            items = await _verify_related([str(row["id"]) for row in rows[:20]], query, limit)
        except CatalogApiError:
            return RecommendationResult(items=[], basedOnProductId=product_id, mode="related",
                                        error="Chưa xác minh được sản phẩm gợi ý, bạn thử lại sau nhé.")
        return RecommendationResult(items=items, basedOnProductId=product_id, mode="related")
    return RecommendationResult(items=[_related_item(row) for row in rows[:limit]],
                                basedOnProductId=product_id, mode="related")


async def _verify_related(product_ids: list[str], query: str, limit: int,
                          reasons: dict[str, str] | None = None) -> list[RecommendedProductItem]:
    from app.clients.catalog_api_client import get_index_documents
    from app.retrieval.product.parser.query_parser import normalize_text, parse_query
    from app.services.product_search_service import verified_item

    if not product_ids:
        return []
    documents = await get_index_documents(list(dict.fromkeys(product_ids)))
    parsed = parse_query(query or "sản phẩm")
    remaining = normalize_text(parsed.semantic_text)
    for phrase in ("gợi ý", "tương tự", "liên quan", "giống mẫu", "giống cái này", "cùng loại",
                   "mẫu này", "mẫu đó", "mẫu khác", "mẫu", "sản phẩm này", "sản phẩm", "cái này"):
        remaining = re.sub(rf"\b{re.escape(normalize_text(phrase))}\b", " ", remaining)
    parsed = replace(parsed, semantic_text=" ".join(remaining.split()))
    items = [_verified_recommendation(item) for doc in documents
             if (item := verified_item(doc, parsed)) is not None][:limit]
    return [item.model_copy(update={"reason": reasons.get(item.productId, item.reason)})
            for item in items] if reasons else items


async def recommend_by_need(query: str, limit: int = 4) -> RecommendationResult:
    from app.services.product_search_service import search
    result = await search(query, limit=limit)
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        return RecommendationResult(items=[_verified_recommendation(item) for item in result.items],
            basedOnProductId=None,mode='need_based',error=result.clarification)
    items = [RecommendedProductItem(
        productId=item.productId, name=item.name, slug=item.slug,
        categoryName=item.category, sportType=item.sportType, priceMin=item.priceMin,
        primaryImage=item.primaryImage, reason="Phù hợp theo nhu cầu",
    ) for item in result.items]
    return RecommendationResult(items=items, basedOnProductId=None, mode="need_based")


def _verified_recommendation(item):
    values=item.model_dump()
    return RecommendedProductItem(**values,categoryName=item.category,reason='Dựa trên thông tin sản phẩm đã kiểm tra')
