"""Offline evaluation of recommendation algorithms on a frozen split (docs/recommendation-design.md, section 7).

Every algorithm is trained only on rows strictly before the split's `trainUntil` and ranks the split's frozen
candidate set. Results go to `evidence/recommendation/<dataset>-<split>-<stage>-<date>.json`.

Phase 6 (`--stage phase6`) runs on DEV:
1. random baseline;
2. popularity with default weights and half-life in {none, 14, 7} days -> pick best;
3. popularity with the alternative weight set at the picked half-life (sensitivity only, never picked);
4. association rules, pure (no fill), on the 3 x 3 support/confidence grid -> pick best;
5. association rules filled with the picked popularity (the current serving behaviour).
Selection metric: mean NDCG@5 of FREQUENTLY_BOUGHT_TOGETHER cases; ties go to the simpler configuration.

Phase 7 (`--stage phase7`) runs on DEV with the phase 6 choices read from the phase 6 DEV report:
1. content-based item-item, SIMILAR vs COMPLEMENT -> pick (FBT NDCG@5, ties to SIMILAR);
2. layered hybrid for FBT: association rules -> picked content -> popularity;
3. HOME: user-profile content alone, and layered profile -> popularity, against popularity.

Priority stage (`--stage priority`, DEV only) measures what the admin sales-priority mode costs
(docs/recommendation-priority-stock-plan.md step 6). It rebuilds the serving FBT pool (rules -> content ->
popularity, 30 items) with the final configuration and applies `priority_order` at K = 5. The simulated admin
list P is the N candidates with the fewest training purchases (ties by id), N in {5, 10}: products a shop would
want to push. Reported: NDCG@5, HR@5, P@5 and Priority Share@5 with and without the mode, plus a paired
bootstrap of the NDCG@5 difference. Only @5 numbers are meaningful in this stage (lists hold 5 items).

Final stage (`--stage final`, design 7.9) evaluates the configurations chosen on DEV, under short fixed names,
and the pre-registered paired comparisons. It may run on DEV as a dry run. On TEST it needs `--final`, and a
second TEST run is refused unless `--rerun-reason` explains why (both reports are kept).

The TEST split may only be evaluated once with final configurations, so it needs `--final`.

Usage:
    python scripts/evaluate_offline.py --dataset ../datasets/recommendation/synthetic-v1 --split dev --stage phase6
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.content import (  # noqa: E402
    build_items, item_scores, layered, price_thresholds, profile_scores, user_profile)
from app.domain import (  # noqa: E402
    ALTERNATIVE_EVENT_WEIGHTS, BasketRow, training_checksum, EVENT_WEIGHTS, PRIORITY_CANDIDATE_POOL, WeightedEvent,
    mine_association_rules, popularity_scores, priority_order, rank_by_score, rank_rules)
from app.metrics import (  # noqa: E402
    METRICS, bootstrap_ci, case_metrics, coverage_at_k, grouped_mean, mean, paired_bootstrap, priority_share_at_k)
from app.offline_split import before, checksum, parse  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
K_VALUES = (5, 10)
MAX_K = max(K_VALUES)
SEED = 20261117
HALF_LIVES = (None, 14.0, 7.0)                      # ordered from simplest to most complex
SUPPORTS = (0.02, 0.01, 0.005)                      # higher threshold = fewer rules = simpler
CONFIDENCES = (0.20, 0.10, 0.05)


@dataclass
class TrainingData:
    events: list[WeightedEvent]
    baskets: list[set[str]]
    bought_by_user: dict[str, set[str]]
    events_by_user: dict[str, list[WeightedEvent]]


@dataclass(frozen=True)
class Config:
    name: str
    algorithm: str
    params: dict
    fbt: Callable[[str, list[str], str], list[str]] | None = None  # (source, candidates, case key) -> ranking
    home: Callable[[str, list[str]], list[str]] | None = None       # (user, candidates) -> ranking


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def training_data(interactions: list[dict], baskets: list[dict], cutoff: datetime) -> TrainingData:
    train_interactions, train_baskets = before(interactions, cutoff), before(baskets, cutoff)
    events = [WeightedEvent(row["productId"], row["eventType"], parse(row["occurredAt"]),
                            row.get("userRef") or row.get("anonymousId")) for row in train_interactions]
    bought: dict[str, set[str]] = {}
    for basket in train_baskets:
        moment = parse(basket["occurredAt"])
        events.extend(WeightedEvent(pid, "PURCHASE", moment, basket["userRef"]) for pid in basket["productIds"])
        bought.setdefault(basket["userRef"], set()).update(basket["productIds"])
    by_user: dict[str, list[WeightedEvent]] = {}
    for event in events:
        if event.actor is not None:
            by_user.setdefault(event.actor, []).append(event)
    return TrainingData(events, [set(b["productIds"]) for b in train_baskets], bought, by_user)


def random_config(data: TrainingData) -> Config:
    def ranking(key: str, candidates: list[str], exclude: set[str]) -> list[str]:
        pool = [item for item in candidates if item not in exclude]
        return random.Random(f"{SEED}:{key}").sample(pool, min(MAX_K, len(pool)))
    return Config("random", "RANDOM", {"seed": SEED},
                  fbt=lambda source, candidates, key: ranking(key, candidates, {source}),
                  home=lambda user, candidates: ranking(user, candidates, data.bought_by_user.get(user, set())))


def popularity_config(data: TrainingData, cutoff: datetime, half_life: float | None,
                      weights: dict[str, float], label: str) -> Config:
    scores = popularity_scores(data.events, cutoff, half_life, weights)
    name = f"popularity-{label}-hl{'none' if half_life is None else int(half_life)}"
    return Config(name, "POPULARITY", {"halfLifeDays": half_life, "weights": label, "eventWeights": weights},
                  fbt=lambda source, candidates, key: rank_by_score(scores, candidates, {source}, MAX_K),
                  home=lambda user, candidates: rank_by_score(scores, candidates,
                                                              data.bought_by_user.get(user, set()), MAX_K))


def association_config(data: TrainingData, min_support: float, min_confidence: float,
                       fill: Config | None = None) -> Config:
    name = f"association-s{min_support}-c{min_confidence}" + (f"+{fill.name}" if fill else "")
    rules = mine_association_rules(data.baskets, name, min_support, min_confidence, 1.0)

    def fbt(source: str, candidates: list[str], key: str) -> list[str]:
        allowed = set(candidates)
        ranked = [rule.consequent for rule in rank_rules(rules, {source}, len(rules))
                  if rule.consequent in allowed][:MAX_K]
        if fill is not None and len(ranked) < MAX_K:
            ranked += [item for item in fill.fbt(source, candidates, key) if item not in ranked][:MAX_K - len(ranked)]
        return ranked

    params = {"minSupport": min_support, "minConfidence": min_confidence, "minLift": 1.0, "rules": len(rules),
              "fill": fill.name if fill else None}
    return Config(name, "ASSOCIATION_RULE" if fill is None else "ASSOCIATION_RULE+POPULARITY", params, fbt=fbt)


def evaluate(config: Config, split: dict) -> dict:
    candidates = split["candidates"]["productIds"]
    result = {"name": config.name, "algorithm": config.algorithm, "params": config.params, "tasks": {}}
    tasks = []
    if config.fbt is not None:
        tasks.append(("fbt", split["fbt"]["cases"], lambda case: config.fbt(case["sourceProductId"], candidates,
                                                                              case["caseId"]),
                      lambda case: {pid: 1 for pid in case["relevant"]}, "orderId"))
    if config.home is not None:
        tasks.append(("home", split["home"]["cases"], lambda case: config.home(case["userRef"], candidates),
                      lambda case: case["relevant"], "userRef"))
    result["_perCase"] = {}
    for task, cases, rank, relevant_of, group_key in tasks:
        lists = [rank(case) for case in cases]
        result["_perCase"][task] = {
            "groups": [case[group_key] for case in cases], "segments": [case["segment"] for case in cases],
            "ndcg@5": [case_metrics(lists[i], relevant_of(case), 5)["ndcg"] for i, case in enumerate(cases)]}
        segments = {"all": list(range(len(cases)))}
        for segment in ("warm", "cold"):
            segments[segment] = [i for i, case in enumerate(cases) if case["segment"] == segment]
        task_result = {}
        for segment, indices in segments.items():
            rows = {"n": len(indices)}
            for k in K_VALUES:
                per_case = [case_metrics(lists[i], relevant_of(cases[i]), k) for i in indices]
                groups = [cases[i][group_key] for i in indices]
                for metric in METRICS:
                    values = [row[metric] for row in per_case]
                    low, high = bootstrap_ci(values, groups, SEED)
                    rows[f"{metric}@{k}"] = {"mean": round(mean(values), 4),
                                             "ci95": [round(low, 4), round(high, 4)]}
                    if task == "fbt":
                        rows[f"{metric}@{k}"]["perOrder"] = round(grouped_mean(values, groups), 4)
                rows[f"coverage@{k}"] = round(coverage_at_k([lists[i] for i in indices], candidates, k), 4)
            rows["shortLists"] = sum(1 for i in indices if len(lists[i]) < MAX_K)
            task_result[segment] = rows
        result["tasks"][task] = task_result
    return result


def ranked(scores: dict[str, float], exclude: set[str], limit: int = MAX_K) -> list[str]:
    """Only scored items (content never pads with unrelated products), best first, ties by id."""
    return sorted((i for i in scores if i not in exclude), key=lambda i: (-scores[i], i))[:limit]


def content_items(snapshot: dict, candidates: list[str]) -> dict:
    """Content features of every catalog product; price bands come from the candidate set (design 5.4)."""
    rows = [{**row, "id": row["productId"]} for row in snapshot["products"]]
    allowed = set(candidates)
    return build_items(rows, price_thresholds(row["minPrice"] for row in rows if row["id"] in allowed))


def content_config(items: dict, mode: str) -> Config:
    def fbt(source: str, candidates: list[str], key: str) -> list[str]:
        return ranked(item_scores([source], items, candidates, mode), {source})
    return Config(f"content-{mode.lower()}", "SIMILAR_CONTENT", {"mode": mode, "features": "attribute Jaccard"},
                  fbt=fbt)


def hybrid_fbt_config(rules: Config, content: Config, popularity: Config) -> Config:
    def fbt(source: str, candidates: list[str], key: str) -> list[str]:
        layers = [rules.fbt(source, candidates, key), content.fbt(source, candidates, key),
                  popularity.fbt(source, candidates, key)]
        return [item for item, _ in layered(layers, MAX_K)]
    return Config(f"hybrid-{rules.name}>{content.name}>{popularity.name}", "HYBRID_LAYERED",
                  {"layers": [rules.name, content.name, popularity.name]}, fbt=fbt)


def profile_configs(data: TrainingData, items: dict, cutoff: datetime, half_life: float | None,
                    popularity: Config) -> list[Config]:
    def profile_ranking(user: str, candidates: list[str]) -> list[str]:
        profile = user_profile(data.events_by_user.get(user, []), items, cutoff, half_life)
        if not profile:
            return []
        return ranked(profile_scores(profile, items, candidates), data.bought_by_user.get(user, set()))

    def hybrid(user: str, candidates: list[str]) -> list[str]:
        return [item for item, _ in layered([profile_ranking(user, candidates), popularity.home(user, candidates)],
                                            MAX_K)]
    params = {"halfLifeDays": half_life, "profile": "normalised weighted feature counts"}
    return [Config("content-profile", "SIMILAR_CONTENT", params, home=profile_ranking),
            Config(f"hybrid-content-profile>{popularity.name}", "HYBRID_LAYERED",
                   {**params, "layers": ["content-profile", popularity.name]}, home=hybrid)]


def score(result: dict) -> float:
    return result["tasks"]["fbt"]["all"]["ndcg@5"]["mean"]


def pick(results: list[dict]) -> dict:
    """Best NDCG@5; `results` is ordered simplest first, so the first maximum wins ties."""
    best = results[0]
    for result in results[1:]:
        if score(result) > score(best):
            best = result
    return best


def phase6(data: TrainingData, cutoff: datetime, split: dict) -> tuple[list[dict], dict]:
    results = [evaluate(random_config(data), split)]

    popularity = {}
    for half_life in HALF_LIVES:
        config = popularity_config(data, cutoff, half_life, EVENT_WEIGHTS, "default")
        popularity[config.name] = config
        results.append(evaluate(config, split))
    best_popularity = pick([r for r in results if r["algorithm"] == "POPULARITY"])
    chosen_half_life = best_popularity["params"]["halfLifeDays"]
    sensitivity = evaluate(popularity_config(data, cutoff, chosen_half_life, ALTERNATIVE_EVENT_WEIGHTS,
                                             "alternative"), split)
    sensitivity["sensitivityOnly"] = True
    results.append(sensitivity)

    association = [evaluate(association_config(data, s, c), split) for s in SUPPORTS for c in CONFIDENCES]
    results.extend(association)
    best_association = pick(association)
    filled = association_config(data, best_association["params"]["minSupport"],
                                best_association["params"]["minConfidence"], popularity[best_popularity["name"]])
    results.append(evaluate(filled, split))

    selection = {"metric": "fbt.all.ndcg@5.mean", "tieBreak": "simpler configuration (listed first)",
                 "popularity": best_popularity["name"], "association": best_association["name"],
                 "popularitySensitivity": {"default": score(best_popularity), "alternative": score(sensitivity)}}
    return results, selection


def phase7(data: TrainingData, cutoff: datetime, split: dict, snapshot: dict, phase6_report: dict
           ) -> tuple[list[dict], dict]:
    chosen = phase6_report["selection"]
    by_name = {r["name"]: r for r in phase6_report["results"]}
    pop_params = by_name[chosen["popularity"]]["params"]
    rule_params = by_name[chosen["association"]]["params"]
    popularity = popularity_config(data, cutoff, pop_params["halfLifeDays"], EVENT_WEIGHTS, "default")
    rules = association_config(data, rule_params["minSupport"], rule_params["minConfidence"])
    items = content_items(snapshot, split["candidates"]["productIds"])

    results = [evaluate(popularity, split),
               evaluate(association_config(data, rule_params["minSupport"], rule_params["minConfidence"],
                                           popularity), split)]
    for result in results:
        result["reference"] = "phase 6 choice"
    contents = {mode: content_config(items, mode) for mode in ("SIMILAR", "COMPLEMENT")}
    content_results = [evaluate(config, split) for config in contents.values()]
    results.extend(content_results)
    best_content = pick(content_results)
    hybrid = evaluate(hybrid_fbt_config(rules, contents[best_content["params"]["mode"]], popularity), split)
    results.append(hybrid)
    results.extend(evaluate(config, split)
                   for config in profile_configs(data, items, cutoff, pop_params["halfLifeDays"], popularity))

    singles = [r for r in results if "fbt" in r["tasks"] and r["algorithm"] in ("POPULARITY", "SIMILAR_CONTENT")]
    singles.append(evaluate(rules, split))
    single_best = max(singles, key=score)
    selection = {"metric": "fbt.all.ndcg@5.mean", "phase6Report": phase6_report["_path"],
                 "popularity": popularity.name, "association": rules.name, "content": best_content["name"],
                 "hybridFbt": hybrid["name"],
                 "rq3HybridAtLeastBestSingle": {"hybrid": score(hybrid), "bestSingle": single_best["name"],
                                                "bestSingleScore": score(single_best),
                                                "holds": score(hybrid) >= score(single_best)}}
    return results, selection


def training_fingerprint(dataset: Path, cutoff: datetime) -> dict:
    interactions = before(read_jsonl(dataset / "interactions.jsonl"), cutoff)
    baskets = before(read_jsonl(dataset / "order_baskets.jsonl"), cutoff)
    rows = [BasketRow(b["orderId"], tuple(b["productIds"]), parse(b["occurredAt"])) for b in baskets]
    return {"cutoff": cutoff.strftime("%Y-%m-%dT%H:%M:%SZ"), "basketChecksum": training_checksum(rows),
            "interactionChecksum": checksum(sorted(interactions, key=lambda row: row["eventId"]))}


# Pre-registered in docs/recommendation-design.md 7.9 before TEST was run. (id, research question, task,
# segment, left, right): "left better" needs the 95% CI of mean(left - right) NDCG@5 to exclude 0.
COMPARISONS = (
    ("C1", "RQ1", "fbt", "warm", "association", "popularity"),
    ("C2", "RQ1", "fbt", "all", "association+popularity", "popularity"),
    ("C3", "RQ2", "fbt", "cold", "content-complement", "popularity"),
    ("C4", "RQ2", "fbt", "cold", "hybrid-fbt", "association+popularity"),
    ("C5", "RQ3", "fbt", "all", "hybrid-fbt", "association"),
    ("C6", "RQ3", "fbt", "all", "hybrid-fbt", "content-complement"),
    ("C7", "RQ3", "fbt", "all", "hybrid-fbt", "popularity"),
    ("C8", "RQ4", "home", "warm", "content-profile", "popularity"),
    ("C9", "RQ4", "home", "all", "hybrid-home", "popularity"),
)


def final_configs(data: TrainingData, cutoff: datetime, split: dict, snapshot: dict, phase6_report: dict,
                  phase7_report: dict) -> list[Config]:
    """The DEV-chosen configurations under short names (recommendation_models.version is varchar(50))."""
    by_name = {r["name"]: r for r in phase6_report["results"]}
    pop = by_name[phase6_report["selection"]["popularity"]]["params"]
    rule = by_name[phase6_report["selection"]["association"]]["params"]
    mode = {r["name"]: r for r in phase7_report["results"]}[phase7_report["selection"]["content"]]["params"]["mode"]
    popularity = popularity_config(data, cutoff, pop["halfLifeDays"], EVENT_WEIGHTS, "default")
    rules = association_config(data, rule["minSupport"], rule["minConfidence"])
    items = content_items(snapshot, split["candidates"]["productIds"])
    content = content_config(items, mode)
    profile, hybrid_home = profile_configs(data, items, cutoff, pop["halfLifeDays"], popularity)
    named = [
        ("random", random_config(data)),
        ("popularity", popularity),
        ("association", rules),
        ("association+popularity", association_config(data, rule["minSupport"], rule["minConfidence"], popularity)),
        (f"content-{mode.lower()}", content),
        ("hybrid-fbt", hybrid_fbt_config(rules, content, popularity)),
        ("content-profile", profile),
        ("hybrid-home", hybrid_home),
    ]
    return [replace(config, name=name, params={**config.params, "devName": config.name}) for name, config in named]


def compare(results: list[dict]) -> list[dict]:
    by_name = {r["name"]: r for r in results}
    rows = []
    for cid, rq, task, segment, left, right in COMPARISONS:
        a, b = by_name[left]["_perCase"][task], by_name[right]["_perCase"][task]
        keep = [i for i, seg in enumerate(a["segments"]) if segment == "all" or seg == segment]
        row = {"id": cid, "researchQuestion": rq, "task": task, "segment": segment, "left": left, "right": right,
               "metric": "ndcg@5"}
        if len(keep) < 30:
            row.update({"n": len(keep), "verdict": "not enough cases (< 30)"})
        else:
            row.update(paired_bootstrap([a["ndcg@5"][i] for i in keep], [b["ndcg@5"][i] for i in keep],
                                        [a["groups"][i] for i in keep], SEED))
        rows.append(row)
    return rows


def final(data: TrainingData, cutoff: datetime, split: dict, snapshot: dict, phase6_report: dict,
          phase7_report: dict) -> tuple[list[dict], dict]:
    results = [evaluate(config, split)
               for config in final_configs(data, cutoff, split, snapshot, phase6_report, phase7_report)]
    selection = {"chosenOnDev": {"phase6Report": phase6_report["_path"], "phase7Report": phase7_report["_path"]},
                 "comparisons": compare(results)}
    return results, selection


PRIORITY_K = 5
PRIORITY_SET_SIZES = (5, 10)


def slowest_sellers(data: TrainingData, candidates: list[str], size: int) -> list[str]:
    """The simulated admin list: candidates bought least often in training baskets, ties by id."""
    counts = {pid: 0 for pid in candidates}
    for basket in data.baskets:
        for pid in basket:
            if pid in counts:
                counts[pid] += 1
    return sorted(candidates, key=lambda pid: (counts[pid], pid))[:size]


def serving_pool_config(data: TrainingData, cutoff: datetime, split: dict, snapshot: dict, phase6_report: dict,
                        phase7_report: dict, priority: frozenset[str], name: str) -> Config:
    """RecommendationService.recommend for one source product, on the final DEV configuration.

    Layers fill a pool of PRIORITY_CANDIDATE_POOL items; rule and positive-score content items count as relevant.
    With an empty `priority` this returns the normal top K (priority_order leaves the prefix unchanged).
    """
    by_name = {r["name"]: r for r in phase6_report["results"]}
    pop = by_name[phase6_report["selection"]["popularity"]]["params"]
    rule = by_name[phase6_report["selection"]["association"]]["params"]
    mode = {r["name"]: r for r in phase7_report["results"]}[phase7_report["selection"]["content"]]["params"]["mode"]
    pop_scores = popularity_scores(data.events, cutoff, pop["halfLifeDays"], EVENT_WEIGHTS)
    rules = mine_association_rules(data.baskets, "priority-eval", rule["minSupport"], rule["minConfidence"], 1.0)
    items = content_items(snapshot, split["candidates"]["productIds"])

    def fbt(source: str, candidates: list[str], key: str) -> list[str]:
        allowed = set(candidates)
        rule_layer = [r.consequent for r in rank_rules(rules, {source}, len(rules))
                      if r.consequent in allowed][:PRIORITY_CANDIDATE_POOL]
        content = item_scores([source], items, candidates, mode)
        content_layer = ranked(content, {source}, PRIORITY_CANDIDATE_POOL)
        popular_layer = rank_by_score(pop_scores, candidates, {source}, PRIORITY_CANDIDATE_POOL)
        pool = layered([rule_layer, content_layer, popular_layer], PRIORITY_CANDIDATE_POOL)
        flags = [(pid, layer == 0 or (layer == 1 and content.get(pid, 0) > 0)) for pid, layer in pool]
        return [flags[index][0] for index, _ in priority_order(flags, priority, PRIORITY_K)]

    params = {"layers": ["association", f"content-{mode.lower()}", "popularity"], "pool": PRIORITY_CANDIDATE_POOL,
              "k": PRIORITY_K, "priorityProducts": sorted(priority)}
    return Config(name, "PRIORITY" if priority else "HYBRID_LAYERED", params, fbt=fbt)


def priority_stage(data: TrainingData, cutoff: datetime, split: dict, snapshot: dict, phase6_report: dict,
                   phase7_report: dict) -> tuple[list[dict], dict]:
    candidates = split["candidates"]["productIds"]
    cases = split["fbt"]["cases"]

    def run(priority: frozenset[str], name: str) -> tuple[dict, list[list[str]]]:
        config = serving_pool_config(data, cutoff, split, snapshot, phase6_report, phase7_report, priority, name)
        lists = [config.fbt(case["sourceProductId"], candidates, case["caseId"]) for case in cases]
        return evaluate(config, split), lists

    def summary(result: dict, lists: list[list[str]], priority: frozenset[str]) -> dict:
        rows = result["tasks"]["fbt"]["all"]
        shares = [priority_share_at_k(ranking, priority, PRIORITY_K) for ranking in lists]
        groups = [case["orderId"] for case in cases]
        low, high = bootstrap_ci(shares, groups, SEED)
        return {**{f"{m}@5": rows[f"{m}@5"] for m in ("ndcg", "hit_rate", "precision")},
                "priority_share@5": {"mean": round(mean(shares), 4), "ci95": [round(low, 4), round(high, 4)]},
                "casesWithPriority": sum(1 for share in shares if share > 0)}

    baseline, baseline_lists = run(frozenset(), "serving-normal")
    results, rows = [baseline], []
    for size in PRIORITY_SET_SIZES:
        priority = frozenset(slowest_sellers(data, candidates, size))
        result, lists = run(priority, f"serving-priority-n{size}")
        results.append(result)
        groups = result["_perCase"]["fbt"]["groups"]
        rows.append({
            "prioritySetSize": size, "priorityProducts": sorted(priority),
            "normal": summary(baseline, baseline_lists, priority),
            "priority": summary(result, lists, priority),
            "ndcg@5Difference": paired_bootstrap(result["_perCase"]["fbt"]["ndcg@5"],
                                                 baseline["_perCase"]["fbt"]["ndcg@5"], groups, SEED)})
    selection = {"purpose": "cost of the admin sales-priority mode on DEV; nothing is selected",
                 "prioritySet": "N candidates with the fewest training purchases, ties by product id",
                 "k": PRIORITY_K, "maxPriorityShare": 0.6, "pool": PRIORITY_CANDIDATE_POOL,
                 "chosenOnDev": {"phase6Report": phase6_report["_path"], "phase7Report": phase7_report["_path"]},
                 "comparisons": rows}
    return results, selection


def latest_report(dataset: str, split: str, stage: str) -> Path:
    reports = sorted((REPO_ROOT / "evidence/recommendation").glob(f"{dataset}-{split}-{stage}-*.json"))
    if not reports:
        raise SystemExit(f"no {stage} report for {dataset}/{split}; run that stage first")
    return reports[-1]


def git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def print_table(results: list[dict]) -> None:
    header = f"{'config':<52}{'P@5':>7}{'R@5':>7}{'HR@5':>7}{'NDCG@5':>8}{'NDCG@10':>9}{'Cov@5':>7}{'short':>7}"
    print(header)
    for result in results:
        if "fbt" not in result["tasks"]:
            continue
        rows = result["tasks"]["fbt"]["all"]
        print(f"{result['name']:<52}{rows['precision@5']['mean']:>7.3f}{rows['recall@5']['mean']:>7.3f}"
              f"{rows['hit_rate@5']['mean']:>7.3f}{rows['ndcg@5']['mean']:>8.3f}{rows['ndcg@10']['mean']:>9.3f}"
              f"{rows['coverage@5']:>7.3f}{rows['shortLists']:>7}")


def guard_test_split(split: str, stage: str, final_flag: bool, previous_runs: list[str], rerun_reason: str | None
               ) -> str | None:
    """Why this run must not happen, or None. TEST is touched once, only by the final stage."""
    if split != "test":
        return None
    if not final_flag:
        return "TEST is evaluated once with final configurations; pass --final deliberately"
    if stage != "final":
        return "only the final stage may run on TEST; choose configurations on DEV"
    if previous_runs and not (rerun_reason or "").strip():
        return (f"TEST was already evaluated ({previous_runs[-1]}); "
                "pass --rerun-reason only for a documented, non-tuning reason")
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--split", required=True, choices=("dev", "test"))
    parser.add_argument("--stage", required=True, choices=("phase6", "phase7", "final", "priority"))
    parser.add_argument("--final", action="store_true", help="required to evaluate the TEST split")
    parser.add_argument("--rerun-reason", help="required to evaluate TEST again; recorded in the report")
    args = parser.parse_args()
    previous_test_runs = sorted((REPO_ROOT / "evidence/recommendation").glob(
        f"{args.dataset.resolve().name}-test-final-*.json"))
    problem = guard_test_split(args.split, args.stage, args.final, [p.name for p in previous_test_runs], args.rerun_reason)
    if problem:
        parser.error(problem)

    dataset = args.dataset.resolve()
    split_manifest = json.loads((REPO_ROOT / f"evidence/recommendation/{dataset.name}-splits-manifest.json")
                                .read_text(encoding="utf-8"))
    generator_manifest = json.loads((REPO_ROOT / split_manifest["generatorManifest"]).read_text(encoding="utf-8"))
    split_path = dataset / "splits" / f"{args.split}.json"
    if sha256_file(split_path) != split_manifest["files"][f"splits/{args.split}.json"]:
        parser.error(f"{split_path.name} does not match the split manifest")
    for name, output in generator_manifest["outputs"].items():
        if sha256_file(dataset / name) != output["sha256"]:
            parser.error(f"{name} does not match the generator manifest")

    split = json.loads(split_path.read_text(encoding="utf-8"))
    cutoff = parse(split["window"]["trainUntil"])
    started = time.perf_counter()
    data = training_data(read_jsonl(dataset / "interactions.jsonl"), read_jsonl(dataset / "order_baskets.jsonl"),
                         cutoff)
    def dev_report(stage: str) -> dict:
        path = latest_report(dataset.name, "dev", stage)  # configurations are always chosen on DEV
        loaded = json.loads(path.read_text(encoding="utf-8"))
        loaded["_path"] = path.relative_to(REPO_ROOT).as_posix()
        return loaded

    if args.stage == "phase6":
        results, selection = phase6(data, cutoff, split)
    else:
        config = json.loads((dataset / "config.json").read_text(encoding="utf-8"))
        snapshot = json.loads((REPO_ROOT / config["catalogSnapshot"]).read_text(encoding="utf-8"))
        if args.stage == "phase7":
            results, selection = phase7(data, cutoff, split, snapshot, dev_report("phase6"))
        elif args.stage == "priority":
            results, selection = priority_stage(data, cutoff, split, snapshot, dev_report("phase6"),
                                                dev_report("phase7"))
        else:
            results, selection = final(data, cutoff, split, snapshot, dev_report("phase6"), dev_report("phase7"))
    for result in results:
        result.pop("_perCase", None)

    run_at = datetime.now(timezone.utc)
    report = {
        "stage": args.stage, "dataset": dataset.name, "split": args.split, "window": split["window"],
        "runAt": run_at.isoformat(timespec="seconds"), "gitCommit": git_commit(),
        "inputs": {"split": {"path": f"splits/{args.split}.json",
                             "sha256": split_manifest["files"][f"splits/{args.split}.json"]},
                   "candidates": {"count": split["candidates"]["count"], "sha256": split["candidates"]["sha256"]},
                   "outputs": {name: output["sha256"] for name, output in generator_manifest["outputs"].items()}},
        "trainingRows": {"events": len(data.events), "baskets": len(data.baskets)},
        # Same basket checksum as recommendation_models.training_event_checksum in the service (design 7.8).
        "training": training_fingerprint(dataset, cutoff),
        "protocol": {"kValues": list(K_VALUES), "seed": SEED, "bootstrap": {"resamples": 1000, "level": 0.95,
                     "unit": {"fbt": "orderId", "home": "userRef"}}, "dcg": "linear gain, log2(i + 1) discount"},
        "selection": selection,
        "rerunReason": args.rerun_reason,
        "previousTestRuns": [path.name for path in previous_test_runs] if args.split == "test" else [],
        "results": results,
        "elapsedSeconds": round(time.perf_counter() - started, 2),
    }
    stamp = f"{run_at:%Y%m%dT%H%M%SZ}" if args.stage == "final" else f"{run_at:%Y%m%d}"  # never overwrite a final run
    out = REPO_ROOT / f"evidence/recommendation/{dataset.name}-{args.split}-{args.stage}-{stamp}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print_table(results)
    print(json.dumps(selection, indent=2))
    print(f"-> {out.relative_to(REPO_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
