import time
from collections.abc import Callable
from datetime import datetime, timezone
from uuid import UUID

from app.content import MODES, build_items, item_scores, price_thresholds
from app.domain import (PRIORITY_CANDIDATE_POOL, ModelMetadata, mine_association_rules, priority_order, rank_rules,
                        training_checksum)
from app.repository import Repository
from app.schemas import ProductSnapshot, RecommendationItem, RecommendationResponse


def content_row(product: ProductSnapshot) -> dict:
    """Content features of a stored snapshot. Category and brand are compared by id."""
    return {"id": product.id, "productType": product.productType,
            "category": str(product.categoryId) if product.categoryId else None,
            "brand": str(product.brandId) if product.brandId else None, "gender": product.gender,
            "sportCodes": product.sportCodes, "colorFamilies": product.colorFamilies, "minPrice": product.minPrice}


# Thresholds chosen on DEV in phase 6 (evidence/recommendation/synthetic-v1-dev-phase6-20261117.json).
DEFAULT_MIN_SUPPORT = 0.005
DEFAULT_MIN_CONFIDENCE = 0.05


class RecommendationService:
    """Layered hybrid (docs/recommendation-design.md 5.5): association rules, then content, then popularity.

    Each layer only fills positions left empty by the previous ones, and every item keeps the reason code of
    the layer that produced it. `content_mode="OFF"` skips the content layer.
    """

    def __init__(self, repository: Repository, fallback_mode: str = "POPULAR", content_mode: str = "OFF",
                 priorities: Callable[[], frozenset[UUID]] | None = None):
        if content_mode != "OFF" and content_mode not in MODES:
            raise ValueError(f"unknown content mode {content_mode}")
        self.repository = repository
        self.fallback_mode = fallback_mode
        self.content_mode = content_mode
        # Admin sales priorities for the RECOMMENDATION channel; None or an empty set keeps normal ranking.
        self.priorities = priorities

    def recommend(self, sources: set[UUID], limit: int, kind: str,
                  user_ref: str | None = None) -> RecommendationResponse:
        started = time.perf_counter()
        priority_ids = self.priorities() if self.priorities else frozenset()
        # Priority mode ranks a wider pool, then promotes relevant priority products into the first `limit`.
        items, rules = self._layers(sources, max(limit, PRIORITY_CANDIDATE_POOL) if priority_ids else limit)
        ranking_mode = "NORMAL"
        if priority_ids:
            ranking_mode = "PRIORITY"
            order = priority_order([(item.product.id, self._relevant(item)) for item in items], priority_ids, limit)
            items = [self._promoted(items[index]) if promoted else items[index] for index, promoted in order]
        versions = {rule.model_version for rule in rules}
        response = RecommendationResponse(sourceProductId=next(iter(sources)) if len(sources)==1 else None,
            sourceProductIds=sorted(sources, key=str), type=kind,
            modelVersion=next(iter(versions)) if len(versions)==1 else "popularity-v1", items=items[:limit])
        # Latency covers ranking only (rules, content, popularity), not the logging write itself.
        latency_ms = round((time.perf_counter() - started) * 1000)
        self.repository.record_response(response, latency_ms, user_ref, ranking_mode)
        return response

    def _layers(self, sources: set[UUID], limit: int) -> tuple[list[RecommendationItem], list]:
        """Association rules, then content, then popularity, each filling what the previous layer left."""
        rules = rank_rules(self.repository.rules_for(sources), sources, limit)
        products = {product.id: product for product in self.repository.products([rule.consequent for rule in rules])}
        items = [RecommendationItem(product=products[rule.consequent], score=rule.confidence * rule.lift,
                algorithm="ASSOCIATION_RULE", reason="Frequently purchased together", support=rule.support,
                confidence=rule.confidence, lift=rule.lift, pairCount=rule.pair_count)
                 for rule in rules if rule.consequent in products]
        if len(items) < limit and self.content_mode != "OFF":
            items.extend(self._content(sources, sources | {item.product.id for item in items}, limit - len(items)))
        if len(items) < limit and self.fallback_mode == "POPULAR":
            excluded = sources | {item.product.id for item in items}
            items.extend(RecommendationItem(product=product, score=0, algorithm="POPULARITY",
                         reason="Popular active product") for product in self.repository.popular(excluded, limit-len(items)))
        return items, rules

    @staticmethod
    def _relevant(item: RecommendationItem) -> bool:
        """Only rule and content matches may be pushed above other products; popularity is not relevance."""
        return item.algorithm == "ASSOCIATION_RULE" or (item.algorithm == "SIMILAR_CONTENT" and item.score > 0)

    @staticmethod
    def _promoted(item: RecommendationItem) -> RecommendationItem:
        return item.model_copy(update={"algorithm": "PRIORITY", "reason": "Featured by the store"})

    def _content(self, sources: set[UUID], excluded: set[UUID], limit: int) -> list[RecommendationItem]:
        candidates = [p for p in self.repository.candidates() if p.id not in excluded]
        source_products = self.repository.snapshots(sorted(sources, key=str))
        if not candidates or not source_products:
            return []
        thresholds = price_thresholds(p.minPrice for p in candidates)
        items = build_items([content_row(p) for p in candidates + source_products], thresholds)
        scores = item_scores([p.id for p in source_products], items, [p.id for p in candidates], self.content_mode)
        by_id = {p.id: p for p in candidates}
        ranked = sorted(scores, key=lambda pid: (-scores[pid], str(pid)))[:limit]
        return [RecommendationItem(product=by_id[pid], score=scores[pid], algorithm="SIMILAR_CONTENT",
                                   reason="Matches the sport and style of the product") for pid in ranked]

    def rebuild(self, model_version: str, min_support: float = DEFAULT_MIN_SUPPORT,
                min_confidence: float = DEFAULT_MIN_CONFIDENCE, min_lift: float = 1.0,
                cutoff: datetime | None = None) -> int:
        """Mine rules from baskets strictly before `cutoff` (default: now) and record how the model was built."""
        cutoff = cutoff or datetime.now(timezone.utc)
        rows = self.repository.baskets_before(cutoff)
        rules = mine_association_rules([set(row.product_ids) for row in rows], model_version, min_support,
                                       min_confidence, min_lift)
        metadata = ModelMetadata("ASSOCIATION_RULE", {
            "minSupport": min_support, "minConfidence": min_confidence, "minLift": min_lift,
            "baskets": len(rows), "rules": len(rules), "pairs": "1->1, every pair in a basket",
            "defaultsChosenOn": "synthetic-v1 DEV, phase 6"}, cutoff, training_checksum(rows))
        self.repository.replace_rules(model_version, rules, metadata)
        return len(rules)
