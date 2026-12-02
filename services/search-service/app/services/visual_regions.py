"""Bounded overlapping regions for the opt-in visual search experiment."""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image, ImageChops, ImageStat


MIN_RESCUE_SCORE = 0.73
MAX_FOCUS_SCORE_LOSS = 0.08
MIN_SAME_CATEGORY_GAIN = 0.04
MAX_OBJECT_REGION_SCORE_LOSS = 0.08
ACCESSORY_TYPE_MARGIN = 1.5
ACCESSORY_TYPES = {
    "0f192014-452e-44d8-93bb-aacfa55399ab": "accessory-bottle",
    "73c01f88-cb97-48bb-83c4-ffdc20ad36db": "accessory-wristband",
    "770314ec-4470-4d79-a42c-d779c2ce616c": "accessory-socks",
    "c440bf6a-164d-4471-9df2-ed9e96bf1a16": "accessory-guards",
}


PixelBox = tuple[int, int, int, int]
RegionBox = tuple[float, float, float, float]


@dataclass(frozen=True)
class RankedRegion:
    box: RegionBox
    candidates: list[dict]
    object_aligned: bool = False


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
    """For the frozen pilot, narrow results when subtype and catalog match agree."""
    if not ranked or ranked[0]["category_group"] != "accessories":
        return ranked
    subtype = ACCESSORY_TYPES.get(str(ranked[0]["product_id"]))
    if subtype is None:
        return ranked
    other_types = set(ACCESSORY_TYPES.values()) - {subtype}
    if not all(key in scores for key in (*other_types, subtype)):
        return ranked
    next_best = max(scores[key] for key in other_types)
    if scores[subtype] <= 0 or scores[subtype] < ACCESSORY_TYPE_MARGIN * next_best:
        return ranked
    return [row for row in ranked if ACCESSORY_TYPES.get(str(row["product_id"])) == subtype]
