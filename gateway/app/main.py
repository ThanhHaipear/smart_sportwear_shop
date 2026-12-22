from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from http.cookiejar import CookieJar
from dataclasses import dataclass
from typing import Iterable
from uuid import UUID

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    identity_upstream: str = "http://identity-service:8093"
    catalog_upstream: str = "http://catalog-service:8092"
    sales_upstream: str = "http://sales-service:8094"
    sales_internal_token: str = "change-me"
    catalog_internal_token: str = "change-me"
    chatbot_upstream: str = "http://chatbot-service:8002"
    recommendation_upstream: str = "http://recommendation-service:8091"
    gateway_request_timeout_seconds: float = 10.0
    gateway_password_reset_timeout_seconds: float = 50.0
    gateway_rate_limit_per_minute: int = 120
    gateway_rate_limit_burst: int = 30
    gateway_cors_allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3001,http://127.0.0.1:3001"
    jwt_access_secret: str = "dev-only-access-secret-change-me-please-32-bytes-min"
    jwt_previous_access_secret: str = ""
    otel_exporter_otlp_endpoint: str = ""
    gateway_visual_search_cohort_enabled: bool = False
    gateway_visual_search_cohort_users: str = ""
    visual_search_gateway_token: str = ""

    @model_validator(mode="after")
    def validate_visual_search_cohort(self) -> "Settings":
        if self.gateway_visual_search_cohort_enabled:
            if not re.fullmatch(r"[A-Za-z0-9_-]{32,}", self.visual_search_gateway_token):
                raise ValueError("Visual search cohort requires a private Gateway token of at least 32 characters")
            jwt_secrets = [self.jwt_access_secret]
            if self.jwt_previous_access_secret:
                jwt_secrets.append(self.jwt_previous_access_secret)
            if any(len(secret) < 32 or secret.startswith("dev-only-") for secret in jwt_secrets):
                raise ValueError("Visual search cohort requires private JWT signing secrets")
            try:
                self.visual_search_cohort_users()
            except ValueError:
                raise ValueError("Visual search cohort users must be comma-separated UUIDs") from None
        return self

    def visual_search_cohort_users(self) -> frozenset[str]:
        return frozenset(str(UUID(value.strip())) for value in self.gateway_visual_search_cohort_users.split(",")
                         if value.strip())


VISUAL_SEARCH_PATH = "/api/v1/products/search-by-image"
VISUAL_SEARCH_STATUS_PATH = "/api/v1/visual-search/status"
ORDER_LOOKUP_PATH = "/api/v1/order-lookup"
NOTIFICATION_STREAM_PATH = "/api/v1/notifications/me/stream"
ADMIN_ORDER_STREAM_PATH = "/api/v1/admin/orders/stream"
PASSWORD_RESET_REQUEST_PATH = "/api/v1/auth/forgot-password"
VISUAL_SEARCH_GATEWAY_HEADER = "x-visual-search-gateway-token"
VISUAL_SEARCH_MAX_BODY = 5_242_880 + 65_536


class StatelessCookieJar(CookieJar):
    def extract_cookies(self, response, request):
        # The browser owns the session; upstream cookies must never be retained
        # by the shared HTTP client, including on concurrent requests.
        return None


async def _request_body(request: Request) -> bytes:
    if request.url.path == ORDER_LOOKUP_PATH:
        max_body = 4096
        error_message = "Order lookup request is too large"
    elif request.url.path == VISUAL_SEARCH_PATH:
        max_body = VISUAL_SEARCH_MAX_BODY
        error_message = "Image upload exceeds the request limit"
    else:
        return await request.body()
    content_length = request.headers.get("content-length", "")
    if content_length.isdecimal() and int(content_length) > max_body:
        raise HTTPException(413, error_message)
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > max_body:
            raise HTTPException(413, error_message)
        content.extend(chunk)
    return bytes(content)


@dataclass(frozen=True)
class Route:
    methods: frozenset[str]
    pattern: re.Pattern[str]
    upstream_setting: str


ROUTES = (
    Route(frozenset({"POST"}), re.compile(r"^/api/v1/auth/(register|login|refresh|logout|google|forgot-password|reset-password|change-password)$"), "identity_upstream"),
    Route(frozenset({"GET", "PATCH"}), re.compile(r"^/api/v1/(?:users/)?me$"), "identity_upstream"),
    Route(frozenset({"GET", "POST"}), re.compile(r"^/api/v1/(?:users/)?me/addresses$"), "identity_upstream"),
    Route(frozenset({"PATCH", "DELETE"}), re.compile(r"^/api/v1/(?:users/)?me/addresses/[0-9a-fA-F-]+(?:/default)?$"), "identity_upstream"),
    Route(frozenset({"PATCH"}), re.compile(r"^/api/v1/admin/users/[0-9a-fA-F-]+/(role|status)$"), "identity_upstream"),
    Route(frozenset({"GET"}), re.compile(r"^/api/v1/admin/users(?:/[0-9a-fA-F-]+)?$"), "identity_upstream"),
    Route(frozenset({"POST"}), re.compile(r"^/api/v1/admin/users$"), "identity_upstream"),
    Route(frozenset({"GET"}), re.compile(r"^/api/v1/admin/customer-lookup(?:/[0-9a-fA-F-]{36})?$"), "identity_upstream"),
    Route(frozenset({"GET", "POST", "PATCH", "DELETE"}), re.compile(r"^/api/v1/admin/(categories|brands|products|variants|inventory|reviews|discounts)(?:/.*)?$"), "catalog_upstream"),
    Route(frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"}), re.compile(r"^/api/v1/admin/(orders|returns|refunds|reports|notifications|notification-templates|settings|audit-logs)(?:/.*)?$"), "sales_upstream"),
    Route(frozenset({"GET", "POST"}), re.compile(r"^/api/v1/returns(?:/.*)?$"), "sales_upstream"),
    Route(frozenset({"POST"}), re.compile(r"^/api/v1/orders$"), "sales_upstream"),
    Route(frozenset({"GET", "POST", "PUT"}), re.compile(r"^/api/v1/orders(?:/.*)?$"), "sales_upstream"),
    Route(frozenset({"POST"}), re.compile(r"^/api/v1/order-lookup$"), "sales_upstream"),
    Route(frozenset({"GET", "POST"}), re.compile(r"^/api/v1/payments(?:/.*)?$"), "sales_upstream"),
    Route(frozenset({"GET", "POST"}), re.compile(r"^/api/v1/notifications(?:/.*)?$"), "sales_upstream"),
    Route(frozenset({"GET", "POST", "PATCH", "DELETE"}), re.compile(r"^/api/v1/cart(?:/.*)?$"), "sales_upstream"),
    Route(frozenset({"POST"}), re.compile(r"^/api/v1/checkout/preview$"), "sales_upstream"),
    Route(frozenset({"GET"}), re.compile(r"^/api/v1/settings/public$"), "sales_upstream"),
    Route(frozenset({"POST"}), re.compile(r"^/api/v1/webhooks/sepay$"), "sales_upstream"),
    Route(frozenset({"POST"}), re.compile(r"^/chat(?:/stream)?$"), "chatbot_upstream"),
    Route(frozenset({"GET"}), re.compile(r"^/api/v1/recommendations/products/[0-9a-fA-F-]+$"), "recommendation_upstream"),
    Route(frozenset({"GET"}), re.compile(r"^/api/v1/products/[0-9a-fA-F-]+/frequently-bought-together$"), "recommendation_upstream"),
    Route(frozenset({"POST"}), re.compile(r"^/api/v1/recommendations/(cart|interactions|interactions/batch)$"), "recommendation_upstream"),
    Route(frozenset({"GET"}), re.compile(r"^/api/v1/(categories(?:/.*)?|brands|promotions/active)$"), "catalog_upstream"),
    Route(frozenset({"GET", "POST"}), re.compile(r"^/api/v1/products/[^/]+/reviews$"), "catalog_upstream"),
    Route(frozenset({"GET"}), re.compile(r"^/api/v1/me/products/[^/]+/review-eligibility$"), "catalog_upstream"),
    Route(frozenset({"GET"}), re.compile(r"^/api/v1/products(?:/.*)?$"), "catalog_upstream"),
    Route(frozenset({"GET", "POST", "DELETE"}), re.compile(r"^/api/v1/wishlist(?:/.*)?$"), "catalog_upstream"),
    Route(frozenset({"GET"}), re.compile(r"^/api/v1/(collections(?:/.*)?|banners/active|pages/[^/]+|visual-search/status|catalog-images/[^/]+)$"), "catalog_upstream"),
    Route(frozenset({"POST"}), re.compile(r"^/api/v1/products/search-by-image$"), "catalog_upstream"),
)

PROTECTED_PATHS = re.compile(r"^/api/v1/(orders|payments|notifications|checkout|wishlist|me|auth/change-password)(?:/|$)")
ADMIN_PATHS = re.compile(r"^/api/v1/admin(?:/|$)")
REVIEW_SUBMISSION = re.compile(r"/api/v1/products/[^/]+/reviews")
REVIEW_ELIGIBILITY = re.compile(r"/api/v1/me/products/[^/]+/review-eligibility")
RESOURCE_ID = r"[0-9a-fA-F-]{36}"
STAFF_ORDER_READ = re.compile(rf"/api/v1/admin/orders(?:/{RESOURCE_ID})?")
STAFF_ORDER_STATUS = re.compile(rf"/api/v1/admin/orders/{RESOURCE_ID}/status")
STAFF_ORDER_CANCEL = re.compile(rf"/api/v1/admin/orders/{RESOURCE_ID}/cancel")
STAFF_CUSTOMER_LOOKUP = re.compile(rf"/api/v1/admin/customer-lookup(?:/{RESOURCE_ID})?")
WAREHOUSE_RECEIPT = re.compile(rf"/api/v1/admin/orders/{RESOURCE_ID}/warehouse-return")
WAREHOUSE_INVENTORY_READ = re.compile(
    rf"/api/v1/admin/inventory(?:/transactions|/documents(?:/{RESOURCE_ID})?|/document-register|"
    rf"/ledger|/balance-report|/batches|/adjustment-batches|/online-sales/{RESOURCE_ID}|/quantity-units/{RESOURCE_ID})?"
)
WAREHOUSE_INVENTORY_POST = re.compile(rf"/api/v1/admin/inventory/(?:documents(?:/{RESOURCE_ID}/post)?|adjust)")
WAREHOUSE_INVENTORY_PATCH = re.compile(rf"/api/v1/admin/inventory/(?:documents|quantity-units)/{RESOURCE_ID}")


def _allows_admin_action(role: str, method: str, path: str) -> bool:
    if role == "ADMIN":
        return True
    if role not in {"SALES_STAFF", "WAREHOUSE_STAFF"}:
        return False
    if (method == "GET" and (STAFF_ORDER_READ.fullmatch(path) or path == ADMIN_ORDER_STREAM_PATH)) or (
        method == "PATCH" and STAFF_ORDER_STATUS.fullmatch(path)
    ):
        return True
    if role == "SALES_STAFF":
        return ((method == "GET" and STAFF_CUSTOMER_LOOKUP.fullmatch(path) is not None)
                or (method == "POST" and STAFF_ORDER_CANCEL.fullmatch(path) is not None))
    if method == "GET":
        return WAREHOUSE_INVENTORY_READ.fullmatch(path) is not None
    if method == "POST":
        return (path == "/api/v1/admin/orders/packing-slip-batch"
                or WAREHOUSE_RECEIPT.fullmatch(path) is not None
                or WAREHOUSE_INVENTORY_POST.fullmatch(path) is not None)
    return method == "PATCH" and WAREHOUSE_INVENTORY_PATCH.fullmatch(path) is not None

SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]{1,100}$")
TRACEPARENT = re.compile(r"^00-[0-9a-f]{32}-[0-9a-f]{16}-0[01]$")
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length"}


class WindowLimiter:
    def __init__(self, per_minute: int, burst: int):
        self.limit = max(1, per_minute + burst)
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, now: float) -> bool:
        bucket = self.hits[key]
        while bucket and bucket[0] <= now - 60:
            bucket.popleft()
        if len(bucket) >= self.limit:
            return False
        bucket.append(now)
        return True


class Metrics:
    def __init__(self):
        self.requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self.duration_sum: dict[tuple[str, str], float] = defaultdict(float)
        self.upstream_failures: dict[str, int] = defaultdict(int)

    def render(self) -> str:
        lines = [
            "# HELP gateway_http_requests_total Gateway requests.",
            "# TYPE gateway_http_requests_total counter",
        ]
        for (method, route, status), value in sorted(self.requests.items()):
            lines.append(f'gateway_http_requests_total{{method="{method}",route="{route}",status="{status}"}} {value}')
        lines += ["# HELP gateway_http_request_duration_seconds_sum Total request duration.", "# TYPE gateway_http_request_duration_seconds_sum counter"]
        for (method, route), value in sorted(self.duration_sum.items()):
            lines.append(f'gateway_http_request_duration_seconds_sum{{method="{method}",route="{route}"}} {value:.6f}')
        lines += ["# HELP gateway_upstream_failures_total Upstream transport failures.", "# TYPE gateway_upstream_failures_total counter"]
        for upstream, value in sorted(self.upstream_failures.items()):
            lines.append(f'gateway_upstream_failures_total{{upstream="{upstream}"}} {value}')
        return "\n".join(lines) + "\n"


def _route(method: str, path: str) -> Route | None:
    if path.startswith("/internal/") or "/internal/" in path or path.startswith("/actuator"):
        return None
    for route in ROUTES:
        if route.pattern.fullmatch(path):
            if method in route.methods:
                return route
    return None


def _access_claims(authorization: str, settings: Settings) -> dict | None:
    if not authorization.startswith("Bearer "):
        return None
    token = authorization[7:]
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        header = json.loads(base64.urlsafe_b64decode(parts[0] + "=" * (-len(parts[0]) % 4)))
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        signature = base64.urlsafe_b64decode(parts[2] + "=" * (-len(parts[2]) % 4))
    except (ValueError, json.JSONDecodeError):
        return None
    algorithms = {
        "HS256": hashlib.sha256,
        "HS384": hashlib.sha384,
        "HS512": hashlib.sha512,
    }
    if not isinstance(header, dict) or not isinstance(claims, dict):
        return None
    algorithm = header.get("alg")
    digest = algorithms.get(algorithm) if isinstance(algorithm, str) else None
    expiry = claims.get("exp")
    if digest is None or claims.get("type") != "access" or type(expiry) not in (int, float) or not expiry > time.time():
        return None
    signed = f"{parts[0]}.{parts[1]}".encode()
    secrets_to_try = (settings.jwt_access_secret, settings.jwt_previous_access_secret)
    if not any(secret and hmac.compare_digest(signature, hmac.new(secret.encode(), signed, digest).digest())
               for secret in secrets_to_try):
        return None
    subject, role = str(claims.get("sub", "")), str(claims.get("role", ""))
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", subject) or role not in {"CUSTOMER", "SALES_STAFF", "WAREHOUSE_STAFF", "ADMIN"}:
        return None
    return {"sub": subject, "role": role}


def _request_claims(request: Request, settings: Settings) -> dict | None:
    authorization = request.headers.get("authorization", "")
    if not authorization and request.url.path == NOTIFICATION_STREAM_PATH:
        token = request.query_params.get("access_token", "")
        authorization = "Bearer " + token if token else ""
    return _access_claims(authorization, settings)


def _request_headers(request: Request, correlation_id: str, traceparent: str, settings: Settings) -> dict[str, str]:
    protected = {"x-internal-service-token", "x-forwarded-for", "x-user-id", "x-user-role", VISUAL_SEARCH_GATEWAY_HEADER}
    headers = {key: value for key, value in request.headers.items() if key.lower() not in HOP_BY_HOP and key.lower() not in protected}
    headers["x-correlation-id"] = correlation_id
    headers["traceparent"] = traceparent
    peer = request.client.host if request.client else "unknown"
    headers["x-forwarded-for"] = peer
    headers["x-forwarded-proto"] = request.url.scheme
    claims = _request_claims(request, settings)
    if claims:
        headers["x-user-id"] = claims["sub"]
        headers["x-user-role"] = claims["role"]
    return headers


def create_app(settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    config = settings or Settings()
    cohort_users = config.visual_search_cohort_users() if config.gateway_visual_search_cohort_enabled else frozenset()
    limiter = WindowLimiter(config.gateway_rate_limit_per_minute, config.gateway_rate_limit_burst)
    order_lookup_limiter = WindowLimiter(5, 0)
    metrics = Metrics()
    logger = logging.getLogger("gateway.access")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # One client serves every visitor, so it must never remember cookies: a stored
    # upstream session_id would be replayed for other people and they would share a cart.
    client = httpx.AsyncClient(transport=transport, timeout=config.gateway_request_timeout_seconds, follow_redirects=False,
                               cookies=StatelessCookieJar())
    telemetry_client = httpx.AsyncClient(timeout=2.0) if config.otel_exporter_otlp_endpoint else None
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await client.aclose()
        if telemetry_client:
            await telemetry_client.aclose()
    app = FastAPI(title="Smart Sportswear API Gateway", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    allowed_origins = [origin.strip() for origin in config.gateway_cors_allowed_origins.split(",") if origin.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        # Storefront requests intentionally use credentials="include" so the
        # browser requires this header even while auth is token-based. Without
        # it, the preflight succeeds but the browser blocks the real POST.
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-ID", "traceparent"],
        expose_headers=["X-Correlation-ID", "traceparent"],
    )

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "ok", "service": "api-gateway"}

    @app.get("/health/ready")
    async def ready() -> dict[str, str]:
        return {"status": "ready", "service": "api-gateway"}

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics() -> Response:
        return Response(metrics.render(), media_type="text/plain; version=0.0.4")

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    async def proxy(request: Request, path: str):
        started = time.monotonic()
        raw_id = request.headers.get("x-correlation-id", "")
        correlation_id = raw_id if SAFE_ID.fullmatch(raw_id) else secrets.token_hex(16)
        raw_trace = request.headers.get("traceparent", "").lower()
        traceparent = raw_trace if TRACEPARENT.fullmatch(raw_trace) else f"00-{secrets.token_hex(16)}-{secrets.token_hex(8)}-01"
        route = _route(request.method, request.url.path)
        upstream_setting = route.upstream_setting if route else "blocked"
        visual_route = request.url.path in {VISUAL_SEARCH_PATH, VISUAL_SEARCH_STATUS_PATH}
        order_lookup = request.url.path == ORDER_LOOKUP_PATH
        cohort_route = visual_route and config.gateway_visual_search_cohort_enabled
        admin_route = bool(ADMIN_PATHS.match(request.url.path))
        authenticated_review_route = bool(
            REVIEW_ELIGIBILITY.fullmatch(request.url.path)
            or (request.method == "POST" and REVIEW_SUBMISSION.fullmatch(request.url.path))
        )
        claims = _request_claims(request, config)
        cohort_member = bool(claims and claims["sub"].lower() in cohort_users)
        label = "visual_search" if request.method == "POST" and request.url.path == VISUAL_SEARCH_PATH else upstream_setting
        status_code = 404
        response: Response
        peer = request.client.host if request.client else "unknown"
        if not route:
            response = JSONResponse({"status": 404, "message": "Route not found", "correlationId": correlation_id}, status_code=404)
        elif cohort_route and not cohort_member:
            status_code = 403 if claims else 401
            message = "Visual search pilot access required" if claims else "Authentication required"
            response = JSONResponse({"status": status_code, "message": message, "correlationId": correlation_id}, status_code=status_code)
        elif (PROTECTED_PATHS.match(request.url.path) or admin_route or authenticated_review_route
              or request.url.path == "/api/v1/cart/claim") and claims is None:
            status_code = 401
            response = JSONResponse({"status": 401, "message": "Authentication required", "correlationId": correlation_id}, status_code=401)
        elif admin_route and not _allows_admin_action(claims["role"], request.method, request.url.path):
            status_code = 403
            response = JSONResponse({"status": 403, "message": "Insufficient permissions", "correlationId": correlation_id}, status_code=403)
        elif not limiter.allow(peer, time.monotonic()) or (order_lookup and not order_lookup_limiter.allow(peer, time.monotonic())):
            status_code = 429
            response = JSONResponse({"status": 429, "message": "Rate limit exceeded", "correlationId": correlation_id}, status_code=429, headers={"Retry-After": "60"})
        else:
            target = getattr(config, upstream_setting).rstrip("/") + request.url.path
            if request.url.query:
                query = [(key, value) for key, value in request.query_params.multi_items() if key != "access_token"]
                if query:
                    target += "?" + str(httpx.QueryParams(query))
            try:
                headers = _request_headers(request, correlation_id, traceparent, config)
                if authenticated_review_route:
                    headers["x-internal-service-token"] = config.catalog_internal_token
                if order_lookup:
                    headers["x-internal-service-token"] = config.sales_internal_token
                if admin_route and upstream_setting != "identity_upstream":
                    account = await client.get(
                        config.identity_upstream.rstrip("/") + "/api/v1/users/me",
                        headers={"authorization": headers["authorization"], "x-correlation-id": correlation_id},
                    )
                    if account.status_code >= 500:
                        raise HTTPException(503, "Identity service unavailable")
                    if account.status_code != 200:
                        raise HTTPException(403, "Account access required")
                    try:
                        current_user = account.json()["data"]
                        if not isinstance(current_user, dict):
                            raise ValueError("Invalid identity response")
                    except (ValueError, TypeError, KeyError):
                        raise HTTPException(503, "Invalid identity service response") from None
                    if current_user.get("status") != "ACTIVE" or current_user.get("role") != claims["role"]:
                        raise HTTPException(403, "Account permissions changed. Sign in again.")
                    headers["x-internal-service-token"] = (
                        config.sales_internal_token if upstream_setting == "sales_upstream" else config.catalog_internal_token
                    )
                if visual_route and config.visual_search_gateway_token:
                    headers[VISUAL_SEARCH_GATEWAY_HEADER] = config.visual_search_gateway_token
                request_options = {}
                if request.url.path in {NOTIFICATION_STREAM_PATH, ADMIN_ORDER_STREAM_PATH}:
                    request_options["timeout"] = httpx.Timeout(config.gateway_request_timeout_seconds, read=60.0)
                elif request.url.path == PASSWORD_RESET_REQUEST_PATH:
                    request_options["timeout"] = httpx.Timeout(
                        config.gateway_request_timeout_seconds,
                        read=config.gateway_password_reset_timeout_seconds,
                    )
                upstream_request = client.build_request(request.method, target, headers=headers,
                                                        content=await _request_body(request), **request_options)
                upstream = await client.send(upstream_request, stream=True)
                status_code = upstream.status_code
                response_headers = {key: value for key, value in upstream.headers.items()
                                    if key.lower() not in HOP_BY_HOP and key.lower() != "set-cookie"}
                if upstream.is_stream_consumed:
                    response = Response(upstream.content, status_code=status_code, headers=response_headers, media_type=upstream.headers.get("content-type"))
                else:
                    async def body() -> Iterable[bytes]:
                        try:
                            async for chunk in upstream.aiter_raw():
                                yield chunk
                        finally:
                            await upstream.aclose()
                    response = StreamingResponse(body(), status_code=status_code, headers=response_headers, media_type=upstream.headers.get("content-type"))
                for cookie in upstream.headers.get_list("set-cookie"):
                    response.headers.append("Set-Cookie", cookie)
            except HTTPException as error:
                status_code = error.status_code
                response = JSONResponse({"status": status_code, "message": error.detail, "correlationId": correlation_id}, status_code=status_code)
            except (httpx.TimeoutException, httpx.NetworkError) as error:
                metrics.upstream_failures[upstream_setting] += 1
                status_code = 503
                message = "Upstream unavailable"
                if request.url.path == PASSWORD_RESET_REQUEST_PATH and isinstance(error, httpx.ReadTimeout):
                    message = "Dịch vụ gửi email phản hồi chậm. Vui lòng kiểm tra hộp thư và thư mục spam trước khi thử lại."
                response = JSONResponse({"status": 503, "message": message, "correlationId": correlation_id}, status_code=503)
        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["traceparent"] = traceparent
        if visual_route or order_lookup or request.url.path.startswith("/api/v1/cart") or request.url.path == ADMIN_ORDER_STREAM_PATH:
            response.headers["Cache-Control"] = "private, no-store"
        duration = time.monotonic() - started
        metrics.requests[(request.method, label, status_code)] += 1
        metrics.duration_sum[(request.method, label)] += duration
        logger.info(json.dumps({"event": "gateway_request", "method": request.method, "path": request.url.path, "status": status_code, "durationMs": round(duration * 1000, 3), "correlationId": correlation_id, "traceId": traceparent.split("-")[1], "upstream": upstream_setting, **({"visualCohortMember": cohort_member} if cohort_route else {})}, separators=(",", ":")))
        if telemetry_client:
            ended_ns = time.time_ns()
            payload = {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "api-gateway"}}]}, "scopeSpans": [{"scope": {"name": "smart-sportswear.gateway"}, "spans": [{"traceId": traceparent.split("-")[1], "spanId": traceparent.split("-")[2], "name": f"{request.method} {label}", "kind": 2, "startTimeUnixNano": str(ended_ns - int(duration * 1_000_000_000)), "endTimeUnixNano": str(ended_ns), "attributes": [{"key": "http.request.method", "value": {"stringValue": request.method}}, {"key": "url.path", "value": {"stringValue": request.url.path}}, {"key": "http.response.status_code", "value": {"intValue": str(status_code)}}, {"key": "correlation.id", "value": {"stringValue": correlation_id}}, {"key": "gateway.upstream", "value": {"stringValue": label}}], "status": {"code": 2 if status_code >= 500 else 1}}]}]}]}
            async def export_span() -> None:
                try:
                    await telemetry_client.post(config.otel_exporter_otlp_endpoint.rstrip("/") + "/v1/traces", json=payload, headers={"Content-Type": "application/json"})
                except httpx.HTTPError:
                    logger.warning(json.dumps({"event": "trace_export_failed", "traceId": traceparent.split("-")[1]}))
            asyncio.create_task(export_span())
        return response

    return app


app = create_app()

