from app.tools.registry import ToolDefinition
from app.retrieval.product.parser.query_parser import normalize_text
from app.services.comparison_service import compare, references

DEFINITION=ToolDefinition(name='compare_products',description='So sánh các mẫu được xác định độc lập bằng dữ liệu hiện tại',
                          capability='product_search',input_schema={'message':{'type':'string'}})


async def run(args):
    message = args.get('message') or ''
    context = args.get('context') or {}
    result = await compare(message, context, shortlist_ids=args.get('shortlist_ids'),
                           variant_filters=args.get('variant_filters'), product_references=args.get('product_references'))
    if (not result.get('missingReferences') or result.get('ambiguousReferences')
        or args.get('shortlist_ids') or args.get('product_references') or args.get('understood')):
        return result

    # If one name could not be resolved, it may include the customer's
    # description of how they will use it. Interpret the original utterance
    # once, then resolve the copied references independently against Catalog.
    from app.services.shopping_understanding import understand

    recovered = await understand({'message': message, 'session_context': context},
                                 {'intent': 'PRODUCT_COMPARE', 'intent_confidence': .95},
                                 recover_comparison=True)
    refs = (recovered.get('shopping_understanding') or {}).get('product_references')
    if not refs or list(map(normalize_text, refs)) == list(map(normalize_text, references(message, context))):
        return result
    retried = await compare(message, context, product_references=refs)
    return retried if retried['comparisonStatus'] == 'complete' else result
