"""Feedback attribution against a real PostgreSQL with the project's migrations and runtime role.

Skipped unless RECO_TEST_ADMIN_URL points at a DISPOSABLE server (the schema is dropped and recreated):
    docker run -d --rm --name reco-it -e POSTGRES_PASSWORD=it -p 55432:5432 postgres:17
    RECO_TEST_ADMIN_URL=postgresql://postgres:it@127.0.0.1:55432/postgres pytest tests/integration
"""
import os
import threading
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

psycopg = pytest.importorskip("psycopg")

from app.repository import PostgresRepository  # noqa: E402
from app.schemas import ProductSnapshot  # noqa: E402
from tests.test_attribution import CART, CLICK, IMPRESSION, URL, event  # noqa: E402
from tests.test_contracts import BATCH_URL, browser_event, client, serve  # noqa: E402

ADMIN_URL = os.environ.get("RECO_TEST_ADMIN_URL", "")
MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"

pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="RECO_TEST_ADMIN_URL is not set")


@pytest.fixture(scope="module")
def repo():
    host = urlsplit(ADMIN_URL).hostname
    assert host in ("127.0.0.1", "localhost"), "refusing to reset a non-local database"
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute("drop schema if exists recommendation cascade")
        for path in sorted(MIGRATIONS.glob("V*.sql"), key=lambda p: int(p.name[1:].split("__")[0])):
            admin.execute(path.read_text(encoding="utf-8"))
            admin.execute("reset role")
            admin.execute("reset search_path")
        admin.execute("drop role if exists reco_it")
        admin.execute("create role reco_it login password 'it' in role recommendation_app")
    parts = urlsplit(ADMIN_URL)
    return PostgresRepository(f"postgresql://reco_it:it@{parts.hostname}:{parts.port}{parts.path}")


def rows(repo, request_id):
    with repo.connection() as connection:
        return connection.execute("select event_type,product_id::text,metadata from user_interactions "
                                  "where request_id=%s order by occurred_at", (request_id,)).fetchall()


def session():
    return {"anonymousId": f"it-{uuid4().hex[:16]}", "dataSource": "DEMO"}


@pytest.fixture
def http(repo):
    return client(repo, interaction_demo_enabled=True)


def test_served_list_to_cart_and_funnel(repo, http):
    product = uuid4()
    repo.upsert_product(ProductSnapshot(id=product, name="Integration", slug=str(product), availableQuantity=5), 1)
    served = http.get(f"/api/v1/products/{uuid4()}/frequently-bought-together").json()
    listed = [item["product"]["id"] for item in served["items"]]
    assert str(product) in listed
    request_id, who = served["requestId"], session()
    batch = [event(IMPRESSION, request_id, p, **who) for p in listed]
    assert http.post(BATCH_URL, json={"events": batch}).json()["accepted"] == len(listed)
    assert http.post(URL, json=event(CLICK, request_id, str(product), **who)).json()["accepted"] is True
    assert http.post(URL, json=event(CART, request_id, str(product), **who)).json()["accepted"] is True
    stored = rows(repo, request_id)
    assert [r[0] for r in stored].count(CART) == 1
    assert stored[-1][2]["algorithm"] == "POPULARITY"
    funnel = http.get("/internal/v1/metrics/recommendation-funnel?dataSource=DEMO",
                      headers={"X-Internal-Service-Token": "test-token"}).json()["rows"]
    assert sum(r["clicks"] for r in funnel) >= 1 and all(0 <= r["ctr"] <= 1 for r in funnel)


def test_forged_events_leave_no_rows(repo, http):
    request_id, products = serve(repo)
    owner, intruder = session(), session()
    assert http.post(URL, json=event(IMPRESSION, str(uuid4()), products[0], **owner)).status_code == 422
    assert http.post(URL, json=event(IMPRESSION, request_id, str(uuid4()), **owner)).status_code == 422
    mixed = [event(IMPRESSION, request_id, products[0], **owner), event(IMPRESSION, request_id, str(uuid4()), **owner)]
    assert http.post(BATCH_URL, json={"events": mixed}).status_code == 422
    assert rows(repo, request_id) == []
    assert http.post(URL, json=mixed[0]).json()["accepted"] is True  # the rollback left the eventId unused
    assert http.post(URL, json=event(CLICK, request_id, products[0], **intruder)).status_code == 422
    assert len(rows(repo, request_id)) == 1


def test_concurrent_duplicates_are_counted_once(repo, http):
    who = session()
    for _ in range(5):
        request_id, products = serve(repo)
        click = [event(CLICK, request_id, products[0], **who) for _i in range(8)]
        results = []
        threads = [threading.Thread(target=lambda body=body: results.append(
            http.post(URL, json=body).json().get("accepted"))) for body in click]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert results.count(True) == 1, results
        assert len(rows(repo, request_id)) == 1


@pytest.mark.parametrize("event_type", ["VIEW", "WISHLIST", CART])
def test_unattributed_interaction_is_persisted(repo, http, event_type):
    body = browser_event(event_type, **session())
    assert http.post(URL, json=body).json()["accepted"] is True
    assert http.post(URL, json=body).json()["accepted"] is False
    with repo.connection() as connection:
        stored = connection.execute(
            "select event_type,request_id from user_interactions where event_id=%s",
            (body["eventId"],),
        ).fetchall()
    assert stored == [(event_type, None)]


def test_account_feedback_cannot_be_claimed_by_other_account(repo, http):
    owner, intruder = str(uuid4()), str(uuid4())
    request_id, products = serve(repo, user_ref=owner)
    first = event(IMPRESSION, request_id, products[0], anonymousId=None, userRef=owner)
    assert http.post(URL, json=first, headers={"X-User-Id": owner}).json()["accepted"] is True
    foreign = event(CLICK, request_id, products[0], anonymousId=None, userRef=intruder)
    assert http.post(URL, json=foreign, headers={"X-User-Id": intruder}).status_code == 422
    assert len(rows(repo, request_id)) == 1


def test_demo_feedback_does_not_suppress_real_feedback(repo, http):
    request_id, products = serve(repo)
    who = session()
    for source in ("DEMO", "REAL"):
        body = event(IMPRESSION, request_id, products[0], **(who | {"dataSource": source}))
        assert http.post(URL, json=body).json()["accepted"] is True
        duplicate = event(IMPRESSION, request_id, products[0], **(who | {"dataSource": source}))
        assert http.post(URL, json=duplicate).json()["accepted"] is False
    with repo.connection() as connection:
        stored = connection.execute(
            "select data_source from user_interactions where request_id=%s order by data_source",
            (request_id,),
        ).fetchall()
    assert stored == [("DEMO",), ("REAL",)]
