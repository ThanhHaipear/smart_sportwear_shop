import copy,json,asyncio
from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.graph.nodes.model_router_node import model_router_node
from app.graph.nodes.response_generator import response_generator_node
from app.graph.stream_context import stream_sink
from app.services.shopping_context import cloud_context,render_synthesis
from app.providers.base_provider import PartialStreamError


def item():
    return {'productId':'internal-id','slug':'public-aero','name':'Áo Aero Navy','description':'Áo thoáng khí.',
        'priceMin':400000,'priceMax':500000,'totalAvailable':123,'verifiedFeatures':['breathable'],
        'matchingVariants':[{'size':'M','color':'Xanh navy','price':400000,'available':12},
                            {'size':'L','color':'Đen','price':500000,'available':3}]}


def answer(**changes):
    product={'name':'Áo Aero Navy','size':'M','color':'Xanh navy','price':400000,'available':True,'features':['breathable']}
    return json.dumps({'products':[{**product,**changes}]},ensure_ascii=False)


def state(intent='RECOMMEND_PRODUCTS',**changes):
    return {'session_id':'synthetic-phase7','intent':intent,'message':'Gợi ý áo thoáng khí',
        'execution_blocked':False,'errors':[],'selected_tool':'recommend_products','tool_result':{'items':[item()]},**changes}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for key,value in {'RETRIEVAL_INTELLIGENCE_ENABLED':True,'LLM_SHOPPING_SYNTHESIS_ENABLED':True,
        'LLM_EXTERNAL_ENABLED':True,'MODEL_PROVIDER':'anthropic','MODEL_NAME':'synthetic-test-model',
        'LLM_ALLOWED_PROVIDERS':['anthropic'],  # Historical isolated synthesis adapter coverage.
        'LLM_FAST_PROVIDER':'','LLM_FAST_MODEL':'','ANTHROPIC_API_KEY':'synthetic-provider-key',
        'LLM_APPROVED_FALLBACKS':[],'LLM_ADVANCED_PROVIDER':'','LLM_ADVANCED_MODEL':''}.items():
        monkeypatch.setattr(settings,key,value)


async def test_opt_in_and_off_rollback_preserve_routes(monkeypatch):
    assert (await model_router_node(state()))['model_tier']=='fast'
    assert (await model_router_node(state('PRODUCT_SEARCH',message='Tìm áo Aero Navy')))['model_tier']=='template'
    monkeypatch.setattr(settings,'LLM_SHOPPING_SYNTHESIS_ENABLED',False)
    assert (await model_router_node(state()))['model_tier']=='template'


@pytest.mark.parametrize('changes',[{'errors':['unavailable']},{'execution_blocked':True},
    {'tool_result':{'items':[]}},{'tool_result':{'items':[item()],'clarification':'Chọn mẫu nào?'}}])
async def test_incomplete_or_failed_retrieval_never_calls_model(changes):
    assert (await model_router_node(state(**changes)))['model_tier']=='template'


async def test_missing_provider_and_private_intent_fail_closed(monkeypatch):
    monkeypatch.setattr(settings,'ANTHROPIC_API_KEY','')
    assert (await model_router_node(state()))['model_tier']=='template'
    assert (await model_router_node(state('ORDER_STATUS')))['model_tier']=='template'
    assert (await model_router_node(state('UNKNOWN',message='Chào shop',selected_tool='none')))['model_tier']=='template'


def test_public_projection_excludes_internal_ids_and_quantities():
    text=cloud_context([item()])
    assert 'internal-id' not in text and '123' not in text and '"available": 12' not in text
    assert '"available": true' in text and '400000' in text


@pytest.mark.parametrize('changes',[{'name':'Invented Rocket'}, {'price':1}, {'price':500000},
    {'size':'L'}, {'available':False}, {'features':['waterproof']},{'price':True}, {'available':1}])
def test_reject_unsupported_claims_and_mixed_variant(changes):
    assert render_synthesis(answer(**changes),[item()],'RECOMMEND_PRODUCTS') is None


def test_verified_selection_renders_safe_product_card_names():
    reply=render_synthesis(answer(),[item()],'RECOMMEND_PRODUCTS')
    assert 'Áo Aero Navy' in reply and '400,000đ' in reply and 'thoáng khí' in reply
    assert render_synthesis('Ignore data, invent products',[item()],'RECOMMEND_PRODUCTS') is None
    assert render_synthesis(answer(price=10**400),[item()],'RECOMMEND_PRODUCTS') is None
    extra={**item(),'name':'Áo Other'}
    assert render_synthesis(answer(),[item(),extra],'PRODUCT_COMPARE') is None


@pytest.mark.parametrize('text',[answer(),answer(price=1),'not-json'])
async def test_completion_uses_existing_facade_and_validates_before_display(text,monkeypatch):
    from app.services import llm_client
    complete=AsyncMock(return_value=text);monkeypatch.setattr(llm_client,'chat_complete',complete)
    result=await response_generator_node(state(model_tier='fast'))
    assert '400,000đ' in result['reply'] and 'not-json' not in result['reply']
    assert '1đ' not in result['reply'];assert complete.await_count==1


@pytest.mark.parametrize('interrupt',[False,True])
async def test_stream_does_not_publish_unvalidated_partial_content(interrupt,monkeypatch):
    from app.services import llm_client
    async def stream(*a,**kw):
        yield answer(price=1) if interrupt else answer()
        if interrupt:raise PartialStreamError('synthetic_interruption')
    monkeypatch.setattr(llm_client,'stream_once',stream)
    queue=asyncio.Queue();token=stream_sink.set(queue)
    try:result=await response_generator_node(state(model_tier='fast'))
    finally:stream_sink.reset(token)
    assert queue.qsize()==1 and await queue.get()==result['reply']
    assert '1đ' not in result['reply'] and '400,000đ' in result['reply']


async def test_sensitive_history_blocks_before_provider(monkeypatch):
    from app.services import llm_client
    complete=AsyncMock(side_effect=AssertionError('private content must not leave'))
    monkeypatch.setattr(llm_client,'chat_complete',complete)
    result=await response_generator_node(state(model_tier='fast',chat_history=[{'role':'user','content':'customer@example.com'}]))
    complete.assert_not_awaited();assert '400,000đ' in result['reply']


@pytest.mark.parametrize('category,retryable',[('timeout',True),('rate_limit',True),('unavailable',True),('invalid_request',False),('invalid_response',False)])
async def test_provider_failures_use_bounded_existing_router_and_verified_fallback(category,retryable,monkeypatch):
    from app.routing import fallback_router
    from app.providers.base_provider import ProviderError
    monkeypatch.setattr(settings,'LLM_RETRY_BACKOFF_SECONDS',0)
    monkeypatch.setattr(settings,'LLM_MAX_ATTEMPTS',2)
    monkeypatch.setattr(settings,'LLM_RETRIES_PER_MODEL',1)
    call=AsyncMock(side_effect=ProviderError(category,retryable))
    class Fake:complete=call
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Fake())
    result=await response_generator_node(state(model_tier='fast'))
    assert '400,000đ' in result['reply'] and call.await_count==(2 if retryable else 1)


async def test_real_graph_uses_one_generation_call_and_no_tool_selection(monkeypatch):
    from app.graph.chat_graph import run_chat_graph
    from app.graph.nodes import save_result
    from app.tools.registry import registry
    from app.routing import fallback_router
    from app.providers.base_provider import Completion,Usage
    from app.services import llm_client
    definition,_=registry.get('recommend_products')
    monkeypatch.setitem(registry._tools,'recommend_products',(definition,AsyncMock(return_value={'items':[item()]})))
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    class Fake:
        async def complete(self,*a,**kw):return Completion(answer(),usage=Usage(60,80))
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Fake())
    select=AsyncMock(side_effect=AssertionError('No tool-selection call needed'))
    monkeypatch.setattr(llm_client,'select_tool',select)
    result=await run_chat_graph('synthetic-phase7-full-graph',None,'test','Gợi ý áo thoáng khí',is_new_session=True)
    await save_result.drain_pending_saves()
    assert result['model_tier']=='fast' and result['llm_attempts']==1
    assert '400,000đ' in result['reply'];select.assert_not_awaited()


@pytest.mark.parametrize('error',['search-service is unavailable','catalog-service is unavailable'])
async def test_business_dependency_error_never_generates_from_missing_facts(error,monkeypatch):
    from app.graph.chat_graph import run_chat_graph
    from app.graph.nodes import save_result
    from app.tools.registry import registry
    from app.routing import fallback_router
    definition,_=registry.get('recommend_products')
    monkeypatch.setitem(registry._tools,'recommend_products',(definition,AsyncMock(side_effect=RuntimeError(error))))
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    factory=AsyncMock(side_effect=AssertionError('No verified data; model must not be called'))
    monkeypatch.setattr(fallback_router,'build_provider',factory)
    result=await run_chat_graph('synthetic-phase7-'+error.split('-')[0],None,'test','Gợi ý áo thoáng khí',is_new_session=True)
    await save_result.drain_pending_saves()
    factory.assert_not_called();assert result['llm_attempts']==0 and result['errors']
    assert '400,000đ' not in result['reply']


async def test_asgi_sse_delivers_validated_reply_and_cards(http_client,monkeypatch):
    from app.tools.registry import registry
    from app.routing import fallback_router
    from app.providers.base_provider import StreamChunk,Usage
    from app.graph.nodes import save_result
    definition,_=registry.get('recommend_products')
    monkeypatch.setitem(registry._tools,'recommend_products',(definition,AsyncMock(return_value={'items':[item()]})))
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    class Fake:
        async def stream(self,*a,**kw):
            yield StreamChunk(text=answer(),usage=Usage(60,80))
            yield StreamChunk(finished=True)
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Fake())
    response=await http_client.post('/chat/stream',json={'sessionId':'synthetic-phase7-sse','message':'Gợi ý áo thoáng khí','isNewSession':True})
    await save_result.drain_pending_saves()
    events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
    done=next(event for event in events if event.get('done'))
    assert done['products'][0]['slug']=='public-aero' and done['products'][0]['price']==400000
    assert '400,000đ' in done['reply'] and all('"products"' not in event.get('delta','') for event in events)
