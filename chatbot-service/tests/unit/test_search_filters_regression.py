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
