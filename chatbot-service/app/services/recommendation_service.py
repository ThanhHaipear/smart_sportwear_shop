from __future__ import annotations

from app.clients.catalog_api_client import get_public_detail
from app.schemas.product import RecommendedProductItem, RecommendationResult
from app.config.settings import settings


def _related_item(row: dict) -> RecommendedProductItem:
    return RecommendedProductItem(
        productId=str(row["id"]), name=row.get("name") or "", slug=row.get("slug") or str(row["id"]),
        categoryName=(row.get("category") or {}).get("name"),
        priceMin=float(row["minPrice"]) if row.get("minPrice") is not None else None,
        primaryImage=row.get("thumbnail"), reason="Sản phẩm liên quan",
    )


async def recommend_related(product_id: str, limit: int = 4, query: str = '') -> RecommendationResult:
    if not product_id:
        return RecommendationResult(items=[], basedOnProductId=None, mode="related",
                                    error="Bạn chưa chọn sản phẩm nào.")
    detail = await get_public_detail(product_id)
    rows = (detail or {}).get("relatedProducts") or []
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        from app.clients.catalog_api_client import get_index_documents
        from app.services.product_search_service import verified_item
        from app.retrieval.product.parser.query_parser import parse_query
        docs=await get_index_documents(list(dict.fromkeys(str(row['id']) for row in rows[:20])))
        parsed=parse_query(query or 'sản phẩm')
        import re
        from dataclasses import replace
        from app.retrieval.product.parser.query_parser import normalize_text
        remaining=normalize_text(parsed.semantic_text)
        for phrase in ('gợi ý','tương tự','liên quan','giống mẫu','mẫu này','mẫu đó','sản phẩm này','sản phẩm','cái này'):
            remaining=re.sub(rf'\b{re.escape(normalize_text(phrase))}\b',' ',remaining)
        parsed=replace(parsed,semantic_text=' '.join(remaining.split()))
        items=[_verified_recommendation(item) for doc in docs if (item:=verified_item(doc,parsed)) is not None][:limit]
        return RecommendationResult(items=items,basedOnProductId=product_id,mode='related')
    return RecommendationResult(items=[_related_item(row) for row in rows[:limit]],
                                basedOnProductId=product_id, mode="related")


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
