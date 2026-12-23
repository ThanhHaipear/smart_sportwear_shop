from __future__ import annotations

import asyncio
import httpx

from app.config.settings import settings
from app.clients.retrieval_http import get_client


class CatalogApiError(RuntimeError):
    pass


def _headers() -> dict[str, str]:
    return {"X-Internal-Service-Token": settings.CATALOG_SERVICE_TOKEN}


async def get_index_document(product_id: str) -> dict | None:
    try:
        client=get_client("catalog")
        response = await client.get(
                f"{settings.CATALOG_API_BASE_URL.rstrip('/')}/internal/v1/products/{product_id}/index-document",
                headers=_headers(), timeout=settings.CATALOG_API_TIMEOUT_SECONDS,
            )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise CatalogApiError("catalog-service is unavailable") from exc


async def get_index_documents(product_ids: list[str]) -> list[dict]:
    from app.retrieval.product.request_context import current
    from app.observability.retrieval_metrics import stage,event
    import copy
    ctx=current.get()
    if ctx is None:
        with stage('hydration'):return await _fetch_index_documents(product_ids)
    ids=list(dict.fromkeys(product_ids))
    with stage('hydration_wait'):
        await ctx.lock.acquire()
    try:
        missing=[pid for pid in ids if pid not in ctx.documents]
        event('catalog_reuse',len(ids)-len(missing))
        if missing:
            with stage('hydration'):documents=await _fetch_index_documents(missing)
            by_id={str(doc['productId']):doc for doc in documents}
            for pid in missing:ctx.documents[pid]=copy.deepcopy(by_id.get(pid))
        return [copy.deepcopy(ctx.documents[pid]) for pid in ids if ctx.documents.get(pid) is not None]
    finally:ctx.lock.release()


async def _fetch_index_documents(product_ids: list[str]) -> list[dict]:
    ids=list(dict.fromkeys(product_ids))
    if not ids:return []
    if not settings.CATALOG_BATCH_INDEX_ENABLED:
        results=await asyncio.gather(*(get_index_document(pid) for pid in ids),return_exceptions=True)
        return [item for item in results if isinstance(item,dict)]
    client=get_client("catalog")
    documents=[]
    for start in range(0,len(ids),20):
        chunk=ids[start:start+20]
        try:
            response=await client.post(f"{settings.CATALOG_API_BASE_URL.rstrip('/')}/internal/v1/products/index-documents",
                headers=_headers(),json={"productIds":chunk},timeout=settings.CATALOG_API_TIMEOUT_SECONDS)
            if response.status_code==404:
                # Rolling upgrades: older Catalog nodes keep the existing single-item contract.
                results=await asyncio.gather(*(get_index_document(pid) for pid in chunk),return_exceptions=True)
                documents.extend(item for item in results if isinstance(item,dict))
                continue
            response.raise_for_status()
            body=response.json()
            if not isinstance(body,list):raise ValueError("Invalid catalog batch")
            documents.extend(body)
        except (httpx.HTTPError,ValueError) as exc:
            raise CatalogApiError("catalog-service is unavailable") from exc
    return documents



async def get_public_detail(product_id: str) -> dict | None:
    try:
        client=get_client("catalog")
        response = await client.get(
                f"{settings.CATALOG_API_BASE_URL.rstrip('/')}/api/v1/products/{product_id}",timeout=settings.CATALOG_API_TIMEOUT_SECONDS
            )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        body = response.json()
        return body.get("data") if isinstance(body, dict) else None
    except (httpx.HTTPError, ValueError) as exc:
        raise CatalogApiError("catalog-service is unavailable") from exc


async def get_products_by_price(category_slug: str, page: int, limit: int = 20, *, order: str = 'asc') -> dict:
    """Fetch Catalog's authoritative public price ordering for a category."""
    try:
        response = await get_client('catalog').get(
            f"{settings.CATALOG_API_BASE_URL.rstrip('/')}/api/v1/products",
            params={'categorySlug': category_slug, 'sort': f'price_{order}', 'page': page, 'limit': limit},
            timeout=settings.CATALOG_API_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        body = response.json()
        if not isinstance(body.get('data'), list) or not isinstance(body.get('meta'), dict):
            raise ValueError('Invalid Catalog product listing')
        return body
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        raise CatalogApiError('catalog-service is unavailable') from exc


async def ready() -> bool:
    try:
        client=get_client("catalog")
        response = await client.get(
                f"{settings.CATALOG_API_BASE_URL.rstrip('/')}/actuator/health",timeout=settings.CATALOG_API_TIMEOUT_SECONDS
            )
        return response.status_code == 200
    except httpx.HTTPError:
        return False
