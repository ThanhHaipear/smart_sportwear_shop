import pytest

from app.retrieval.product.parser.query_parser import parse_query
from app.services import product_search_service as svc
from app.schemas.product import ProductSearchItem


@pytest.mark.parametrize("query,sort", [
    ("tìm đôi giày rẻ nhất", "price_asc"),
    ("tim doi giay re nhat", "price_asc"),
    ("giày nike giá thấp nhất", "price_asc"),
    ("áo đắt nhất", "price_desc"),
    ("áo đội tuyển Argentina", None),
])
def test_price_superlative_sets_sort(query, sort):
    assert parse_query(query).sort == sort


def test_price_superlative_is_not_a_search_keyword():
    parsed = parse_query("tìm đôi giày rẻ nhất")
    assert "nhất" not in parsed.semantic_text and "rẻ" not in parsed.semantic_text
    assert svc._keyword_text(parsed.semantic_text) == "giày"


def test_keyword_text_keeps_team_word_doi():
    assert svc._keyword_text("áo đội tuyển") == "áo đội tuyển"


def _item(name, low, high):
    return ProductSearchItem(productId=name, name=name, slug=name, category="", brandName="", priceMin=low,
                             priceMax=high, availableColors=[], availableSizes=[], totalAvailable=1, primaryImage=None, sportType=None, gender=None)


def test_rank_by_price():
    items = [_item("b", 500, 600), _item("a", 100, 900), _item("c", 300, 300)]
    assert [i.name for i in svc._rank_by_price(items, "price_asc")] == ["a", "c", "b"]
    assert [i.name for i in svc._rank_by_price(items, "price_desc")] == ["a", "b", "c"]
    assert svc._rank_by_price(items, None) == items


@pytest.mark.asyncio
async def test_empty_keyword_search_retries_with_openai_rewrite(monkeypatch):
    from app.schemas.product import ProductSearchResult, AppliedFilters
    seen = []

    async def fake_once(query, limit, parsed_query, session_id):
        seen.append((query, getattr(parsed_query, "sort", None)))
        items = [_item("x", 100, 100)] if query == "giày chạy bộ" else []
        return ProductSearchResult(items=items, total=len(items), appliedFilters=AppliedFilters(keyword=query))

    async def fake_rewrite(query):
        return "giày chạy bộ"

    monkeypatch.setattr(svc, "_search_once", fake_once)
    monkeypatch.setattr(svc.llm_rewriter, "rewrite_for_keyword_search", fake_rewrite)
    monkeypatch.setattr(svc.settings, "LLM_EXTERNAL_ENABLED", True)
    result = await svc.search("đôi giày rẻ nhất để chạy", 5)
    assert [i.name for i in result.items] == ["x"]
    assert [q for q, _ in seen] == ["đôi giày rẻ nhất để chạy", "giày chạy bộ"]
    assert seen[1][1] == "price_asc"  # ranking intent survives the rewrite
    assert result.appliedFilters.keyword == "đôi giày rẻ nhất để chạy"


@pytest.mark.asyncio
async def test_no_openai_call_when_search_has_results_or_cloud_disabled(monkeypatch):
    from app.schemas.product import ProductSearchResult, AppliedFilters
    calls = []

    async def fake_once(query, limit, parsed_query, session_id):
        return ProductSearchResult(items=[], total=0, appliedFilters=AppliedFilters(keyword=query))

    async def fake_rewrite(query):
        calls.append(query)
        return "khác"

    monkeypatch.setattr(svc, "_search_once", fake_once)
    monkeypatch.setattr(svc.llm_rewriter, "rewrite_for_keyword_search", fake_rewrite)
    monkeypatch.setattr(svc.settings, "LLM_EXTERNAL_ENABLED", False)
    await svc.search("giày", 5)
    assert calls == []
