from app.routing.model_router import generation_tier, targets
from app.observability.llm_metrics import routes
from app.config.settings import settings
import re
from app.retrieval.product.parser.query_parser import normalize_text


async def model_router_node(state):
    from app.services.product_answers import requested_features, constraint_result
    prepared=None
    confirmation='';unmet=False
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED and not (state.get('execution_blocked') or state.get('errors')):
        prepared,confirmation,unmet=constraint_result(state)
        state={**state,'tool_result':prepared}
    tier='template' if state.get('execution_blocked') or state.get('errors') else generation_tier(state.get('intent') or '',state.get('message') or '')
    if settings.RETRIEVAL_INTELLIGENCE_ENABLED and state.get('intent') in {'PRODUCT_COMPARE','RECOMMEND_PRODUCTS','PRODUCT_SEARCH'}:
        result=state.get('tool_result') or {}
        complete=bool(result.get('items')) and not (result.get('error') or result.get('clarification'))
        if (not settings.LLM_SHOPPING_SYNTHESIS_ENABLED or not complete
            or state.get('execution_blocked') or state.get('errors')):
            tier='template'
        elif tier!='template':
            # Evaluate one configured fast model first. Business facts still
            # come from the existing tools, never from model tool selection.
            tier='fast'
    if state.get('intent')=='UNKNOWN' and state.get('selected_tool')=='none':
        tier='template'
    if state.get('intent') in {'PRODUCT_SEARCH','PRODUCT_DETAIL','RECOMMEND_PRODUCTS','PRODUCT_COMPARE'} and requested_features(state.get('message','')):
        tier='template'
    if state.get('intent')=='PRODUCT_COMPARE' and (state.get('comparison_focus') or not re.search(r'\b(?:nen chon|goi y|tu van|phu hop|uu tien|danh doi|tot hon)\b',normalize_text(state.get('message','')))):
        tier='template'
    if (state.get('shopping_understanding') or {}).get('intent') == 'PRODUCT_SHORTLIST_PICK':
        tier = 'template'
    if (state.get('secondary_results') or {}).get('answer_knowledge'):
        # Keep both verified product data and the approved policy answer in the
        # reply, including when product synthesis is enabled.
        tier = 'template'
    reason='policy_or_error' if state.get('execution_blocked') or state.get('errors') else 'intent_rule'
    if tier=='advanced' and not (settings.LLM_ADVANCED_PROVIDER and settings.LLM_ADVANCED_MODEL):
        tier,reason='fast','advanced_unconfigured'
    if tier!='template' and not targets(settings,tier):
        tier,reason='template','provider_unavailable'
    routes[(tier,reason)]+=1
    output={'model_tier':tier,'model_route_reason':reason}
    if prepared is not None:
        output.update(tool_result=prepared,constraint_confirmation=confirmation,constraints_unmet=unmet)
    return output


def route_model(state):
    return 'template' if state.get('model_tier')=='template' else 'llm'
