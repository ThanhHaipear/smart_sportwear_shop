from __future__ import annotations

from typing import Any
from app.tools.registry import ToolDefinition
from app.services import cart_action_service

DEFINITION = ToolDefinition(
    name="add_to_cart",
    description="Thêm sản phẩm vào giỏ hàng. Gọi backend API để thực hiện.",
    capability="cart_action",
    requires_auth=True,
    requires_confirmation=False,
    input_schema={"variant_id": "string", "quantity": "integer"},
)


async def run(args: dict[str, Any]) -> dict[str, Any]:
    variant_id   = args.get("variant_id")
    quantity     = args.get("quantity", 1)
    access_token = args.get("access_token")
    if isinstance(quantity, bool) or not isinstance(quantity, (int, float)) or quantity <= 0 or int(quantity) != quantity or quantity > 100:
        return {"success": False, "error": "Số lượng phải là số nguyên từ 1 đến 100.", "errorCode": "invalid_quantity"}
    quantity = int(quantity)
    if not access_token:
        return (await cart_action_service.add_to_cart(None, quantity, None)).model_dump()
    product_id = args.get("product_id")
    if args.get("sku"):
        from app.services.sku_lookup_service import lookup
        result = await lookup(args["sku"])
        matches = [v for v in result.items if v.sku.casefold() == args["sku"].casefold()]
        if len(matches) != 1:
            return {"success": False, "error": "Hãy cung cấp SKU chính xác của biến thể cần mua.", "errorCode": "variant_required"}
        product_id, variant_id = matches[0].productId, matches[0].variantId
    if product_id:
        from app.services.product_detail_service import get_detail
        from app.services.product_search_service import _color_matches
        from app.retrieval.product.parser.query_parser import normalize_text
        detail = await get_detail(product_id)
        candidates = [v for v in detail.variants if detail.found
                      and (not variant_id or v.variantId == variant_id)
                      and (not args.get("size_hint") or normalize_text(v.size or "") == normalize_text(args["size_hint"]))
                      and (not args.get("color_hint") or _color_matches(v.color or "", args["color_hint"]))]
        # Do not silently substitute another size/color because one variant is sold out.
        if len(candidates) != 1:
            return {"success": False, "error": "Bạn chọn rõ size và màu của sản phẩm trước khi thêm vào giỏ nhé.", "errorCode": "variant_required"}
        if candidates[0].available < quantity:
            return {"success": False, "error": "Biến thể đã chọn không đủ hàng cho số lượng yêu cầu.", "errorCode": "out_of_stock"}
        variant_id = candidates[0].variantId
    result = await cart_action_service.add_to_cart(variant_id, quantity, access_token)
    return result.model_dump()
