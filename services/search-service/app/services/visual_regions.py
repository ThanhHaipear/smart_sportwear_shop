"""Bounded overlapping regions for the opt-in visual search experiment."""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from PIL import Image, ImageChops, ImageStat


MIN_RESCUE_SCORE = 0.73
MAX_FOCUS_SCORE_LOSS = 0.08
MIN_SAME_CATEGORY_GAIN = 0.04
MAX_OBJECT_REGION_SCORE_LOSS = 0.08
ACCESSORY_TYPE_MARGIN = 1.5
MAX_CONFLICTING_REGION_OVERLAP = 0.6
SHUTTLECOCK_SUBTYPE = "accessory-shuttlecock"
ACCESSORY_NAME_TERMS = {
    "accessory-guards": ("bao ve ong dong", "op ong dong", "chan ong dong", "shin guard", "shin guards"),
    "accessory-bottle": ("binh nuoc", "water bottle", "water bottles"),
    "accessory-wristband": ("bang tay", "bang co tay", "wristband", "wristbands"),
    "accessory-socks": ("tat", "vo bong da", "vo the thao", "sock", "socks"),
    SHUTTLECOCK_SUBTYPE: ("qua cau long", "cau long vu", "cau long nhua", "shuttlecock", "shuttlecocks"),
}


PixelBox = tuple[int, int, int, int]
RegionBox = tuple[float, float, float, float]


@dataclass(frozen=True)
class RankedRegion:
    box: RegionBox
    candidates: list[dict]
    object_aligned: bool = False
    category_scores: dict[str, float] | None = None


@dataclass(frozen=True)
class RegionOption:
    kind: str
    region: RankedRegion


def additional_region_boxes(image: Image.Image) -> list[tuple[PixelBox, bool]]:
    """Sample the torso and legs separately when the image has a complex background."""
    width, height = image.size
    if min(width, height) < 96 or foreground_box(image):
        return []
    return [
        ((round(left * width), round(top * height), round(right * width), round(bottom * height)), kit)
        for half_left, half_right in ((0.0, 0.5), (0.5, 1.0))
        for left, top, right, bottom, kit in (
            (half_left + 0.11, 0.41, half_right - 0.04, 0.68, False),
            (half_left + 0.15, 0.72, half_right - 0.06, 0.91, False),
            (half_left + 0.03, 0.14, half_right - 0.01, 0.68, True),
            (half_left + 0.07, 0.42, half_right - 0.04, 0.74, False),
        )
    ]


def accessory_subtype(row: dict) -> str | None:
    if row.get("category_group") != "accessories":
        return None
    name = (row.get("name") or "").casefold().replace("đ", "d")
    unaccented = "".join(char for char in unicodedata.normalize("NFKD", name) if not unicodedata.combining(char))
    words = " " + " ".join(re.findall(r"[a-z0-9]+", unaccented)) + " "
    return next((kind for kind, terms in ACCESSORY_NAME_TERMS.items()
                 if any(f" {term} " in words for term in terms)), None)


REGION_KINDS = ("tops", "bottoms", "uniforms", "accessory-socks", "accessory-guards", "shoes")


def region_kind(row: dict) -> str | None:
    category = row.get("category_group")
    return accessory_subtype(row) if category == "accessories" else category


def region_kind_scores(scores: dict[str, float]) -> dict[str, float]:
    """Combine the existing prompt scores by visible object category."""
    groups = {
        "tops": ("tops", "isolated-top"),
        "bottoms": ("bottoms", "isolated-bottom"),
        "uniforms": ("uniforms",),
        "shoes": ("shoes",),
        "unknown": ("unknown",),
        **{kind: (kind,) for kind in ACCESSORY_NAME_TERMS},
    }
    return {
        kind: max((score for key, score in scores.items()
                   if any(key == alias or key.startswith(alias + ":") for alias in aliases)), default=0.0)
        for kind, aliases in groups.items()
    }


def dominant_accessory_kind(
    ranked: list[dict], scores: dict[str, float], *, focused: list[dict] | None = None,
) -> str | None:
    """Keep an accessory-focused search on its primary object category."""
    if focused:
        kind = accessory_subtype(focused[0])
        if kind and focused[0]["similarity"] >= MIN_RESCUE_SCORE:
            return kind
        if region_kind(focused[0]) != region_kind(ranked[0] if ranked else {}):
            return None
    kind = accessory_subtype(ranked[0]) if ranked else None
    if kind is None:
        return None
    support = region_kind_scores(scores)
    other = max(score for key, score in support.items() if key != kind)
    return kind if support[kind] > 0 and support[kind] >= ACCESSORY_TYPE_MARGIN * other else None


def region_overlap(first: RegionBox, second: RegionBox) -> float:
    intersection = (max(0.0, min(first[2], second[2]) - max(first[0], second[0]))
                    * max(0.0, min(first[3], second[3]) - max(first[1], second[1])))
    smaller_area = min((box[2] - box[0]) * (box[3] - box[1]) for box in (first, second))
    return intersection / smaller_area if smaller_area > 0 else 0.0


def select_region_options(
    regions: list[tuple[RankedRegion, bool]], *, primary_kind: str | None = None,
    dominant_kind: str | None = None,
) -> list[RegionOption]:
    proposals: list[RegionOption] = []
    for region, _ in regions:
        if not region.candidates:
            continue
        best = region.candidates[0]
        kind = region_kind(best)
        if kind not in REGION_KINDS or best["similarity"] < MIN_RESCUE_SCORE:
            continue
        if dominant_kind and kind != dominant_kind:
            continue
        if region.category_scores is not None:
            support = region_kind_scores(region.category_scores)
            if support[kind] <= 0 or support[kind] < max(support.values()):
                continue
            if kind in ACCESSORY_NAME_TERMS:
                next_accessory = max(support[key] for key in ACCESSORY_NAME_TERMS if key != kind)
                if support[kind] < ACCESSORY_TYPE_MARGIN * next_accessory:
                    continue
        minimum = max(MIN_RESCUE_SCORE, best["similarity"] - 0.09)
        matches = [row for row in region.candidates
                   if row["similarity"] >= minimum and region_kind(row) == kind]
        if matches:
            proposals.append(RegionOption(kind, RankedRegion(region.box, matches, region.object_aligned)))

    choices: dict[str, RankedRegion] = {}
    for option in sorted(proposals, key=lambda item: (item.kind != primary_kind, -item.region.candidates[0]["similarity"])):
        if option.kind in choices:
            continue
        if any(region_overlap(option.region.box, existing.box) >= MAX_CONFLICTING_REGION_OVERLAP
               for existing in choices.values()):
            continue
        choices[option.kind] = option.region
    return [RegionOption(kind, choices[kind]) for kind in REGION_KINDS if kind in choices]


def dark_object_boxes(image: Image.Image) -> list[PixelBox]:
    """Find separate dark objects against a light background, even when worn."""
    if min(image.size) < 96:
        return []
    preview = image.convert("L")
    preview.thumbnail((128, 128))
    width, height = preview.size
    corners = [preview.getpixel(point) for point in ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1))]
    background_lightness = sorted(corners)[1]
    if background_lightness < 150:
        return []
    threshold = min(100, background_lightness - 65)
    mask = bytearray(preview.point(lambda value: int(value <= threshold)).tobytes())
    components = []
    for start, dark in enumerate(mask):
        if not dark:
            continue
        pending = [start]
        mask[start] = 0
        left, top, right, bottom = width, height, 0, 0
        count = 0
        while pending:
            y, x = divmod(pending.pop(), width)
            count += 1
            left, top = min(left, x), min(top, y)
            right, bottom = max(right, x + 1), max(bottom, y + 1)
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if 0 <= nx < width and 0 <= ny < height and mask[index := ny * width + nx]:
                    mask[index] = 0
                    pending.append(index)
        if left == 0 or right == width or top == 0 or bottom == height:
            continue
        if count >= width * height * 0.015 and min(right - left, bottom - top) >= 7:
            components.append((count, (left, top, right, bottom)))
    padding = max(2, round(min(width, height) * 0.025))
    return [
        (
            round(max(0, left - padding) * image.width / width),
            round(max(0, top - padding) * image.height / height),
            round(min(width, right + padding) * image.width / width),
            round(min(height, bottom + padding) * image.height / height),
        )
        for _, (left, top, right, bottom) in sorted(components, reverse=True)[:2]
    ]


def foreground_box(image: Image.Image) -> PixelBox | None:
    """Propose a foreground crop when the image has a uniform border."""
    preview = image.copy()
    preview.thumbnail((160, 160))
    width, height = preview.size
    corners = [preview.getpixel(point) for point in ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1))]
    if any(max(channel) - min(channel) > 24 for channel in zip(*corners, strict=True)):
        return None
    background = tuple(round(sum(channel) / 4) for channel in zip(*corners, strict=True))
    diff = ImageChops.difference(preview, Image.new("RGB", preview.size, background))
    for edge in ((0, 0, width, 1), (0, height - 1, width, height), (0, 0, 1, height), (width - 1, 0, width, height)):
        if max(ImageStat.Stat(diff.crop(edge)).mean) > 24:
            return None
    red, green, blue = diff.split()
    mask = ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda value: 255 if value > 35 else 0)
    box = mask.getbbox()
    if not box:
        return None
    left, top, right, bottom = box
    if not 0.04 <= (right - left) * (bottom - top) / (width * height) <= 0.95:
        return None
    padding = max(2, round(min(width, height) * 0.025))
    return (
        round(max(0, left - padding) * image.width / width),
        round(max(0, top - padding) * image.height / height),
        round(min(width, right + padding) * image.width / width),
        round(min(height, bottom + padding) * image.height / height),
    )


def image_region_boxes(image: Image.Image) -> list[PixelBox]:
    width, height = image.size
    if min(width, height) < 96:
        return []
    region_width, region_height = round(width * 0.56), round(height * 0.56)
    x_edge, y_edge = width - region_width, height - region_height
    offsets = ((0, 0), (x_edge, 0), (0, y_edge), (x_edge, y_edge), (x_edge // 2, y_edge // 2))
    boxes = [(x, y, x + region_width, y + region_height) for x, y in offsets]
    foreground = foreground_box(image)
    return [foreground, *boxes] if foreground and foreground not in boxes else boxes


def select_query_region(
    full: list[dict], regions: list[RankedRegion],
) -> tuple[list[dict], RegionBox | None]:
    full_match = full[0] if full else None
    eligible = []
    for region in regions:
        ranked = region.candidates
        if not ranked or ranked[0]["similarity"] < MIN_RESCUE_SCORE:
            continue
        match = ranked[0]
        if full_match:
            gain = match["similarity"] - full_match["similarity"]
            same_product = match["product_id"] == full_match["product_id"]
            same_category = match["category_group"] == full_match["category_group"]
            if not ((same_product and gain >= -MAX_FOCUS_SCORE_LOSS)
                    or (same_category and gain >= MIN_SAME_CATEGORY_GAIN)):
                continue
        eligible.append(region)
    best = max(eligible, key=lambda region: region.candidates[0]["similarity"], default=None)
    if not best:
        return full, None
    best_match = best.candidates[0]
    aligned = (
        region for region in eligible if region.object_aligned
        and region.candidates[0]["product_id"] == best_match["product_id"]
        and region.candidates[0]["similarity"] >= best_match["similarity"] - MAX_OBJECT_REGION_SCORE_LOSS
    )
    selected = max(aligned, key=lambda region: region.candidates[0]["similarity"], default=best)
    return selected.candidates, selected.box


def narrow_accessory_ranking(ranked: list[dict], scores: dict[str, float]) -> list[dict]:
    """Narrow results when the query and top Catalog match agree on the subtype."""
    if not ranked:
        return ranked
    subtype = accessory_subtype(ranked[0])
    if subtype is None:
        return ranked
    other_types = ACCESSORY_NAME_TERMS.keys() - {subtype, SHUTTLECOCK_SUBTYPE}
    if not all(key in scores for key in (*other_types, subtype)):
        return ranked
    next_best = max(scores[key] for key in other_types)
    if subtype != SHUTTLECOCK_SUBTYPE:
        next_best = max(next_best, scores.get(SHUTTLECOCK_SUBTYPE, 0.0))
    if scores[subtype] <= 0 or scores[subtype] < ACCESSORY_TYPE_MARGIN * next_best:
        return ranked
    return [row for row in ranked if accessory_subtype(row) == subtype]
