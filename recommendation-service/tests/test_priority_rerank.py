"""Sales-priority re-ranking (docs/recommendation-priority-stock-plan.md, steps 4-5)."""
from uuid import UUID

import pytest

from app.catalog import PriorityProducts
from app.domain import Rule, priority_order, priority_slots
from app.metrics import priority_share_at_k
from app.repository import MemoryRepository
from app.schemas import ProductSnapshot
from app.service import RecommendationService
from tests.test_contracts import browser_event, client
from tests.test_interaction_metadata import SINGLE_URL, post


def uid(value): return UUID(f"00000000-0000-0000-0000-{value:012d}")


def pool(*entries):
    """Pool entries: positive number = relevant product, negative = popularity-only product."""
    return [(uid(abs(value)), value > 0) for value in entries]


def ids(candidates, order):
    return [(candidates[index][0], promoted) for index, promoted in order]


# --- priority_order (pure) -----------------------------------------------------------------------------------
@pytest.mark.parametrize(("limit", "slots"), [(1, 0), (2, 1), (5, 3), (8, 4), (10, 6), (20, 12)])
def test_at_most_sixty_percent_of_positions_are_promoted(limit, slots):
    assert priority_slots(limit) == slots


def test_no_priority_product_keeps_the_pool_prefix_unchanged():
    candidates = pool(1, 2, 3, -4, -5, -6)
    assert ids(candidates, priority_order(candidates, frozenset(), 5)) == [
        (uid(1), False), (uid(2), False), (uid(3), False), (uid(4), False), (uid(5), False)]


def test_relevant_priority_products_move_to_the_top_in_their_relevance_order():
    candidates = pool(1, 2, 3, 4, 5, 6, 7)
    order = priority_order(candidates, {uid(6), uid(3)}, 5)
    assert ids(candidates, order) == [
        (uid(3), True), (uid(6), True), (uid(1), False), (uid(2), False), (uid(4), False)]


def test_promotion_stops_at_three_of_five_positions():
    candidates = pool(1, 2, 3, 4, 5, 6, 7, 8)
    order = priority_order(candidates, {uid(4), uid(5), uid(6), uid(7), uid(8)}, 5)
    assert ids(candidates, order) == [
        (uid(4), True), (uid(5), True), (uid(6), True), (uid(1), False), (uid(2), False)]


def test_popular_priority_product_never_passes_a_relevant_one():
    candidates = pool(1, 2, -3, -4, -5)
    order = priority_order(candidates, {uid(5)}, 4)
    assert ids(candidates, order) == [(uid(1), False), (uid(2), False), (uid(5), True), (uid(3), False)]


def test_popular_priority_product_does_not_use_a_slot_when_it_cannot_be_shown():
    # Five relevant products fill all five positions, so the popular priority product (pool position 6)
    # is not shown and must not take the slot the relevant priority product 4 needs.
    candidates = pool(-9, 1, 2, 3, 4, 5, -6)
    order = priority_order(candidates, {uid(9), uid(4), uid(6)}, 5, max_share=0.2)
    assert ids(candidates, order) == [
        (uid(4), True), (uid(1), False), (uid(2), False), (uid(3), False), (uid(5), False)]


def test_priority_product_outside_the_pool_is_not_inserted():
    candidates = pool(1, 2, -3)
    assert ids(candidates, priority_order(candidates, {uid(99)}, 3)) == [
        (uid(1), False), (uid(2), False), (uid(3), False)]


# --- RecommendationService -----------------------------------------------------------------------------------
def product(value, quantity=10):
    return ProductSnapshot(id=uid(value), name=f"Product {value}", slug=f"product-{value}", availableQuantity=quantity)


def catalog_with_rules(rule_count=8, popular=(20, 21, 22)):
    """Source 1 has rules to products 2..rule_count+1, strongest first; products 20+ are popular only."""
    repository = MemoryRepository()
    targets = list(range(2, rule_count + 2))
    repository.product_by_id = {uid(v): product(v) for v in [1, *targets, *popular]}
    repository.popularity = {uid(v): 100 - v for v in popular}
    repository.rule_list = [Rule(uid(1), uid(target), .1, .9 - .05 * rank, 2.0, 5, "assoc-v1")
                            for rank, target in enumerate(targets)]
    return repository


def served(repository, limit, priorities=None, sources=frozenset({uid(1)})):
    response = RecommendationService(repository, priorities=priorities).recommend(set(sources), limit, "FREQUENTLY_BOUGHT_TOGETHER")
    return response, repository.request_log[-1]["rankingMode"]


@pytest.mark.parametrize("limit", [1, 3, 5, 8, 12])
@pytest.mark.parametrize("sources", [frozenset({uid(1)}), frozenset({uid(30)})], ids=["rules", "popular-only"])
def test_empty_priority_list_matches_normal_ranking_position_by_position(limit, sources):
    baseline, baseline_mode = served(catalog_with_rules(), limit, sources=sources)
    for priorities in (None, PriorityProducts(set).ids):
        response, mode = served(catalog_with_rules(), limit, priorities, sources=sources)
        assert [item.model_dump() for item in response.items] == [item.model_dump() for item in baseline.items]
        assert response.modelVersion == baseline.modelVersion
        assert mode == baseline_mode == "NORMAL"


def test_relevant_priority_product_beyond_the_limit_is_promoted_and_logged():
    priorities = PriorityProducts(lambda: {uid(9)}).ids   # 8th rule: outside a normal top 5
    response, mode = served(catalog_with_rules(), 5, priorities)
    assert [(item.product.id, item.algorithm) for item in response.items] == [
        (uid(9), "PRIORITY"), (uid(2), "ASSOCIATION_RULE"), (uid(3), "ASSOCIATION_RULE"),
        (uid(4), "ASSOCIATION_RULE"), (uid(5), "ASSOCIATION_RULE")]
    promoted = response.items[0]
    assert promoted.reason == "Featured by the store"
    assert promoted.confidence > 0 and promoted.score > 0   # the rule evidence is kept
    assert mode == "PRIORITY"


def test_unrelated_priority_product_stays_below_relevant_products():
    priorities = PriorityProducts(lambda: {uid(22)}).ids  # least popular, no rule with the source
    response, mode = served(catalog_with_rules(rule_count=3), 5, priorities)
    assert [(item.product.id, item.algorithm) for item in response.items] == [
        (uid(2), "ASSOCIATION_RULE"), (uid(3), "ASSOCIATION_RULE"), (uid(4), "ASSOCIATION_RULE"),
        (uid(22), "PRIORITY"), (uid(20), "POPULARITY")]
    assert mode == "PRIORITY"


def test_sold_out_priority_product_is_never_recommended():
    repository = catalog_with_rules()
    repository.product_by_id[uid(9)] = product(9, quantity=0)
    response, _ = served(repository, 5, PriorityProducts(lambda: {uid(9)}).ids)
    assert uid(9) not in {item.product.id for item in response.items}
    assert all(item.algorithm != "PRIORITY" for item in response.items)


def test_source_product_in_the_priority_list_is_not_recommended_to_itself():
    response, _ = served(catalog_with_rules(), 5, PriorityProducts(lambda: {uid(1)}).ids)
    assert uid(1) not in {item.product.id for item in response.items}


# --- API ---------------------------------------------------------------------------------------------------------
def test_api_serves_priority_items_and_accepts_their_feedback():
    repo = catalog_with_rules()
    http = client(repo, priority_ids={uid(9)}, interaction_demo_enabled=True)
    response = http.get(f"/api/v1/products/{uid(1)}/frequently-bought-together", params={"limit": 5})
    assert response.status_code == 200
    first = response.json()["items"][0]
    assert (first["product"]["id"], first["algorithm"]) == (str(uid(9)), "PRIORITY")
    assert repo.request_log[-1]["rankingMode"] == "PRIORITY"
    for event_type in ("RECOMMENDATION_IMPRESSION", "RECOMMENDATION_CLICK"):
        event = browser_event(event_type, requestId=response.json()["requestId"], productId=str(uid(9)),
                              source="PRODUCT_DETAIL_FBT", dataSource="DEMO", metadata={"position": 0, "algorithm": "PRIORITY"})
        assert post(http, SINGLE_URL, event).status_code == 202


# --- offline metric --------------------------------------------------------------------------------------------
def test_priority_share_counts_priority_positions_over_k():
    assert priority_share_at_k(["a", "p", "b", "q", "c"], {"p", "q"}, 5) == 0.4
    assert priority_share_at_k(["p"], {"p"}, 5) == 0.2          # a short list counts as misses, like precision
    assert priority_share_at_k(["a", "b"], set(), 5) == 0.0


def test_slowest_sellers_picks_least_bought_candidates_with_id_ties():
    from scripts.evaluate_offline import TrainingData, slowest_sellers
    data = TrainingData(events=[], baskets=[{"a", "b"}, {"a"}, {"c", "a"}, {"x"}], bought_by_user={}, events_by_user={})
    assert slowest_sellers(data, ["a", "b", "c", "d"], 3) == ["d", "b", "c"]
