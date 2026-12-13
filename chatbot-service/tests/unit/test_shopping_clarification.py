import copy,json
from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.services import shopping_clarification as service
from app.providers.base_provider import Completion
from app.graph.nodes.intent_router import intent_router_node


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',False)


@pytest.mark.parametrize('message',['Mình muốn mua đồ tập dưới 500k','Tư vấn giúp mình với','Mình chưa biết chọn gì'])
async def test_vague_shopping_asks_instead_of_searching_prematurely(message):
    result=await intent_router_node(dict(message=message,session_id='synthetic-clarify',session_context={}))
    assert result['intent']==service.INTENT


@pytest.mark.parametrize('message,expected',[
 ('Hủy đơn TEST-0001 giúp mình','CANCEL_ORDER'),
 ('Tư vấn giúp mình thêm áo vào giỏ','ADD_TO_CART'),
 ('Mình cao 170cm nặng 65kg','SIZE_ADVISOR'),
 ('Tìm áo chạy bộ nam dưới 600k','PRODUCT_SEARCH')])
async def test_clear_shopping_and_private_actions_keep_existing_routes(message,expected):
    assert (await intent_router_node(dict(message=message,session_id='s',session_context={})))['intent']==expected


async def test_unavailable_api_has_specific_single_question(monkeypatch):
    from app.routing import fallback_router
    model=AsyncMock();monkeypatch.setattr(fallback_router,'complete',model)
    answer=await service.reply(dict(message='Tư vấn giúp mình với',session_context={}))
    assert answer.count('?')==1 and 'áo, quần hay giày' in answer
    model.assert_not_called()


async def test_model_clarification_is_one_call_with_only_public_options(monkeypatch):
    from app.routing import fallback_router
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',True)
    monkeypatch.setattr(settings,'OPENAI_API_KEY','synthetic-model-key')
    model=AsyncMock(return_value=Completion(text=json.dumps({'question_index':1})))
    monkeypatch.setattr(fallback_router,'complete',model)
    original_schema=copy.deepcopy(settings.OPENAI_RESPONSE_SCHEMA)
    ctx={'last_products_summary':[{'id':'internal-id-do-not-send','name':'Áo Aero Navy'},{'name':'Áo Uni Cloud'}],
         'chat_history':[{'role':'assistant','content':'real order information must not leave'}],
         'selected_variant_hints':{'available':999}}
    answer=await service.reply(dict(message='Mình chưa biết chọn gì',session_context=ctx))
    assert 'xem kỹ mẫu nào' in answer and 'Áo Aero Navy' in answer
    model.assert_awaited_once()
    config,messages=model.await_args.args
    outgoing=json.dumps(messages,ensure_ascii=False)
    assert 'internal-id' not in outgoing and 'real order' not in outgoing and '999' not in outgoing
    assert model.await_args.kwargs['operation']=='shopping_clarification'
    assert model.await_args.kwargs.get('tools') is None
    assert config is not settings and config.OPENAI_RESPONSE_SCHEMA['properties']['question_index']['enum']==[0,1]
    assert settings.OPENAI_RESPONSE_SCHEMA==original_schema


async def test_sensitive_question_never_reaches_the_model(monkeypatch):
    from app.routing import fallback_router
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',True)
    monkeypatch.setattr(settings,'OPENAI_API_KEY','synthetic-key')
    model=AsyncMock();monkeypatch.setattr(fallback_router,'complete',model)
    answer=await service.reply(dict(message='Tư vấn giúp, api_key=sk-synthetic-prohibited-payload',session_context={'last_products_summary':[{'name':'Áo Aero Navy'},{'name':'Áo Uni Cloud'}]}))
    assert 'bạn ưu tiên' in answer and 'áo, quần hay giày' not in answer
    model.assert_not_called()


async def test_obvious_missing_category_does_not_wait_for_a_redundant_model_call(monkeypatch):
    from app.routing import fallback_router
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',True)
    monkeypatch.setattr(settings,'OPENAI_API_KEY','synthetic-key')
    model=AsyncMock();monkeypatch.setattr(fallback_router,'complete',model)
    assert 'áo, quần hay giày' in await service.reply(dict(message='Mình muốn mua đồ tập',session_context={}))
    model.assert_not_called()


@pytest.mark.parametrize('raw',['{"question_index":true}','{"question_index":99}','{"question":"Buy Phantom Rocket for1 VND"}','not json'])
async def test_malformed_model_cannot_publish_unapproved_text(monkeypatch,raw):
    from app.routing import fallback_router
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',True);monkeypatch.setattr(settings,'OPENAI_API_KEY','synthetic-key')
    model=AsyncMock(return_value=Completion(text=raw));monkeypatch.setattr(fallback_router,'complete',model)
    answer=await service.reply(dict(message='Tư vấn giúp mình với',session_context={'last_products_summary':[{'name':'Áo Aero Navy'},{'name':'Áo Uni Cloud'}]}))
    assert 'bạn ưu tiên' in answer and 'áo, quần hay giày' not in answer
    model.assert_awaited_once()


@pytest.mark.parametrize('index',[0,1,None])
async def test_comparison_followup_keeps_shortlist_for_every_model_choice(monkeypatch,index):
    from app.routing import fallback_router
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',True)
    monkeypatch.setattr(settings,'OPENAI_API_KEY','synthetic-key')
    model=AsyncMock(return_value=None if index is None else Completion(text=json.dumps({'question_index':index})))
    monkeypatch.setattr(fallback_router,'complete',model)
    state=dict(message='Mình chưa biết chọn gì',session_id='s',session_context={
        'last_intent':'PRODUCT_COMPARE','last_products_summary':[{'name':'Áo Aero Navy'},{'name':'Áo Uni Cloud'}]})
    assert (await intent_router_node(state))['intent']==service.INTENT
    answer=await service.reply(state)
    assert 'Áo Aero Navy' in answer and 'Áo Uni Cloud' in answer
    assert 'áo, quần hay giày' not in answer and answer.count('?')==1
    model.assert_awaited_once()


async def test_single_product_context_does_not_ask_category_or_call_model(monkeypatch):
    from app.routing import fallback_router
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',True)
    monkeypatch.setattr(settings,'OPENAI_API_KEY','synthetic-key')
    model=AsyncMock();monkeypatch.setattr(fallback_router,'complete',model)
    answer=await service.reply(dict(message='Mình chưa biết chọn gì',session_context={'last_products_summary':[{'name':'Áo Aero Navy'}]}))
    assert 'xem kỹ mẫu nào' in answer and 'Áo Aero Navy' in answer
    assert 'áo, quần hay giày' not in answer
    model.assert_not_called()


@pytest.mark.parametrize('stream',[False,True])
async def test_clarification_followed_by_category_keeps_budget(http_client,monkeypatch,stream):
    from app.tools.registry import registry
    from app.graph.nodes import save_result
    from app.routing import fallback_router
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    external=AsyncMock();monkeypatch.setattr(fallback_router,'complete',external)
    calls=[]
    async def search(args):
        calls.append(args)
        return {'items':[],'total':0}
    definition,_=registry.get('search_products');monkeypatch.setitem(registry._tools,'search_products',(definition,search))
    async def ask(message,fresh=False):
        r=await http_client.post('/chat/stream' if stream else '/chat',json={'sessionId':'synthetic-clarification-'+str(stream),'message':message,'isNewSession':fresh})
        assert r.status_code==200
        if not stream:return r.json()
        return next(json.loads(line[6:]) for line in r.text.splitlines() if line.startswith('data: ') and json.loads(line[6:]).get('done'))
    first=await ask('Mình muốn mua đồ tập dưới 500k',True)
    assert first['sessionState']['intent']==service.INTENT and first['reply'].count('?')==1
    assert not calls
    await ask('Áo')
    assert calls[-1]['parsed_query']['price_max']==500000
    assert calls[-1]['parsed_query']['product_type']=='APPAREL'
    external.assert_not_called()
    await save_result.drain_pending_saves()
