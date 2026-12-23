from app.tools.registry import ToolDefinition
from app.services.comparison_service import compare

DEFINITION=ToolDefinition(name='compare_products',description='So sánh các mẫu được xác định độc lập bằng dữ liệu hiện tại',
                          capability='product_search',input_schema={'message':{'type':'string'}})


async def run(args):
    return await compare(args.get('message') or '',args.get('context') or {},
                         shortlist_ids=args.get('shortlist_ids'), variant_filters=args.get('variant_filters'))
