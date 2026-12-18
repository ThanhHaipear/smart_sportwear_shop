"""CTR and add-to-cart conversion of served recommendations."""
from __future__ import annotations

from collections import defaultdict


def funnel(rows: list[tuple]) -> list[dict]:
    """`rows` are (context_type, algorithm, request_id, product_id, event_type) of stored feedback.

    One (request, product) counts once per step, and each step only counts inside the one before it
    (a click needs an impression, an add-to-cart needs a click), so both rates stay between 0 and 1.
    """
    seen: dict[tuple[str, str], dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for context_type, algorithm, request_id, product_id, event_type in rows:
        seen[(context_type, algorithm)][event_type].add((request_id, product_id))
    result = []
    for (context_type, algorithm), events in sorted(seen.items()):
        impressions = events["RECOMMENDATION_IMPRESSION"]
        clicks = events["RECOMMENDATION_CLICK"] & impressions
        carts = events["ADD_TO_CART"] & clicks
        result.append({"contextType": context_type, "algorithm": algorithm, "impressions": len(impressions),
                       "clicks": len(clicks), "addToCarts": len(carts),
                       "ctr": round(len(clicks) / len(impressions), 4) if impressions else 0.0,
                       "conversionRate": round(len(carts) / len(clicks), 4) if clicks else 0.0})
    return result
