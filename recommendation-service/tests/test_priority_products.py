from uuid import uuid4

import httpx
import pytest

from app.catalog import CatalogUnavailable, HttpCatalogClient, PriorityProducts, catalog_priority_products
from app.config import Settings


def http_client(handler):
    settings = Settings(catalog_service_token="secret", catalog_api_url="http://catalog")
    return HttpCatalogClient(settings, transport=httpx.MockTransport(handler))


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_client_reads_the_channel_list_with_the_service_token():
    first, second = uuid4(), uuid4()
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["token"] = request.headers.get("X-Internal-Service-Token")
        return httpx.Response(200, json={"channel": "RECOMMENDATION", "productIds": [str(first), str(second)]})

    assert http_client(handler).priority_product_ids("RECOMMENDATION") == {first, second}
    assert seen == {"path": "/internal/v1/sales-priorities/RECOMMENDATION/product-ids", "token": "secret"}


@pytest.mark.parametrize("response", [
    httpx.Response(503),
    httpx.Response(404),
    httpx.Response(200, json={"channel": "RECOMMENDATION"}),
    httpx.Response(200, json={"productIds": ["not-a-uuid"]}),
])
def test_client_raises_on_errors_and_invalid_bodies(response):
    with pytest.raises(CatalogUnavailable):
        http_client(lambda request: response).priority_product_ids("RECOMMENDATION")


def test_client_maps_timeouts_to_catalog_unavailable():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(CatalogUnavailable):
        http_client(handler).priority_product_ids("RECOMMENDATION", timeout_seconds=0.1)


def test_list_is_cached_until_the_ttl_expires():
    clock, calls = Clock(), []
    product = uuid4()

    def fetch():
        calls.append(clock.now)
        return {product}

    priorities = PriorityProducts(fetch, ttl_seconds=60, clock=clock)
    assert priorities.ids() == {product}
    clock.now = 59.9
    assert priorities.ids() == {product}
    assert calls == [0.0]
    clock.now = 60.0
    priorities.ids()
    assert calls == [0.0, 60.0]


def test_catalog_failure_gives_an_empty_list_and_is_not_retried_on_every_request(caplog):
    clock, calls = Clock(), []

    def fetch():
        calls.append(clock.now)
        raise CatalogUnavailable("down")

    priorities = PriorityProducts(fetch, ttl_seconds=60, clock=clock)
    assert priorities.ids() == frozenset()
    clock.now = 30
    assert priorities.ids() == frozenset()
    assert calls == [0.0]
    assert "using normal ranking" in caplog.text


def test_a_later_failure_drops_the_old_list_instead_of_keeping_stale_priorities():
    clock, product = Clock(), uuid4()
    answers = iter([{product}, CatalogUnavailable("down")])

    def fetch():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    priorities = PriorityProducts(fetch, ttl_seconds=60, clock=clock)
    assert priorities.ids() == {product}
    clock.now = 61
    assert priorities.ids() == frozenset()


def test_missing_catalog_token_disables_priorities_without_failing():
    assert catalog_priority_products(Settings(catalog_service_token="")).ids() == frozenset()
