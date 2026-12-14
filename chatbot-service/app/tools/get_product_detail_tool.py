from __future__ import annotations

from app.tools.registry import ToolDefinition
from app.services.product_detail_service import get_detail

DEFINITION = ToolDefinition(
    name="get_product_detail",
    description="Lấy chi tiết sản phẩm và thông tin variant (size, màu, tồn kho) từ DB",
    capability="product_search",
    requires_auth=False,
    requires_confirmation=False,
    input_schema={
        "product_id": {"type": "string", "description": "UUID của sản phẩm"},
        "size_hint": {"type": "string", "description": "Size cần kiểm tra (S/M/L/XL/39...)"},
        "color_hint": {"type": "string", "description": "Màu cần kiểm tra (đen, trắng...)"},
        "query": {"type": "string", "description": "Tên sản phẩm cần xác định khi chưa có product_id; không gồm tính năng đang được hỏi"},
    },
)


async def run(args: dict) -> dict:
    product_id=args.get('product_id') or ''
    if not product_id and args.get('query'):
        # Search only the named subject, never impose the questioned feature
        # as a required filter before checking its evidence.
        from app.services.product_search_service import search
        found=await search(args['query'],limit=5)
        if len(found.items)==1:product_id=found.items[0].productId
    result = await get_detail(
        product_id,
        args.get("size_hint"),
        args.get("color_hint"),
    )
    return result.model_dump()
