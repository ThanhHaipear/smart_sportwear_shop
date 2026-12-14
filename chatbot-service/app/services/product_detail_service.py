from __future__ import annotations

from app.clients import catalog_api_client
from app.schemas.product import ProductDetailResult, VariantAvailabilityItem


async def get_detail(product_id: str, size_hint: str | None = None,
                     color_hint: str | None = None) -> ProductDetailResult:
    if not product_id:
        return ProductDetailResult(found=False)
    document = await catalog_api_client.get_index_document(product_id)
    if not document or document.get("status") != "ACTIVE":
        return ProductDetailResult(found=False, productId=product_id)
    variants = [VariantAvailabilityItem(
        variantId=str(row["id"]), color=row.get("color"), size=row.get("size"),
        price=float(row["price"]), available=int(row.get("availableQuantity") or 0),
        sku=row.get("sku"),
    ) for row in document.get("variants", []) if row.get("status") == "ACTIVE"]
    prices = [variant.price for variant in variants]
    images = [row["url"] for row in sorted(
        document.get("images") or [], key=lambda row: row.get("sortOrder", 0)
    ) if row.get("url")]
    extra={}
    from app.config.settings import settings
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        from app.retrieval.product.facts import public_facts
        extra=public_facts(document,[v for v in document.get('variants',[]) if v.get('status')=='ACTIVE' and v.get('availableQuantity',0)>0])
        extra.pop('description',None)
    return ProductDetailResult(
        found=True, productId=str(document["productId"]), name=document.get("name"),
        slug=document.get("slug") or str(document["productId"]), category=document.get("category"),
        brandName=document.get("brand"), sportType=(document.get("sportCodes") or [None])[0],
        gender=document.get("gender"), description=document.get("description"),
        priceMin=min(prices) if prices else None, priceMax=max(prices) if prices else None,
        variants=variants, images=images, sizeHint=size_hint, colorHint=color_hint,
        **extra,
    )
