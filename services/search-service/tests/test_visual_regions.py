from PIL import Image, ImageDraw

from app.services.visual_regions import (
    RankedRegion, dark_object_boxes, dominant_accessory_kind, image_region_boxes, narrow_accessory_ranking,
    select_query_region, select_region_options,
)


def test_regions_keep_corner_and_center_coverage_without_distorting_aspect_ratio():
    image = Image.new("RGB", (400, 200))
    image.putpixel((399, 199), (255, 0, 0))
    regions = [image.crop(box) for box in image_region_boxes(image)]

    assert len(regions) == 5
    assert all(region.size == (224, 112) for region in regions)
    assert regions[3].getpixel((223, 111)) == (255, 0, 0)
    assert image_region_boxes(Image.new("RGB", (80, 500))) == []


def test_region_must_meet_rescue_score():
    weak = [{"similarity": 0.725}]
    strong = [{"similarity": 0.76}]

    first, second = (0, 0, 0.56, 0.56), (0.44, 0.44, 1, 1)
    assert select_query_region([], [RankedRegion(first, weak)]) == ([], None)
    assert select_query_region([], [RankedRegion(first, weak), RankedRegion(second, strong)]) == (strong, second)


def test_focus_keeps_the_same_top_match_when_full_image_is_confident():
    full = [{"product_id": "shoes", "category_group": "shoes", "similarity": 0.91}]
    unrelated = [{"product_id": "bottle", "category_group": "accessories", "similarity": 0.99}]
    match = [{"product_id": "shoes", "category_group": "shoes", "similarity": 0.89}]
    first, second = (0, 0, 0.56, 0.56), (0.44, 0.44, 1, 1)
    assert select_query_region(full, [RankedRegion(first, unrelated)]) == (full, None)
    assert select_query_region(full, [RankedRegion(first, unrelated), RankedRegion(second, match)]) == (match, second)


def test_focus_uses_a_different_product_with_clear_gain_in_the_same_category():
    full = [{"product_id": "joggers", "category_group": "bottoms", "similarity": 0.685}]
    region = (0.44, 0.44, 1, 1)
    better = [{"product_id": "leggings", "category_group": "bottoms", "similarity": 0.756}]
    close = [{**better[0], "similarity": 0.724}]
    assert select_query_region(full, [RankedRegion(region, close)]) == (full, None)
    assert select_query_region(full, [RankedRegion(region, better)]) == (better, region)


def test_uniform_background_proposal_follows_off_center_foreground():
    image = Image.new("RGB", (400, 200), "white")
    ImageDraw.Draw(image).rectangle((240, 30, 339, 169), fill="red")
    proposal, *overlapping_boxes = image_region_boxes(image)
    assert len(overlapping_boxes) == 5
    left, top, right, bottom = proposal
    assert 225 <= left <= 240 and 15 <= top <= 30
    assert 340 <= right <= 355 and 170 <= bottom <= 185


def test_dark_worn_objects_get_separate_boxes_below_clothing():
    image = Image.new("RGB", (320, 320), "whitesmoke")
    drawing = ImageDraw.Draw(image)
    drawing.rectangle((90, 0, 265, 63), fill="black")
    drawing.rectangle((88, 60, 139, 260), fill="tan")
    drawing.rectangle((208, 60, 255, 230), fill="tan")
    drawing.rectangle((84, 100, 142, 234), fill="#27272a")
    drawing.rectangle((205, 91, 256, 204), fill="#27272a")
    first, second = dark_object_boxes(image)
    assert first[0] < 84 and 85 <= first[1] < 100 and first[3] > 234
    assert second[0] < 205 and 75 <= second[1] < 91 and second[3] > 204


def test_tight_region_can_replace_coarse_crop_with_similar_match_score():
    coarse = [{"product_id": "guard", "similarity": 0.85}]
    tight = [{"product_id": "guard", "similarity": 0.81}]
    coarse_box, tight_box = (0.4, 0, 1, 0.56), (0.57, 0.27, 0.82, 0.67)
    regions = [RankedRegion(coarse_box, coarse), RankedRegion(tight_box, tight, object_aligned=True)]
    assert select_query_region([], regions) == (tight, tight_box)


def test_options_keep_separate_results_for_items_in_one_image():
    shirt = {"category_group": "tops", "similarity": 0.85}
    shorts = {"category_group": "bottoms", "similarity": 0.81}
    socks = {"category_group": "accessories", "name": "Tất bóng đá White Match", "similarity": 0.80}
    guard = {"category_group": "accessories", "name": "Ốp bảo vệ ống đồng Red Guard", "similarity": 0.78}
    new_guard = {**guard, "product_id": "new-product", "name": "Bảo vệ ống đồng", "similarity": 0.76}
    socks_region = RankedRegion((0.55, 0.72, 0.94, 0.96), [socks, guard, new_guard],
                                category_scores={"accessory-socks": 0.15, "accessory-guards": 0.06})
    guard_region = RankedRegion((0.55, 0.40, 0.94, 0.70), [guard, new_guard],
                                category_scores={"accessory-guards": 0.15, "accessory-socks": 0.06})
    kit_box = (0.03, 0.14, 0.49, 0.68)
    regions = [
        (RankedRegion((0, 0, 0.48, 0.40), [shirt]), False),
        (RankedRegion((0.11, 0.41, 0.46, 0.68), [shorts]), False),
        (RankedRegion(kit_box, [shirt]), True),
        (socks_region, False),
        (guard_region, False),
    ]
    options = {option.kind: option.region for option in select_region_options(regions)}
    assert options["bottoms"].candidates == [shorts]
    assert options["accessory-socks"] == RankedRegion(socks_region.box, [socks])
    assert options["accessory-guards"] == RankedRegion(guard_region.box, [guard, new_guard])
    assert "uniforms" not in options


def test_guard_image_does_not_offer_unrelated_categories_from_overlapping_crops():
    guard = {"category_group": "accessories", "name": "Bảo vệ ống đồng đỏ", "similarity": 0.85}
    socks = {"category_group": "accessories", "name": "Tất bóng đá", "similarity": 0.80}
    shorts = {"category_group": "bottoms", "similarity": 0.76}
    guard_scores = {"accessory-guards": 0.15, "accessory-socks": 0.06, "bottoms": 0.05}
    guard_box = (0.22, 0.25, 0.78, 0.78)
    regions = [
        (RankedRegion(guard_box, [guard, socks], category_scores=guard_scores), False),
        (RankedRegion((0.5, 0.14, 0.98, 0.7), [socks], category_scores=guard_scores), False),
        (RankedRegion((0.6, 0.75, 0.94, 0.94), [shorts], category_scores={"bottoms": 0.09, "accessory-guards": 0.06}), False),
    ]
    dominant = dominant_accessory_kind([guard], guard_scores)
    assert dominant == "accessory-guards"
    options = select_region_options(regions, primary_kind="accessory-guards", dominant_kind=dominant)
    assert [(option.kind, option.region.candidates) for option in options] == [("accessory-guards", [guard])]
    ambiguous_scores = {**guard_scores, "bottoms": 0.13}
    assert dominant_accessory_kind([guard], ambiguous_scores) is None
    focused_kind = dominant_accessory_kind([guard], ambiguous_scores, focused=[guard])
    assert focused_kind == "accessory-guards"
    assert [option.kind for option in select_region_options(regions, dominant_kind=focused_kind)] == ["accessory-guards"]


def test_overlapping_conflicting_regions_keep_the_primary_label():
    guard = {"category_group": "accessories", "name": "Bảo vệ ống đồng", "similarity": 0.82}
    socks = {"category_group": "accessories", "name": "Tất bóng đá", "similarity": 0.83}
    regions = [
        (RankedRegion((0.2, 0.2, 0.8, 0.8), [guard], category_scores={"accessory-guards": 0.15}), False),
        (RankedRegion((0.3, 0.3, 0.7, 0.7), [socks], category_scores={"accessory-socks": 0.15}), False),
    ]
    assert [option.kind for option in select_region_options(regions, primary_kind="accessory-guards")] == ["accessory-guards"]


def test_auto_search_filters_other_accessories_only_when_top_match_and_subtype_agree():
    ranked = [
        {"category_group": "accessories", "name": "Ốp bảo vệ ống đồng Red Guard"},
        {"category_group": "accessories", "name": "BẢO VỆ ỐNG-ĐỒNG", "product_id": "new-product"},
        {"category_group": "accessories", "name": "Tất bóng đá"},
        {"category_group": "bottoms", "name": "Quần có bảo vệ ống đồng"},
    ]
    scores = dict.fromkeys(("accessory-bottle", "accessory-guards", "accessory-socks", "accessory-wristband"), 0.04)
    assert narrow_accessory_ranking(ranked, scores) is ranked
    assert narrow_accessory_ranking(ranked, {**scores, "accessory-socks": 0.1}) is ranked
    assert narrow_accessory_ranking(ranked, {**scores, "accessory-guards": 0.1}) == ranked[:2]
