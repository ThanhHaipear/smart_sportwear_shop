import base64
import hashlib
import hmac
import json
import time
import inspect

import httpx
from fastapi.testclient import TestClient

from app import main as gateway_main
from app.main import Settings, create_app


TRACE = "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01"
JWT_SECRET = "test-access-secret-that-is-at-least-32-bytes-long"


def access_token(user_id="00000000-0000-0000-0000-000000000123", role="CUSTOMER", algorithm="HS512"):
    encode = lambda value: base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).rstrip(b"=").decode()
    digests = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}
    header = encode({"alg": algorithm, "typ": "JWT"})
    payload = encode({"sub": user_id, "role": role, "type": "access", "exp": int(time.time()) + 300})
    signature = base64.urlsafe_b64encode(hmac.new(JWT_SECRET.encode(), f"{header}.{payload}".encode(), digests[algorithm]).digest()).rstrip(b"=").decode()
    return f"{header}.{payload}.{signature}"


def gateway(handler, **overrides):
    values = {
        "gateway_rate_limit_per_minute": 2,
        "gateway_rate_limit_burst": 0,
        "jwt_access_secret": JWT_SECRET,
    }
    values.update(overrides)
    settings = Settings(**values)
    return TestClient(create_app(settings, httpx.MockTransport(handler)))


def test_allowlisted_route_propagates_trace_and_correlation():
    def upstream(request):
        assert request.url.host == "identity-service"
        assert request.headers["x-correlation-id"] == "phase9-test"
        assert request.headers["traceparent"] == TRACE
        assert "x-internal-service-token" not in request.headers
        return httpx.Response(200, json={"ok": True})
    response = gateway(upstream).post("/api/v1/auth/login", headers={"X-Correlation-ID": "phase9-test", "traceparent": TRACE}, json={})
    assert response.status_code == 200
    assert response.headers["traceparent"] == TRACE
    assert response.headers["x-correlation-id"] == "phase9-test"


def test_browser_preflight_allows_storefront_auth_requests_without_hitting_upstream():
    upstream_calls = []
    client = gateway(lambda request: upstream_calls.append(request) or httpx.Response(500))
    response = client.options(
        "/api/v1/auth/google",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "POST" in response.headers["access-control-allow-methods"]
    assert upstream_calls == []


def test_change_password_requires_authentication_and_routes_to_identity():
    calls = []
    client = gateway(lambda request: calls.append(request) or httpx.Response(200))
    path = "/api/v1/auth/change-password"
    assert client.post(path, json={}).status_code == 401
    assert not calls
    token = access_token()
    assert client.post(path, headers={"Authorization": f"Bearer {token}"}, json={}).status_code == 200
    assert calls[0].url.host == "identity-service"


def test_password_reset_allows_smtp_delivery_time_without_slowing_other_routes():
    calls = []
    client = gateway(lambda request: calls.append(request) or httpx.Response(200),
                     gateway_request_timeout_seconds=10, gateway_password_reset_timeout_seconds=50)
    assert client.post("/api/v1/auth/forgot-password", json={}).status_code == 200
    assert client.post("/api/v1/auth/login", json={}).status_code == 200
    assert calls[0].extensions["timeout"] == {"connect": 10, "read": 50, "write": 10, "pool": 10}
    assert calls[1].extensions["timeout"]["read"] == 10


def test_password_reset_timeout_advises_checking_inbox():
    def upstream(request):
        raise httpx.ReadTimeout("SMTP delay", request=request)
    response = gateway(upstream).post("/api/v1/auth/forgot-password", json={})
    assert response.status_code == 503
    assert "kiểm tra hộp thư" in response.json()["message"]


def test_cors_rejects_unconfigured_origins():
    client = gateway(lambda _: httpx.Response(200))
    response = client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "https://untrusted.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_internal_and_operational_upstream_routes_are_never_public():
    client = gateway(lambda _: httpx.Response(500))
    for path in ("/internal/v1/refunds", "/api/v1/internal/refunds", "/actuator/prometheus", "/admin", "/docs"):
        assert client.get(path).status_code == 404


def test_catalog_reads_cut_over_without_capturing_recommendation_route():
    hosts = []
    def upstream(request):
        hosts.append(request.url.host)
        return httpx.Response(200, json={"ok": True})
    client = gateway(upstream, gateway_rate_limit_per_minute=20)
    assert client.get("/api/v1/products").status_code == 200
    assert hosts[-1] == "catalog-service"
    assert client.get("/api/v1/categories/tree").status_code == 200
    assert hosts[-1] == "catalog-service"
    assert client.get("/api/v1/products/00000000-0000-0000-0000-000000000000/frequently-bought-together").status_code == 200
    assert hosts[-1] == "recommendation-service"
    for path in ("/api/v1/recommendations/interactions", "/api/v1/recommendations/interactions/batch"):
        assert client.post(path, json={}).status_code == 200
        assert hosts[-1] == "recommendation-service"
    assert client.post("/api/v1/recommendations/interactions/other", json={}).status_code == 404


def test_gateway_strips_spoofed_identity_and_injects_verified_claims():
    observed = []
    def upstream(request):
        observed.append(dict(request.headers))
        return httpx.Response(200)
    client = gateway(upstream, gateway_rate_limit_per_minute=20)
    client.get("/api/v1/products", headers={"X-User-Id": "spoof", "X-User-Role": "ADMIN"})
    assert "x-user-id" not in observed[-1]
    client.get("/api/v1/products", headers={"Authorization": "Bearer " + access_token()})
    assert observed[-1]["x-user-id"] == "00000000-0000-0000-0000-000000000123"
    assert observed[-1]["x-user-role"] == "CUSTOMER"


def test_visual_search_cohort_blocks_nonmembers_and_replaces_client_gateway_header():
    observed = []
    token = "cohort-gateway-token-used-only-in-this-test"

    def upstream(request):
        observed.append(request)
        return httpx.Response(200, json={"data": []})

    member_id = "00000000-0000-0000-0000-000000000123"
    client = gateway(upstream, gateway_rate_limit_per_minute=20,
                     gateway_visual_search_cohort_enabled=True, gateway_visual_search_cohort_users=member_id,
                     visual_search_gateway_token=token)
    member = {"Authorization": "Bearer " + access_token(member_id), "X-Visual-Search-Gateway-Token": "spoof"}
    outsider = {"Authorization": "Bearer " + access_token("00000000-0000-0000-0000-000000000124"),
                "X-Visual-Search-Gateway-Token": token}
    for method, path in (("GET", gateway_main.VISUAL_SEARCH_STATUS_PATH), ("POST", gateway_main.VISUAL_SEARCH_PATH)):
        assert client.request(method, path).status_code == 401
        assert client.request(method, path, headers=outsider).status_code == 403
        response = client.request(method, path, headers=member)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
    assert len(observed) == 2
    assert all(r.headers["x-visual-search-gateway-token"] == token for r in observed)
    assert client.get("/api/v1/products", headers=outsider).status_code == 200
    assert "x-visual-search-gateway-token" not in observed[-1].headers
    assert 'route="visual_search",status="403"' in client.get("/metrics").text


def test_gateway_never_replays_one_visitors_cookie_to_another():
    seen = []

    def upstream(request):
        seen.append(request.headers.get("cookie"))
        return httpx.Response(200, headers=[("set-cookie", "session_id=first-visitor; Path=/; HttpOnly"),
                                          ("set-cookie", "other=second-cookie; Path=/")], json={"ok": True})

    client = gateway(upstream, gateway_rate_limit_per_minute=10)
    first = client.get("/api/v1/cart")
    assert len(first.headers.get_list("set-cookie")) == 2
    assert "session_id=first-visitor" in first.headers.get_list("set-cookie")[0]
    assert first.headers["cache-control"] == "private, no-store"
    client.cookies.clear()
    client.get("/api/v1/cart")
    client.get("/api/v1/cart", headers={"cookie": "session_id=own-session"})
    assert seen == [None, None, "session_id=own-session"]


def test_public_visual_search_keeps_gateway_token_boundary():
    observed = []
    token = "public-visual-search-private-gateway-token"
    client = gateway(lambda request: observed.append(request) or httpx.Response(200),
                     gateway_visual_search_cohort_enabled=False, visual_search_gateway_token=token,
                     gateway_rate_limit_per_minute=10)
    assert client.get(gateway_main.VISUAL_SEARCH_STATUS_PATH).status_code == 200
    assert client.post(gateway_main.VISUAL_SEARCH_PATH, headers={"X-Visual-Search-Gateway-Token": "spoof"}).status_code == 200
    assert all(request.headers["x-visual-search-gateway-token"] == token for request in observed)


def test_claiming_guest_cart_requires_authenticated_customer():
    observed = []
    client = gateway(lambda request: observed.append(request) or httpx.Response(200))
    assert client.post("/api/v1/cart/claim", headers={"X-User-Id": "spoof"}).status_code == 401
    assert not observed
    assert client.post("/api/v1/cart/claim", headers={"Authorization": "Bearer " + access_token()}).status_code == 200
    assert observed[0].headers["x-user-id"] == "00000000-0000-0000-0000-000000000123"


def test_guest_order_lookup_is_private_rate_limited_and_does_not_open_other_orders():
    seen = []
    client = gateway(lambda request: seen.append(request) or httpx.Response(200, json={"data": {"orderStatus": "SHIPPING"}}),
                     sales_internal_token="test-sales-token", gateway_rate_limit_per_minute=20)
    path = "/api/v1/order-lookup"
    payload = {"orderCode": "ORD-TEST", "phone": "0912345678"}
    assert client.get(path).status_code == 404
    assert client.get("/api/v1/orders/00000000-0000-0000-0000-000000000123").status_code == 401
    for _ in range(5):
        response = client.post(path, json=payload, headers={"X-Internal-Service-Token": "spoof"})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
    assert client.post(path, json=payload).status_code == 429
    assert len(seen) == 5
    assert all(request.headers["x-internal-service-token"] == "test-sales-token" for request in seen)
    assert all("x-user-id" not in request.headers for request in seen)


def test_method_allowlist_and_rate_limit():
    hosts = []
    def upstream(request):
        hosts.append((request.url.host, request.url.port))
        return httpx.Response(204)
    client = gateway(upstream)
    assert client.get("/api/v1/auth/login").status_code == 404
    assert client.post("/api/v1/auth/login").status_code == 204
    assert hosts[-1] == ("identity-service", 8093)
    assert client.post("/api/v1/auth/login").status_code == 204
    limited = client.post("/api/v1/auth/login")
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "60"


def test_phase11_routes_have_explicit_service_owners_and_unknown_api_is_blocked():
    hosts = []
    def upstream(request):
        hosts.append((request.url.host, request.url.port))
        return httpx.Response(204)
    client = gateway(upstream, gateway_rate_limit_per_minute=20)
    assert client.post("/api/v1/auth/login").status_code == 204
    assert hosts[-1] == ("identity-service", 8093)
    assert client.get("/api/v1/products").status_code == 204
    assert hosts[-1] == ("catalog-service", 8092)
    assert client.post("/api/v1/orders", headers={"Authorization": "Bearer " + access_token()}).status_code == 204
    assert hosts[-1] == ("sales-service", 8094)
    assert client.get("/api/v1/not-in-inventory").status_code == 404
    assert all(host != "host.docker.internal" for host, _ in hosts)


def test_phase11_gateway_has_no_legacy_fallback_code_or_configuration():
    source = inspect.getsource(gateway_main)
    assert "legacy_upstream" not in source
    assert "chatbot_legacy_upstream" not in source
    assert "cutover_enabled" not in source


def test_phase11_new_workflow_routes_reach_their_owners():
    observed = []
    def upstream(request):
        if request.url.path == "/api/v1/users/me":
            return httpx.Response(200, json={"data": {"role": "ADMIN", "status": "ACTIVE"}})
        observed.append(request.url.host)
        return httpx.Response(204)
    client = gateway(upstream, gateway_rate_limit_per_minute=50)
    customer = {"Authorization": "Bearer " + access_token()}
    admin = {"Authorization": "Bearer " + access_token(role="ADMIN")}
    cases = (
        ("POST", "/api/v1/orders/00000000-0000-0000-0000-000000000001/cancel", customer, "sales-service"),
        ("PUT", "/api/v1/orders/00000000-0000-0000-0000-000000000001/refund-destination", customer, "sales-service"),
        ("POST", "/api/v1/returns", customer, "sales-service"),
        ("POST", "/api/v1/admin/refunds/00000000-0000-0000-0000-000000000001/manual-confirmation", admin, "sales-service"),
        ("POST", "/api/v1/admin/products/00000000-0000-0000-0000-000000000001/images/upload", admin, "catalog-service"),
        ("GET", "/api/v1/products/sample/reviews", {}, "catalog-service"),
        ("PATCH", "/api/v1/admin/reviews/00000000-0000-0000-0000-000000000001/status", admin, "catalog-service"),
    )
    for method, path, headers, owner in cases:
        assert client.request(method, path, headers=headers).status_code == 204
        assert observed[-1] == owner


def test_review_writes_and_eligibility_use_authenticated_customer():
    customer = "00000000-0000-0000-0000-000000000123"
    reviews = "/api/v1/products/sample/reviews"
    eligibility = "/api/v1/me/products/sample/review-eligibility"
    observed = []

    def upstream(request):
        observed.append(request)
        return httpx.Response(204)

    client = gateway(upstream, catalog_internal_token="catalog-private", gateway_rate_limit_per_minute=20)
    assert client.get(reviews).status_code == 204
    assert "x-user-id" not in observed[0].headers
    assert client.post(reviews).status_code == 401
    assert client.get(eligibility).status_code == 401
    assert len(observed) == 1

    session = {"Authorization": "Bearer " + access_token(customer)}
    assert client.post(reviews, headers=session).status_code == 204
    assert client.get(eligibility, headers=session).status_code == 204
    for request in observed[1:]:
        assert request.url.host == "catalog-service"
        assert request.headers["x-user-id"] == customer
        assert request.headers["x-internal-service-token"] == "catalog-private"


def test_staff_permissions_use_current_account_and_allow_only_work_routes():
    role = "WAREHOUSE_STAFF"
    status = "ACTIVE"
    def upstream(request):
        if request.url.path == "/api/v1/users/me":
            return httpx.Response(200, json={"data": {"role": role, "status": status}})
        if request.url.host == "catalog-service":
            assert request.headers["x-internal-service-token"] == "catalog-private"
        assert request.headers["x-user-role"] == role
        return httpx.Response(204)

    client = gateway(upstream, catalog_internal_token="catalog-private", gateway_rate_limit_per_minute=50)
    warehouse = {"Authorization": "Bearer " + access_token(role="WAREHOUSE_STAFF")}
    orders = {"Authorization": "Bearer " + access_token(role="SALES_STAFF")}
    order = "/api/v1/admin/orders/00000000-0000-0000-0000-000000000001"
    inventory = "/api/v1/admin/inventory"
    lookup = "/api/v1/admin/customer-lookup"
    assert client.get(inventory, headers={**warehouse, "X-Internal-Service-Token": "from-client"}).status_code == 204
    assert client.post(inventory + "/documents", headers=warehouse).status_code == 204
    assert client.post(order + "/warehouse-return", headers=warehouse).status_code == 204
    assert client.post(order + "/cancel", headers=warehouse).status_code == 403
    assert client.get(inventory + "/sales-priorities", headers=warehouse).status_code == 403
    assert client.post("/api/v1/admin/users", headers=warehouse).status_code == 403
    assert client.get(lookup, headers=warehouse).status_code == 403
    assert client.get(order, headers=orders).status_code == 403
    role = "SALES_STAFF"
    assert client.get(order, headers=orders).status_code == 204
    assert client.get(lookup + "?keyword=customer", headers=orders).status_code == 204
    assert client.get(lookup + "/00000000-0000-0000-0000-000000000001", headers=orders).status_code == 204
    assert client.get("/api/v1/admin/users", headers=orders).status_code == 403
    assert client.post(order + "/cancel", headers=orders).status_code == 204
    assert client.get(order + "/refunds", headers=orders).status_code == 403
    assert client.get(inventory, headers=orders).status_code == 403
    status = "LOCKED"
    assert client.get(order, headers=orders).status_code == 403


def test_upstream_failure_is_bounded_and_safe():
    def unavailable(_):
        raise httpx.ConnectError("secret host detail")
    response = gateway(unavailable).post("/api/v1/orders", headers={"Authorization": "Bearer " + access_token()})
    assert response.status_code == 503
    assert response.json()["message"] == "Upstream unavailable"
    assert "secret" not in response.text


def test_sales_customer_routes_require_verified_access_token():
    client = gateway(lambda _: httpx.Response(200), gateway_rate_limit_per_minute=20)
    # GET /orders must continue past the POST-only exact route and match the
    # broader sales query route before authentication is evaluated.
    assert client.get("/api/v1/orders").status_code == 401
    assert client.get("/api/v1/orders/me").status_code == 401
    assert client.get("/api/v1/orders/me", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.get("/api/v1/me").status_code == 401
    assert client.get("/api/v1/me/addresses").status_code == 401


def test_accepts_all_hmac_algorithms_identity_service_can_issue():
    observed = []
    client = gateway(lambda request: observed.append(request) or httpx.Response(200), gateway_rate_limit_per_minute=20)
    for algorithm in ("HS256", "HS384", "HS512"):
        response = client.get("/api/v1/me", headers={"Authorization": "Bearer " + access_token(algorithm=algorithm)})
        assert response.status_code == 200
        assert observed[-1].headers["x-user-id"] == "00000000-0000-0000-0000-000000000123"


def test_notification_sse_accepts_eventsource_token_without_forwarding_it():
    observed = []
    def upstream(request):
        observed.append(request)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b"event: ready\ndata: ok\n\n")
    token = access_token()
    response = gateway(upstream, gateway_rate_limit_per_minute=20).get(f"/api/v1/notifications/me/stream?access_token={token}")
    assert response.status_code == 200
    assert observed[-1].headers["x-user-id"] == "00000000-0000-0000-0000-000000000123"
    assert "access_token" not in str(observed[-1].url)
    assert observed[-1].extensions["timeout"]["read"] == 60.0


def test_admin_order_sse_requires_verified_operations_role_and_uses_stream_timeout():
    role = "ADMIN"
    status = "ACTIVE"
    observed = []
    path = "/api/v1/admin/orders/stream"

    def upstream(request):
        if request.url.path == "/api/v1/users/me":
            return httpx.Response(200, json={"data": {"role": role, "status": status}})
        observed.append(request)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b"event: order-changed\ndata: refresh\n\n")

    client = gateway(upstream, gateway_rate_limit_per_minute=20)
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer " + access_token()}).status_code == 403
    for role in ("ADMIN", "SALES_STAFF", "WAREHOUSE_STAFF"):
        response = client.get(path, headers={"Authorization": "Bearer " + access_token(role=role)})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
        assert "event: order-changed" in response.text
        assert observed[-1].headers["x-user-role"] == role
        assert observed[-1].extensions["timeout"]["read"] == 60.0
    status = "LOCKED"
    assert client.get(path, headers={"Authorization": "Bearer " + access_token(role=role)}).status_code == 403
    assert len(observed) == 3


def test_metrics_and_health_surface():
    client = gateway(lambda _: httpx.Response(200))
    assert client.get("/health/live").json()["status"] == "ok"
    assert client.get("/health/ready").status_code == 200
    client.post("/chat", json={})
    metrics = client.get("/metrics").text
    assert "gateway_http_requests_total" in metrics
    assert 'route="chatbot_upstream"' in metrics

