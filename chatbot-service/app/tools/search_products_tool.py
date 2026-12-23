from __future__ import annotations

from dataclasses import asdict
from typing import Any
from app.config.settings import settings
from app.retrieval.product.parser.query_parser import normalize_text, parse_query
from app.retrieval.product.understanding import search_text
from app.tools.registry import ToolDefinition
from app.services import product_search_service

DEFINITION = ToolDefinition(
    name="search_products",
    description="Tìm sản phẩm theo từ khóa, danh mục, thể thao, giới tính, khoảng giá.",
    capability="product_search",
    requires_auth=False,
    requires_confirmation=False,
    input_schema={"query": "string"},
)


async def run(args: dict[str, Any]) -> dict[str, Any]:
    query = args.get("query", "")
    parsed = args.get('parsed_query')
    session_id = args.get('_session_id')
    category = order = None
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        from app.services.shopping_clarification import price_rank_category, price_rank_order
        category = price_rank_category(query)
        order = price_rank_order(query)
    rank_fields = {'priceRank': 'lowest' if order == 'asc' else 'highest'} if category else {}
    if category:
        result = await product_search_service.search_price_rank(query, category, order, parsed)
    else:
        result = await product_search_service.search(query, parsed_query=parsed, session_id=session_id)
    if result.items or result.clarification or args.get('understood') or not settings.RETRIEVAL_INTELLIGENCE_ENABLED:
        return {**result.model_dump(), **rank_fields}

    original = parse_query(query)
    lexical = normalize_text(search_text(original))
    # An explicit price/size/color filter with no ambiguous identity is a
    # valid empty result, not an instruction to reinterpret the constraints.
    filters = {**asdict(original), **(parsed or {})}
    if len(lexical.split()) < 2 and any(filters.get(field) is not None for field in (
        'size', 'color_family', 'price_min', 'price_max',
    )):
        return {**result.model_dump(), **rank_fields}
    from app.services.shopping_understanding import understand

    interpreted = await understand({'message': query}, {'intent': 'PRODUCT_SEARCH', 'intent_confidence': .95}, recover_search=True)
    decision = interpreted.get('shopping_understanding') or {}
    keyword = decision.get('keyword')
    if (decision.get('intent') == 'PRODUCT_SEARCH' and decision.get('scope') == 'new'
        and keyword and normalize_text(keyword) != lexical
        and not decision['clear_fields'] and not any(value is not None for value in decision['changes'].values())):
        # Reuse the caller's constraints and Catalog verification. Only the
        # verbatim identity extracted from the request is used for the retry.
        revised = {**asdict(original), **(parsed or {}), 'keyword': keyword, 'semantic_text': keyword}
        if category:
            result = await product_search_service.search_price_rank(query, category, order, revised)
        else:
            result = await product_search_service.search(query, parsed_query=revised, session_id=session_id)
    elif decision.get('intent') == 'SHOPPING_CLARIFY' and not any(filters.get(field) for field in (
        'product_type', 'brand', 'sport_type_hint',
    )):
        result = result.model_copy(update={
            'clarification': 'Bạn muốn tìm loại sản phẩm nào, chẳng hạn áo, quần hay giày? Cho mình thêm tên mẫu hoặc nhu cầu sử dụng để tìm đúng hơn nhé.',
        })
    return {**result.model_dump(), **rank_fields}
