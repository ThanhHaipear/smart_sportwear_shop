from app.retrieval.product.parser.query_parser import parse_query
from app.services.product_search_service import _search_filters
from unittest.mock import AsyncMock
import pytest
from app.services import product_search_service


def test_search_verb_is_not_the_color_purple_and_sport_uses_api_code():
    parsed = parse_query("Tôi muốn tìm áo bóng đá Argentina")
    filters = _search_filters(parsed)
    assert filters["color"] is None
    assert filters["sportType"] == "FOOTBALL"
    assert filters["productType"] == "APPAREL"


def test_explicit_purple_still_applies_a_color_filter():
    assert parse_query("tìm áo màu tím").color_family == "PURPLE"
    assert parse_query("áo tím").color_family == "PURPLE"
    assert parse_query("tim ao mau tim").color_family == "PURPLE"


@pytest.mark.asyncio
async def test_missing_catalog_facets_can_fall_back_without_losing_price_or_stock(monkeypatch):
    search = AsyncMock(side_effect=[{"items": [], "total": 0}, {"items": [{"productId": "jersey"}, {"productId": "shoe"}], "total": 2}])
    monkeypatch.setattr(product_search_service.search_api_client, "search_products", search)
    def doc(product_id, product_type):
        return {"productId": product_id, "name": product_id, "productType": product_type, "sportCodes": [],
                "variants": [{"status": "ACTIVE", "price": 500000, "availableQuantity": 1}]}
    monkeypatch.setattr(product_search_service.catalog_api_client, "get_index_documents", AsyncMock(return_value=[doc("jersey", None), doc("shoe", "FOOTWEAR")]))
    monkeypatch.setattr(product_search_service.chat_history_repository, "save_retrieval_trace", AsyncMock())
    parsed = parse_query("tìm áo Argentina dưới 700k")
    result = await product_search_service._pipeline(parsed.raw, 5, parsed)
    assert [item.productId for item in result.items] == ["jersey"]
    fallback = search.call_args_list[1].kwargs["filters"]
    assert fallback["inStockOnly"] is True
    assert fallback["maxPrice"] == 700000
    assert "productType" not in fallback


@pytest.mark.asyncio
async def test_gender_search_verifies_legacy_catalog_audience(monkeypatch):
    monkeypatch.setattr(product_search_service.settings, "RETRIEVAL_INTELLIGENCE_ENABLED", False)
    documents = [
        {"productId": "coral", "name": "Áo chạy bộ nữ Coral Flow", "description": "Áo chạy bộ nữ."},
        {"productId": "aero", "name": "Áo chạy bộ nam Aero Navy"},
        {"productId": "uni", "name": "Áo chạy bộ dài tay Uni Cloud", "description": "Áo unisex."},
        {"productId": "structured", "name": "Áo chạy bộ", "gender": "UNISEX"},
        {"productId": "unknown", "name": "Áo chạy bộ"},
        {"productId": "mismatch", "name": "Áo chạy bộ nam", "gender": "WOMEN"},
    ]
    for doc in documents:
        doc["variants"] = [{"status": "ACTIVE", "price": 429000, "availableQuantity": 16}]
    search = AsyncMock(return_value={"items": [{"productId": doc["productId"]} for doc in documents]})
    monkeypatch.setattr(product_search_service.search_api_client, "search_products", search)
    monkeypatch.setattr(product_search_service.catalog_api_client, "get_index_documents", AsyncMock(return_value=documents))
    monkeypatch.setattr(product_search_service.chat_history_repository, "save_retrieval_trace", AsyncMock())

    query = "Mình là nam, cần áo chạy bộ dưới 600 nghìn, shop gợi ý giúp nhé."
    result = await product_search_service._pipeline(query, 5)

    assert [item.productId for item in result.items] == ["aero", "uni", "structured"]
    assert result.appliedFilters.gender == "MEN"
    assert search.await_args.args == ("áo chạy bộ",)
    assert "gender" not in search.await_args.kwargs["filters"]
    assert search.await_args.kwargs["filters"]["maxPrice"] == 600000


@pytest.mark.asyncio
async def test_default_search_keeps_constraints_from_an_existing_session(monkeypatch):
    from app.graph.nodes.normalize import normalize_node

    monkeypatch.setattr(product_search_service.settings, "RETRIEVAL_INTELLIGENCE_ENABLED", False)
    query = "Mình là nam, cần áo chạy bộ dưới 600 nghìn, shop gợi ý giúp nhé."
    first = await normalize_node({"message": query})
    saved = first["parsed_query"]
    saved.pop("semantic_text")  # Existing sessions may predate the full parse snapshot.
    session = {"shopping_request": {"parsed": saved}, "last_intent": "RECOMMEND_PRODUCTS"}

    followup = await normalize_node({"message": "Ưu tiên màu xanh navy, size M nhé.", "session_context": session})
    parsed = followup["parsed_query"]

    assert parsed["gender"] == "MEN"
    assert parsed["price_max"] == 600000
    assert parsed["sport_type_hint"] == "chạy bộ"
    assert parsed["color_family"] == "BLUE"
    assert parsed["size"] == "M"
    assert parsed["semantic_text"] == parse_query(query).semantic_text

    search = AsyncMock(side_effect=[{"items": []}, {"items": [{"productId": "mixed"}, {"productId": "aero"}]}])
    monkeypatch.setattr(product_search_service.search_api_client, "search_products", search)
    navy = {"status": "ACTIVE", "size": "M", "color": "Xanh navy", "price": 429000, "availableQuantity": 16}
    documents = [
        {"productId": "mixed", "name": "Áo chạy bộ nam Mixed", "variants": [
            {**navy, "size": "L"}, {**navy, "color": "Trắng"},
        ]},
        {"productId": "aero", "name": "Áo chạy bộ nam Aero Navy", "variants": [navy]},
    ]
    monkeypatch.setattr(product_search_service.catalog_api_client, "get_index_documents", AsyncMock(return_value=documents))
    monkeypatch.setattr(product_search_service.chat_history_repository, "save_retrieval_trace", AsyncMock())

    result = await product_search_service.search(parsed["raw"], parsed_query=parsed)

    assert [item.productId for item in result.items] == ["aero"]
    assert result.items[0].totalAvailable == 16
    fallback = search.await_args.kwargs["filters"]
    assert "color" not in fallback
    assert fallback["size"] == "M" and fallback["maxPrice"] == 600000 and fallback["inStockOnly"]
