"""Server-side attribution of browser feedback to the recommendation list that was actually served.

The browser only says "request R, product P". Whether that list exists, contained the product and belongs
to this visitor is checked here, and algorithm and position are taken from the stored list, never from the
browser. Pure functions, shared by the Postgres and in-memory repositories.
"""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from app.schemas import InteractionEvent

LIST_FEEDBACK_TYPES = frozenset({"RECOMMENDATION_IMPRESSION", "RECOMMENDATION_CLICK"})
ATTRIBUTED_TYPES = LIST_FEEDBACK_TYPES | {"ADD_TO_CART"}
# recommendation_requests.context_type -> the `source` a storefront block reports for that list.
SOURCE_BY_CONTEXT = {"FREQUENTLY_BOUGHT_TOGETHER": "PRODUCT_DETAIL_FBT", "CART_RECOMMENDATION": "CART_RECOMMENDATION"}


class InvalidAttribution(ValueError):
    """The event claims a recommendation that was not served to this visitor."""


@dataclass(frozen=True)
class ServedList:
    user_ref: str | None
    context_type: str
    items: dict[UUID, tuple[int, str]]  # product -> (rank starting at 1, algorithm)


@dataclass(frozen=True)
class Recorded:
    anonymous_id: str | None
    user_ref: str | None
    product_id: UUID | None
    event_type: str
    data_source: str


def attribute(event: InteractionEvent, served: ServedList | None, history: list[Recorded],
              verified_user_id: str | None) -> InteractionEvent | None:
    """Return the event to store, or None when it repeats feedback that was already counted."""
    if event.request_id is None:
        return event
    if event.event_type not in ATTRIBUTED_TYPES:
        return event.model_copy(update={"request_id": None})
    if served is None:
        raise InvalidAttribution("requestId does not match a served recommendation")
    if event.product_id not in served.items:
        raise InvalidAttribution("productId was not part of this recommendation")
    # A list served to an account belongs to it. A guest list is bound to the first session that reports it.
    if served.user_ref:
        if served.user_ref != (verified_user_id or "").strip():
            raise InvalidAttribution("requestId belongs to another user")
    elif history:
        recorded_users = {r.user_ref for r in history if r.user_ref}
        if event.user_ref and recorded_users and event.user_ref not in recorded_users:
            raise InvalidAttribution("requestId belongs to another user")
        same_session = any(
            (event.anonymous_id is not None and r.anonymous_id == event.anonymous_id)
            or (event.user_ref is not None and r.user_ref == event.user_ref)
            for r in history
        )
        if not same_session:
            raise InvalidAttribution("requestId belongs to another session")
    if event.event_type in LIST_FEEDBACK_TYPES and event.source != SOURCE_BY_CONTEXT.get(served.context_type):
        raise InvalidAttribution("source does not match the served recommendation")

    done = {r.event_type for r in history
            if r.product_id == event.product_id and r.data_source == event.data_source}
    if event.event_type in done:
        return None
    if event.event_type == "ADD_TO_CART" and "RECOMMENDATION_CLICK" not in done:
        # A real cart addition, but the customer did not pick it from this list: keep it, unattributed.
        return event.model_copy(update={"request_id": None})

    rank, algorithm = served.items[event.product_id]
    kept = {k: v for k, v in event.metadata.items()
            if k not in ("position", "algorithm", "modelVersion", "sourceProductId", "sourceProductIds")}
    return event.model_copy(update={"metadata": kept | {"position": rank - 1, "algorithm": algorithm}})
