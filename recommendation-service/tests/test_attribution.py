"""Feedback is only counted for the list that was served: forged, foreign and repeated events are refused."""
from uuid import uuid4

import pytest

from app.funnel import funnel
from app.repository import MemoryRepository
from tests.test_contracts import BATCH_URL, browser_event, client, serve

URL = "/api/v1/recommendations/interactions"
IMPRESSION, CLICK, CART = "RECOMMENDATION_IMPRESSION", "RECOMMENDATION_CLICK", "ADD_TO_CART"


def event(event_type, request_id, product_id, **fields):
    source = "PRODUCT_DETAIL" if event_type == CART else "PRODUCT_DETAIL_FBT"
    return browser_event(event_type, requestId=request_id, productId=product_id, **({"source": source} | fields))


@pytest.fixture
def shop():
    repo = MemoryRepository()
    request_id, products = serve(repo)
    return repo, client(repo), request_id, products


def rejected(response, reason):
    assert response.status_code == 422, response.json()
    assert reason in response.json()["detail"]


@pytest.mark.parametrize("event_type", [IMPRESSION, CLICK, CART])
def test_unknown_request_id_is_refused(shop, event_type):
    repo, http, _, products = shop
    rejected(http.post(URL, json=event(event_type, str(uuid4()), products[0])), "does not match a served")
    assert repo.interactions == []


@pytest.mark.parametrize("event_type", [IMPRESSION, CLICK, CART])
def test_product_outside_the_served_list_is_refused(shop, event_type):
    repo, http, request_id, _ = shop
    rejected(http.post(URL, json=event(event_type, request_id, str(uuid4()))), "not part of this recommendation")
    assert repo.interactions == []


def test_source_must_match_the_served_block(shop):
    _, http, request_id, products = shop
    rejected(http.post(URL, json=event(CLICK, request_id, products[0], source="CART_RECOMMENDATION")), "source")


def test_guest_list_is_bound_to_the_first_session(shop):
    repo, http, request_id, products = shop
    assert http.post(URL, json=event(IMPRESSION, request_id, products[0])).status_code == 202
    for event_type in (IMPRESSION, CLICK, CART):
        rejected(http.post(URL, json=event(event_type, request_id, products[1], anonymousId="intruder-0001")),
                 "another session")
    assert len(repo.interactions) == 1


def test_account_list_belongs_to_that_account():
    repo = MemoryRepository(); http = client(repo); owner = str(uuid4())
    request_id, products = serve(repo, user_ref=owner)
    click = event(CLICK, request_id, products[0])
    rejected(http.post(URL, json=click), "another user")
    rejected(http.post(URL, json=click, headers={"X-User-Id": str(uuid4())}), "another user")
    assert http.post(URL, json=click, headers={"X-User-Id": owner}).json()["accepted"] is True


@pytest.mark.parametrize("anonymous_id", [None, "shared-browser"])
def test_account_list_rejects_other_account_after_owner_feedback(anonymous_id):
    repo = MemoryRepository()
    http = client(repo)
    owner, intruder = str(uuid4()), str(uuid4())
    request_id, products = serve(repo, user_ref=owner)
    first = event(IMPRESSION, request_id, products[0], anonymousId=anonymous_id, userRef=owner)
    assert http.post(URL, json=first, headers={"X-User-Id": owner}).json()["accepted"] is True
    foreign = event(CLICK, request_id, products[0], anonymousId=anonymous_id, userRef=intruder)
    rejected(http.post(URL, json=foreign, headers={"X-User-Id": intruder}), "another user")
    assert len(repo.interactions) == 1


def test_guest_list_cannot_be_claimed_by_two_authenticated_accounts():
    repo = MemoryRepository()
    http = client(repo)
    request_id, products = serve(repo)
    owner, intruder = str(uuid4()), str(uuid4())
    first = event(IMPRESSION, request_id, products[0], anonymousId=None, userRef=owner)
    assert http.post(URL, json=first, headers={"X-User-Id": owner}).json()["accepted"] is True
    foreign = event(CLICK, request_id, products[0], anonymousId=None, userRef=intruder)
    rejected(http.post(URL, json=foreign, headers={"X-User-Id": intruder}), "another user")


def test_demo_and_real_feedback_are_deduplicated_independently():
    repo = MemoryRepository()
    http = client(repo, interaction_demo_enabled=True)
    request_id, products = serve(repo)
    product = products[0]
    for data_source in ("DEMO", "REAL"):
        impression = event(IMPRESSION, request_id, product, dataSource=data_source)
        assert http.post(URL, json=impression).json()["accepted"] is True
        duplicate = event(IMPRESSION, request_id, product, dataSource=data_source)
        assert http.post(URL, json=duplicate).json()["accepted"] is False
    assert http.post(URL, json=event(CLICK, request_id, product, dataSource="DEMO")).json()["accepted"] is True
    assert http.post(URL, json=event(CART, request_id, product, dataSource="REAL")).json()["accepted"] is True
    assert repo.interactions[-1].request_id is None
    assert repo.recommendation_funnel("DEMO")[0]["clicks"] == 1
    assert repo.recommendation_funnel("REAL")[0]["clicks"] == 0


@pytest.mark.parametrize("event_type", [IMPRESSION, CLICK])
def test_repeated_feedback_is_stored_once(shop, event_type):
    repo, http, request_id, products = shop
    first = http.post(URL, json=event(event_type, request_id, products[0]))
    again = http.post(URL, json=event(event_type, request_id, products[0]))  # new eventId, same fact
    assert (first.json()["accepted"], again.status_code, again.json()["accepted"]) == (True, 202, False)
    assert len(repo.interactions) == 1


def test_repeated_feedback_inside_one_batch_is_stored_once(shop):
    repo, http, request_id, products = shop
    batch = [event(IMPRESSION, request_id, products[0]) for _ in range(3)] + [event(IMPRESSION, request_id, products[1])]
    body = http.post(BATCH_URL, json={"events": batch}).json()
    assert (body["accepted"], body["duplicates"], len(repo.interactions)) == (2, 2, 2)


def test_one_forged_event_rejects_the_whole_batch(shop):
    repo, http, request_id, products = shop
    batch = [event(IMPRESSION, request_id, products[0]), event(IMPRESSION, request_id, str(uuid4()))]
    assert http.post(BATCH_URL, json={"events": batch}).status_code == 422
    assert repo.interactions == []
    # Nothing was marked as processed either, so the genuine event can still be sent.
    assert http.post(URL, json=batch[0]).json()["accepted"] is True


def test_position_and_algorithm_come_from_the_server():
    repo = MemoryRepository(); http = client(repo)
    request_id, products = serve(repo, algorithm="ASSOCIATION_RULE")
    http.post(URL, json=event(CLICK, request_id, products[2], metadata={"position": 0, "algorithm": "PRIORITY"}))
    assert repo.interactions[0].metadata == {"position": 2, "algorithm": "ASSOCIATION_RULE"}


def test_recommendation_to_cart_flow(shop):
    repo, http, request_id, products = shop
    for event_type in (IMPRESSION, CLICK):
        http.post(URL, json=event(event_type, request_id, products[0]))
    cart = event(CART, request_id, products[0], metadata={"quantity": 2})
    assert http.post(URL, json=cart).json()["accepted"] is True
    assert http.post(URL, json=event(CART, request_id, products[0])).json()["accepted"] is False
    stored = repo.interactions[-1]
    assert str(stored.request_id) == request_id
    assert stored.metadata == {"quantity": 2, "position": 0, "algorithm": "POPULARITY"}


def test_add_to_cart_without_a_click_is_kept_but_not_attributed(shop):
    repo, http, request_id, products = shop
    assert http.post(URL, json=event(CART, request_id, products[0])).json()["accepted"] is True
    assert repo.interactions[0].request_id is None
    assert repo.recommendation_funnel("REAL") == []


def test_view_cannot_claim_a_recommendation(shop):
    repo, http, request_id, products = shop
    assert http.post(URL, json=event("VIEW", request_id, products[0])).status_code == 202
    assert repo.interactions[0].request_id is None


def test_funnel_endpoint_reports_ctr_and_conversion(shop):
    repo, http, request_id, products = shop
    http.post(BATCH_URL, json={"events": [event(IMPRESSION, request_id, p) for p in products]})
    for p in products[:2]:
        http.post(URL, json=event(CLICK, request_id, p))
        http.post(URL, json=event(CLICK, request_id, p))  # double click counts once
    http.post(URL, json=event(CART, request_id, products[0]))
    url = "/internal/v1/metrics/recommendation-funnel?dataSource=REAL"
    assert http.get(url).status_code == 401
    rows = http.get(url, headers={"X-Internal-Service-Token": "test-token"}).json()["rows"]
    assert rows == [{"contextType": "FREQUENTLY_BOUGHT_TOGETHER", "algorithm": "POPULARITY", "impressions": 4,
                     "clicks": 2, "addToCarts": 1, "ctr": 0.5, "conversionRate": 0.5}]


def test_funnel_never_exceeds_one():
    # A click without an impression (block not yet half visible) does not inflate CTR above the impressions.
    rows = [("CART_RECOMMENDATION", "POPULARITY", "r", "a", CLICK), ("CART_RECOMMENDATION", "POPULARITY", "r", "a", CART)]
    assert funnel(rows)[0] | {} == {"contextType": "CART_RECOMMENDATION", "algorithm": "POPULARITY", "impressions": 0,
                                    "clicks": 0, "addToCarts": 0, "ctr": 0.0, "conversionRate": 0.0}
