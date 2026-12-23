from __future__ import annotations

import time
from dataclasses import fields, replace

from app.clients import catalog_api_client, search_api_client
from app.db import chat_history_repository
from app.retrieval.product.facts import matches_gender
from app.retrieval.product.parser.query_parser import ParsedQuery, parse_query, normalize_text
from app.retrieval.product.query_rewrite import llm_rewriter
from app.retrieval.product.query_rewrite.ambiguity_detector import needs_pre_retrieval_rewrite
from app.retrieval.product.understanding import search_text, shopping_content
from app.schemas.product import AppliedFilters, ProductSearchItem, ProductSearchResult
from app.config.settings import settings

_LIMIT = 5


def _search_filters(parsed: ParsedQuery) -> dict:
    sports = {"bóng đá": "FOOTBALL", "chạy bộ": "RUNNING", "bóng rổ": "BASKETBALL", "bơi lội": "SWIMMING", "cầu lông": "BADMINTON", "đạp xe": "CYCLING", "leo núi": "HIKING", "yoga": "YOGA", "gym": "GYM", "tennis": "TENNIS"}
    return {
        "brandSlug": normalize_text(parsed.brand).replace(" ", "-") if parsed.brand else None,
        "gender": parsed.gender,
        "sportType": sports.get(parsed.sport_type_hint, parsed.sport_type_hint),
        "productType": parsed.product_type,
        "surface": parsed.surface,
        "color": parsed.color_family or parsed.color,
        "size": parsed.size,
        "minPrice": parsed.price_min,
        "maxPrice": parsed.price_max,
        "inStockOnly": True,
    }


def _to_item(document: dict, filters: dict | None = None) -> ProductSearchItem | None:
    filters = filters or {}
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        from app.retrieval.product.facts import variant_matches, public_facts
        variants=[v for v in document.get('variants',[]) if variant_matches(v,filters,filters.get('excludedColors',[]))]
    else:
        variants = None
    variants = variants if variants is not None else [v for v in document.get("variants", [])
                if v.get("status") == "ACTIVE" and int(v.get("availableQuantity") or 0) > 0
                and (not filters.get("size") or normalize_text(str(v.get("size") or "")) == normalize_text(str(filters["size"])))
                and (not filters.get("color") or _color_matches(v.get("color") or "", filters["color"]))
                and (filters.get("minPrice") is None or float(v["price"]) >= filters["minPrice"])
                and (filters.get("maxPrice") is None or float(v["price"]) <= filters["maxPrice"])]
    if not variants:
        return None
    prices = [float(v["price"]) for v in variants]
    images = sorted(document.get("images") or [], key=lambda image: image.get("sortOrder", 0))
    return ProductSearchItem(
        productId=str(document["productId"]), name=document.get("name") or "",
        slug=document.get("slug") or str(document["productId"]),
        category=document.get("category") or "", brandName=document.get("brand") or "",
        sportType=(document.get("sportCodes") or [None])[0], gender=document.get("gender"),
        priceMin=min(prices), priceMax=max(prices),
        availableColors=sorted({v["color"] for v in variants if v.get("color")}),
        availableSizes=sorted({v["size"] for v in variants if v.get("size")}),
        totalAvailable=sum(int(v.get("availableQuantity") or 0) for v in variants),
        primaryImage=images[0].get("url") if images else None,
        **(public_facts(document,variants) if settings.RETRIEVAL_INTELLIGENCE_ENABLED else {}),
    )


async def search_price_rank(query: str, category_slug: str, order: str, parsed_query: dict | None = None) -> ProductSearchResult:
    """Rank products by their lowest matching in-stock retail price."""
    from app.retrieval.product.parser.query_parser import _without_terms
    from app.services.shopping_clarification import PRICE_RANK_TERMS

    parsed = parse_query(query)
    if parsed_query:
        names = {field.name for field in fields(ParsedQuery)}
        parsed = replace(parsed, **{key: value for key, value in parsed_query.items() if key in names})
    # Ranking words and counting nouns convey the request, not product identity.
    semantic = shopping_content(_without_terms(parsed.semantic_text, [
        *PRICE_RANK_TERMS, 'doi', 'chiec', 'cai', 'mau', 'san pham',
        'hien tai', 'bay gio', 'cua shop', 'trong shop', 'dang ban', 'hien co',
    ]))
    parsed = replace(parsed, semantic_text=semantic, keyword=normalize_text(semantic))
    filters = AppliedFilters(keyword=query, productType=parsed.product_type,
                             sportType=parsed.sport_type_hint, gender=parsed.gender,
                             priceMin=parsed.price_min, priceMax=parsed.price_max)
    if parsed.unsupported_constraints:
        return ProductSearchResult(items=[], total=0, appliedFilters=filters,
                                   clarification='; '.join(parsed.unsupported_constraints))

    ascending = order == 'asc'
    best = None
    page = 1
    while True:
        listing = await catalog_api_client.get_products_by_price(category_slug, page, order=order)
        for card in listing['data']:
            # Catalog is ordered by the lowest effective price across active
            # variants; this is a lower bound even when that variant is sold out.
            lower_bound = card.get('minPrice')
            if lower_bound is None:
                continue
            if ascending and best is not None and lower_bound >= best.priceMin:
                return ProductSearchResult(items=[best], total=1, appliedFilters=filters)
            # Descending card order uses the minimum active variant price. An
            # out-of-stock cheap variant can hide a more expensive in-stock
            # product later in the listing, so only the card maximum can prune it.
            if not ascending and best is not None and card.get('maxPrice') is not None and card['maxPrice'] <= best.priceMin:
                continue
            if not card.get('availableQuantity'):
                continue
            detail = await catalog_api_client.get_public_detail(str(card['id']))
            if not detail:
                continue
            # The public detail endpoint supplies promotion-adjusted prices and
            # stock on each variant. Adapt its fields to the shared verifier.
            document = {
                **detail, 'productId': str(detail['id']),
                'brand': (detail.get('brand') or {}).get('name'),
                'category': (detail.get('category') or {}).get('name'),
                'sportCodes': (detail.get('attributes') or {}).get('sportCodes') or [detail.get('sportType')],
                'images': [{**image, 'url': image.get('imageUrl')} for image in detail.get('images', [])],
            }
            item = verified_item(document, parsed)
            if item is not None and (best is None or (item.priceMin < best.priceMin if ascending else item.priceMin > best.priceMin)):
                best = item
                if ascending and best.priceMin <= lower_bound:
                    return ProductSearchResult(items=[best], total=1, appliedFilters=filters)
        if page >= listing['meta']['totalPages'] or not listing['data']:
            break
        page += 1
    return ProductSearchResult(items=[best] if best else [], total=int(best is not None), appliedFilters=filters)


async def search(query: str, limit: int = _LIMIT,
                 parsed_query: ParsedQuery | dict | None = None,
                 session_id: str | None = None) -> ProductSearchResult:
    """RAG retrieval through Search API, enriched only through Catalog API."""
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        return await intelligent_search(query,limit,parsed_query,session_id)
    parsed = parsed_query if isinstance(parsed_query, ParsedQuery) else parse_query(query)
    if isinstance(parsed_query, dict):
        names = {field.name for field in fields(ParsedQuery)} - {"raw", "normalized"}
        parsed = replace(parsed, **{key: value for key, value in parsed_query.items() if key in names})
    if needs_pre_retrieval_rewrite(query, parsed):
        rewritten = await llm_rewriter.rewrite_ambiguous_need(query)
        if rewritten.strip().casefold() != query.strip().casefold():
            return await _pipeline(rewritten, limit, parsed, session_id=session_id)
    return await _pipeline(query, limit, parsed, session_id=session_id)


async def intelligent_candidates(query,limit=30,parsed=None,*,recovery=False):
    from app.retrieval.product.understanding import search_text
    parsed=parsed or parse_query(query)
    if parsed.unsupported_constraints:return [],parsed
    filters=_search_filters(parsed)
    # Color/classification legacy metadata is incomplete. Generate candidates
    # with stable facets, then enforce EVERY constraint against fresh Catalog.
    stable={k:v for k,v in filters.items() if k in {'brandSlug','size','minPrice','maxPrice','inStockOnly'}}
    # Search stock is advisory. Current availability is mandatory at Catalog.
    stable['inStockOnly']=False
    if recovery:stable={k:v for k,v in stable.items() if k in {'brandSlug','inStockOnly'}}
    from app.observability.retrieval_metrics import stage,event
    with stage('candidate_search'):
        response=await search_api_client.search_products(search_text(parsed),limit=min(80,limit),filters=stable)
    ids=list(dict.fromkeys(str(i['productId']) for i in response.get('items',[])))
    ids=ids[:min(80,limit)]
    event('candidates',len(ids))
    if len(ids)>=min(80,limit):event('truncated')
    return ids,parsed


def verified_item(document,parsed):
    from app.retrieval.product.facts import matches,safe_text
    from app.observability.retrieval_metrics import stage,event
    with stage('validation'):
        item=None
        if safe_text(document.get('name'),200) and matches(document,parsed):
            item=_to_item(document,{**_search_filters(parsed),'excludedColors':parsed.excluded_colors})
    if item is None:event('validation_reject')
    return item


async def intelligent_search(query,limit=5,parsed_query=None,session_id=None):
    complete_keys={'raw','normalized','keyword','semantic_text','required_features','excluded_colors','unsupported_constraints'}
    if isinstance(parsed_query,ParsedQuery) and parsed_query.raw==query:
        parsed=parsed_query
    elif isinstance(parsed_query,dict) and complete_keys<=set(parsed_query) and parsed_query['raw']==query:
        names={field.name for field in fields(ParsedQuery)}
        parsed=ParsedQuery(**{key:value for key,value in parsed_query.items() if key in names})
    else:
        parsed=parse_query(query)
    if parsed_query:
        values=vars(parsed_query) if isinstance(parsed_query,ParsedQuery) else parsed_query
        names={field.name for field in fields(ParsedQuery)}-{'raw','normalized','keyword','semantic_text'}
        parsed=replace(parsed,**{key:value for key,value in values.items() if key in names and value is not None})
    primary_limit=min(40,max(20,limit*3))
    ids,parsed=await intelligent_candidates(query,primary_limit,parsed)
    documents=await catalog_api_client.get_index_documents(ids)
    by_id={str(d['productId']):d for d in documents}
    items=[item for pid in ids if pid in by_id and (item:=verified_item(by_id[pid],parsed)) is not None][:min(limit,20)]
    hard=parsed.size is not None or parsed.price_min is not None or parsed.price_max is not None
    if not parsed.unsupported_constraints and ((not items and hard) or (len(ids)>=primary_limit and len(items)<limit)):
        from app.observability.retrieval_metrics import event
        event('recovery')
        more,_=await intelligent_candidates(query,80,parsed,recovery=True)
        more=[pid for pid in more if pid not in by_id][:max(0,80-len(by_id))]
        recovered=await catalog_api_client.get_index_documents(more)
        items.extend(item for doc in recovered if (item:=verified_item(doc,parsed)) is not None)
        items=items[:min(limit,20)]
    if not items:
        from app.observability.retrieval_metrics import event
        event('empty')
    clarification='; '.join(parsed.unsupported_constraints) or None
    if clarification and 'Khoảng giá tối thiểu lớn hơn tối đa' in clarification:
        clarification+='. Bạn muốn thay đổi mức giá tối thiểu hay tối đa để mình tìm lại?'
    return ProductSearchResult(items=items,total=len(items),appliedFilters=AppliedFilters(
        keyword=query,productType=parsed.product_type,sportType=parsed.sport_type_hint,gender=parsed.gender,
        priceMin=parsed.price_min,priceMax=parsed.price_max),
        clarification=clarification)


async def _pipeline(query: str, limit: int, parsed: ParsedQuery | None = None,
                    session_id: str | None = None) -> ProductSearchResult:
    started = time.perf_counter()
    parsed = parsed or parse_query(query)
    filters = _search_filters(parsed)
    retrieval = parsed if parsed.raw == query else parse_query(query)
    # Size/color/budget are facets, not mandatory literal words in a product name.
    retrieval_query = shopping_content(retrieval.semantic_text) or retrieval.semantic_text
    candidate_filters = filters.copy()
    candidate_limit = limit
    if parsed.gender:
        retrieval_query = search_text(retrieval)
        # The index omits gender on some legacy products; verify the audience against Catalog.
        candidate_filters.pop("gender", None)
        candidate_limit = max(limit, 20)
    response = await search_api_client.search_products(retrieval_query, limit=candidate_limit, filters=candidate_filters)
    fallback_facets = {"productType", "sportType", "color"}
    if not response.get("items") and any(candidate_filters.get(facet) for facet in fallback_facets):
        # Legacy records can lack indexed classification or color. Catalog still
        # verifies known classifications and matches color, stock, size and price on one variant.
        relaxed = {key: value for key, value in candidate_filters.items() if key not in fallback_facets}
        response = await search_api_client.search_products(retrieval_query, limit=candidate_limit, filters=relaxed)
    candidate_ids = [str(item["productId"]) for item in response.get("items", [])]
    documents = await catalog_api_client.get_index_documents(candidate_ids)
    by_id = {str(document["productId"]): document for document in documents}
    items = [item for product_id in candidate_ids
             if product_id in by_id and _matches_known_classification(by_id[product_id], filters)
             and _matches_request(by_id[product_id], parsed)
             and (item := _to_item(by_id[product_id], filters)) is not None][:limit]
    await chat_history_repository.save_retrieval_trace(
        session_id, query, candidate_ids, response.get("searchMode"),
        round((time.perf_counter() - started) * 1000),
    )
    return ProductSearchResult(
        items=items, total=len(items),
        appliedFilters=AppliedFilters(
            keyword=query, productType=parsed.product_type, sportType=parsed.sport_type_hint,
            gender=parsed.gender, priceMin=parsed.price_min, priceMax=parsed.price_max,
        ),
    )


def _matches_known_classification(document: dict, filters: dict) -> bool:
    product_type = document.get("productType")
    if product_type and filters.get("productType") and product_type != filters["productType"]:
        return False
    sports = document.get("sportCodes") or []
    if sports and filters.get("sportType") and filters["sportType"] not in sports:
        return False
    return True


def _color_matches(actual: str, expected: str) -> bool:
    actual_family = parse_query("màu " + actual).color_family
    return (actual_family or normalize_text(actual)) == (parse_query("màu " + expected).color_family or normalize_text(expected))


def _matches_request(document: dict, parsed: ParsedQuery) -> bool:
    """Revalidate indexed candidates against fresh Catalog data, including legacy facets."""
    if document.get("status") and document["status"] != "ACTIVE":
        return False
    if parsed.brand and normalize_text(document.get("brand") or "").replace("-", " ") != normalize_text(parsed.brand).replace("-", " "):
        return False
    if parsed.gender and not matches_gender(document, parsed.gender):
        return False
    # APPAREL alone does not distinguish a shirt from trousers; missing facets
    # must not make a shoe or sock a valid answer to a shirt request.
    import re
    text = normalize_text(parsed.raw)
    target = normalize_text(" ".join(str(document.get(k) or "") for k in ("name", "category")))
    nouns = [
        (r"\bao\b|\bjersey\b|\bshirt\b", r"\bao\b|\bjersey\b|\bshirt\b|\btee\b"),
        (r"\bquan\b", r"\bquan\b|\bshorts?\b|\bpants?\b|\bleggings?\b"),
        (r"\bgiay\b", r"\bgiay\b|\bshoes?\b|\bboots?\b|\bsneakers?\b"),
        (r"\b(?:tat|vo)\b", r"\b(?:tat|vo|socks?)\b"),
    ]
    requested = [pattern for query_pattern, pattern in nouns if re.search(query_pattern, text)]
    return not requested or any(re.search(pattern, target) for pattern in requested)
