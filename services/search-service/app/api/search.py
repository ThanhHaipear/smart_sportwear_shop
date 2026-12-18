import asyncio
import hmac
import logging
import re
import time
from dataclasses import dataclass, field
from uuid import UUID

from fastapi.responses import JSONResponse
from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.persistence.repository import SearchRepository
from app.providers.factory import build_provider
from app.services.errors import ImagePipelineError
from app.services.image_pipeline import ImagePipeline
from app.services.query_terms import keyword_query
from app.services.retrieval_metrics import measure
from app.services.text_embeddings import TextEmbedder
from app.services.visual_pilot import pilot_image_rows, rank_pilot
from app.services.visual_regions import (
    RankedRegion, RegionBox, RegionOption, dominant_accessory_kind, narrow_accessory_ranking,
    region_kind, select_query_region, select_region_options,
)

router = APIRouter(prefix="/internal/v1", tags=["search"])
_region_inference = asyncio.Lock()


def require_token(
    x_internal_service_token: str = Header(default="", alias="X-Internal-Service-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    if not settings.internal_service_token or not hmac.compare_digest(x_internal_service_token, settings.internal_service_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal service token")


class SearchFilters(BaseModel):
    categoryId: UUID | None = None
    categorySlug: str | None = None
    brandId: UUID | None = None
    brandSlug: str | None = None
    gender: str | None = None
    sportType: str | None = None
    productType: str | None = None
    surface: str | None = None
    color: str | None = None
    size: str | None = None
    minPrice: float | None = Field(default=None, ge=0)
    maxPrice: float | None = Field(default=None, ge=0)
    discount: str | None = None
    inStockOnly: bool = True


@dataclass
class ImageMatches:
    candidates: list[dict]
    query_region: RegionBox | None = None
    region_options: list[RegionOption] = field(default_factory=list)


async def indexed_image_candidates(
    content: bytes, limit: int, settings: Settings, *, auto_region: bool = False,
) -> ImageMatches:
    repository = SearchRepository(settings)
    pilot_rows = pilot_image_rows(await repository.visual_pilot_catalog()) if settings.visual_search_pilot_v4_enabled else None
    provider = build_provider(settings)
    result = (await provider.embed_query(content)).validate_dimensions(settings.visual_embedding_dims)
    category_scores = (
        await provider.category_scores(result.vector)
        if hasattr(provider, "category_scores") else None
    )
    if pilot_rows is not None:
        full = rank_pilot(pilot_rows, result.vector, category_scores, limit)
        if not auto_region:
            return ImageMatches(full)
        full = narrow_accessory_ranking(full, category_scores)
        if _region_inference.locked():
            return ImageMatches(full)
        try:
            async with _region_inference:
                vectors = await provider.embed_query_regions(content)
                regions = []
                options = []
                for embedding in vectors:
                    scores = await provider.category_scores(embedding.vector)
                    ranked = rank_pilot(pilot_rows, embedding.vector, scores, 20)
                    if embedding.primary:
                        primary_ranked = narrow_accessory_ranking(ranked[:limit], scores)
                        regions.append(RankedRegion(embedding.box, primary_ranked, embedding.object_aligned))
                    options.append((RankedRegion(embedding.box, ranked, embedding.object_aligned, scores), embedding.kit))
            candidates, region = select_query_region(full, regions)
            return ImageMatches(candidates, region, select_region_options(
                options, primary_kind=region_kind(candidates[0]) if candidates else None,
                dominant_kind=dominant_accessory_kind(full, category_scores, focused=candidates),
            ))
        except (RuntimeError, ValueError):
            logging.getLogger(__name__).warning("Auto-region inference failed; using the full image")
            return ImageMatches(full)
    rows = await repository.image_search(result.vector, limit, category_scores)
    return ImageMatches([row for row in rows if float(row["similarity"]) >= settings.visual_min_similarity])


def get_image_candidate_search():
    return indexed_image_candidates


@router.get("/search/image/status", dependencies=[Depends(require_token)])
async def visual_search_status(settings: Settings = Depends(get_settings)) -> dict:
    if not (settings.search_enabled and settings.visual_search_enabled and settings.visual_search_pilot_v4_enabled):
        return {"available": False}
    try:
        pilot_image_rows(await SearchRepository(settings).visual_pilot_catalog())
    except Exception:
        logging.getLogger(__name__).exception("Visual pilot catalog readiness check failed")
        return {"available": False}
    return {"available": True, **({"autoRegion": True} if settings.visual_search_auto_region_enabled else {})}


class TextSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=20, ge=1, le=100)
    filters: SearchFilters = Field(default_factory=SearchFilters)


@router.post("/search", dependencies=[Depends(require_token)])
async def search_text(request: TextSearchRequest, settings: Settings = Depends(get_settings)) -> dict:
    if not settings.search_enabled:
        raise HTTPException(status_code=503, detail="Search is disabled")
    started = time.perf_counter()
    failure_stage='embedding'
    try:
        with measure("embedding"):
            vector = await TextEmbedder(settings).embed(request.query)
        failure_stage='retrieval'
        rows = await SearchRepository(settings).text_search(
            keyword_query(request.query), vector, min(400, request.page * request.limit * 2),
            request.filters.model_dump(mode="json"),
        )
    except Exception as error:
        # Never log exception text, traceback, query, filters or credentials.
        sqlstate=getattr(error,'sqlstate',None)
        safe_sqlstate=sqlstate if isinstance(sqlstate,str) and re.fullmatch(r'[A-Z0-9]{5}',sqlstate) else 'unknown'
        error_class=type(error).__name__
        safe_class=error_class if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',error_class) else 'UnknownError'
        logging.getLogger('search.failure').warning(
            'text_search_failed stage=%s error_class=%s sqlstate=%s',failure_stage,safe_class,safe_sqlstate,
        )
        raise HTTPException(status_code=503, detail="Search is temporarily unavailable") from error
    with measure("ranking_filtering"):
        start = (request.page - 1) * request.limit
        selected = rows[start:start + request.limit]
    payload = {
        "items": [{
            "productId": str(row["product_id"]),
            "keywordRank": row.get("keyword_rank"),
            "semanticRank": row.get("semantic_rank"),
            "semanticScore": row.get("semantic_score"),
            "fusionScore": float(row["fusion_score"]),
            "matchedReasons": row.get("matched_reasons") or [],
        } for row in selected],
        "total": len(rows),
        "parsedQuery": {
            "normalized": " ".join(request.query.casefold().split()),
            "semanticText": request.query,
            "category": request.filters.categorySlug,
            "brand": request.filters.brandSlug,
            "gender": request.filters.gender,
            "sportType": request.filters.sportType,
            "productType": request.filters.productType,
            "surface": request.filters.surface,
            "colorFamily": request.filters.color,
            "size": request.filters.size,
            "minPrice": request.filters.minPrice,
            "maxPrice": request.filters.maxPrice,
            "featureHints": [],
        },
        "searchMode": "HYBRID" if vector else "KEYWORD",
        "processingTimeMs": round((time.perf_counter() - started) * 1000),
        "cacheHit": False,
    }
    with measure("serialization"):
        return JSONResponse(payload)


@router.post("/search/image", dependencies=[Depends(require_token)])
async def search_image(
    image: UploadFile = File(...), limit: int = Query(default=20, ge=1, le=50),
    pilot_v4: bool = False,
    auto_region: bool = False,
    settings: Settings = Depends(get_settings),
    find_candidates=Depends(get_image_candidate_search),
) -> dict:
    if not settings.search_enabled or not settings.visual_search_enabled or (pilot_v4 and not settings.visual_search_pilot_v4_enabled):
        raise HTTPException(status_code=503, detail="Image search is disabled")
    try:
        content = await image.read(settings.max_upload_bytes + 1)
        normalized = ImagePipeline(settings).normalize(content, image.content_type)
    except ImagePipelineError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    try:
        if auto_region and pilot_v4 and settings.visual_search_auto_region_enabled:
            matches = await find_candidates(normalized.content, limit, settings, auto_region=True)
        else:
            matches = await find_candidates(normalized.content, limit, settings)
    except Exception as error:
        logging.getLogger(__name__).exception("Image search pipeline failed")
        raise HTTPException(status_code=503, detail="Image search is temporarily unavailable") from error
    return {
        "candidates": serialize_candidates(matches.candidates),
        **({"query_region": matches.query_region} if matches.query_region else {}),
        **({"query_regions": [{
            "kind": option.kind, "box": option.region.box,
            "candidates": serialize_candidates(option.region.candidates[:limit]),
        } for option in matches.region_options]} if matches.region_options else {}),
    }


def serialize_candidates(rows: list[dict]) -> list[dict]:
    return [{
        "product_id": str(row["product_id"]), "image_id": str(row["image_id"]),
        "matched_image_url": row["image_url"], "similarity": float(row["similarity"]),
        "category_group": row.get("category_group"),
    } for row in rows]
