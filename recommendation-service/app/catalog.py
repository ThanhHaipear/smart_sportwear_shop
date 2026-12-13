"""Read-only client for Catalog internal APIs.

Recommendation never reads catalog tables. Product state and variant ownership are
obtained from Catalog over HTTP, the same way search-service builds its index.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Protocol
from uuid import UUID

import httpx

from app.config import Settings
from app.schemas import ProductSnapshot

logger = logging.getLogger(__name__)


class CatalogUnavailable(RuntimeError):
    """Catalog could not answer; the caller should retry the event later."""


class CatalogDocument:
    """Subset of `GET /internal/v1/products/{id}/index-document` used by recommendation."""

    def __init__(self, raw: dict[str, Any]):
        self.raw = raw
        self.product_id = UUID(str(raw["productId"]))
        self.source_version = int(raw.get("sourceVersion") or 0)
        self.status = str(raw.get("status") or "INACTIVE")


class CatalogPort(Protocol):
    def index_document(self, product_id: UUID) -> CatalogDocument | None: ...
    def public_slug(self, product_id: UUID) -> str | None: ...
    def variant_product_id(self, variant_id: UUID) -> UUID | None: ...


class HttpCatalogClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        if not settings.catalog_service_token.strip():
            raise ValueError("CATALOG_SERVICE_TOKEN is required to read Catalog internal APIs")
        self.base_url = settings.catalog_api_url.rstrip("/")
        self.client = httpx.Client(timeout=settings.catalog_request_timeout_seconds, transport=transport)
        self.internal_headers = {"X-Internal-Service-Token": settings.catalog_service_token}

    def _get(self, path: str, internal: bool) -> dict[str, Any] | None:
        try:
            response = self.client.get(self.base_url + path, headers=self.internal_headers if internal else None)
        except httpx.HTTPError as error:
            raise CatalogUnavailable(f"Catalog request failed: {type(error).__name__}") from error
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise CatalogUnavailable(f"Catalog returned HTTP {response.status_code} for {path}")
        return response.json()

    def index_document(self, product_id: UUID) -> CatalogDocument | None:
        raw = self._get(f"/internal/v1/products/{product_id}/index-document", internal=True)
        return CatalogDocument(raw) if raw else None

    def public_slug(self, product_id: UUID) -> str | None:
        # The public detail endpoint only serves ACTIVE products and wraps data in an envelope.
        raw = self._get(f"/api/v1/products/{product_id}", internal=False)
        data = (raw or {}).get("data", raw) or {}
        slug = data.get("slug")
        return str(slug) if slug else None

    def variant_product_id(self, variant_id: UUID) -> UUID | None:
        raw = self._get(f"/internal/v1/variants/{variant_id}/sale-snapshot", internal=True)
        return UUID(str(raw["productId"])) if raw and raw.get("productId") else None

    def priority_product_ids(self, channel: str, timeout_seconds: float | None = None) -> set[UUID]:
        """Products the admin marked for `channel` in Catalog's sales priorities (status and stock not checked)."""
        path = f"/internal/v1/sales-priorities/{channel}/product-ids"
        try:
            response = self.client.get(self.base_url + path, headers=self.internal_headers,
                                       timeout=timeout_seconds or self.client.timeout)
        except httpx.HTTPError as error:
            raise CatalogUnavailable(f"Catalog request failed: {type(error).__name__}") from error
        if response.status_code >= 400:
            raise CatalogUnavailable(f"Catalog returned HTTP {response.status_code} for {path}")
        try:
            return {UUID(str(value)) for value in response.json()["productIds"]}
        except (KeyError, TypeError, ValueError) as error:
            raise CatalogUnavailable(f"Catalog returned an invalid body for {path}") from error


PRIORITY_CHANNEL = "RECOMMENDATION"
PRIORITY_CACHE_SECONDS = 60.0
PRIORITY_TIMEOUT_SECONDS = 1.0


class PriorityProducts:
    """Process-wide view of the RECOMMENDATION sales-priority list, refreshed at most once per `ttl_seconds`.

    Recommendations must never fail or slow down because of Catalog: an error or timeout yields an empty
    set (normal ranking) and is cached for the same period, so a Catalog outage costs one short wait a minute.
    """

    def __init__(self, fetch: Callable[[], set[UUID]], ttl_seconds: float = PRIORITY_CACHE_SECONDS,
                 clock: Callable[[], float] = time.monotonic):
        self._fetch = fetch
        self._ttl = ttl_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._value: frozenset[UUID] = frozenset()
        self._expires_at: float | None = None

    def ids(self) -> frozenset[UUID]:
        with self._lock:
            now = self._clock()
            if self._expires_at is not None and now < self._expires_at:
                return self._value
            try:
                self._value = frozenset(self._fetch())
            except Exception as error:  # noqa: BLE001 - any failure falls back to normal ranking
                logger.warning("Could not load recommendation sales priorities (%s); using normal ranking",
                               type(error).__name__)
                self._value = frozenset()
            self._expires_at = now + self._ttl
            return self._value


def catalog_priority_products(settings: Settings) -> PriorityProducts:
    """Priority list backed by Catalog, or an always-empty list when no Catalog token is configured."""
    if not settings.catalog_service_token.strip():
        logger.warning("CATALOG_SERVICE_TOKEN is not set; recommendation sales priorities are disabled")
        return PriorityProducts(set)
    client = HttpCatalogClient(settings)
    return PriorityProducts(lambda: client.priority_product_ids(PRIORITY_CHANNEL, PRIORITY_TIMEOUT_SECONDS))


def build_snapshot(document: CatalogDocument, slug: str | None) -> ProductSnapshot:
    """Turn a Catalog index document into the snapshot stored in `catalog_products`.

    Only ACTIVE variants count toward price and availability, matching the storefront list query.
    """
    raw = document.raw
    variants = [v for v in raw.get("variants") or [] if str(v.get("status")) == "ACTIVE"]
    prices = [float(v["price"]) for v in variants if v.get("price") is not None]
    available = sum(max(0, int(v.get("availableQuantity") or 0)) for v in variants)
    images = sorted(raw.get("images") or [], key=lambda image: int(image.get("sortOrder") or 0))
    thumbnail = images[0].get("url") if images else None
    return ProductSnapshot(
        id=document.product_id,
        name=str(raw.get("name") or ""),
        slug=slug or str(document.product_id),
        thumbnailUrl=thumbnail,
        thumbnail=thumbnail,
        productType=raw.get("productType"),
        minPrice=min(prices) if prices else None,
        maxPrice=max(prices) if prices else None,
        availableQuantity=available,
        status=document.status,
        categoryId=raw.get("categoryId"),
        brandId=raw.get("brandId"),
        gender=raw.get("gender"),
        sportCodes=sorted(set(raw.get("sportCodes") or [])),
        colorFamilies=sorted({str(v["colorFamily"]) for v in variants if v.get("colorFamily")}),
    )
