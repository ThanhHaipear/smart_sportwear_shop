import json
from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.graph.nodes.intent_router import intent_router_node
from app.graph.nodes.select_mode import select_mode_node
from app.retrieval.product.parser.query_parser import parse_query
from app.retrieval.product.understanding import search_text


@pytest.fixture(autouse=True)
def guarded(monkeypatch):
    from app.routing import fallback_router
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',True)
    monkeypatch.setattr(settings,'OPENAI_API_KEY','synthetic-key')
    model=AsyncMock(side_effect=AssertionError('clear request must not invoke model'))
    monkeypatch.setattr(fallback_router,'complete',model)
    return model


@pytest.mark.parametrize('message',['Bạn làm được những gì?','Bot có thể làm gì?','Bạn hỗ trợ những gì?'])
async def test_capabilities_have_clear_route(guarded,message):
    result=await intent_router_node({'message':message,'session_id':'s','session_context':{}})
    assert result['intent']=='CAPABILITIES';guarded.assert_not_called()


@pytest.mark.parametrize('message',['Đồng ý','Xác nhận nhé','Ok nha'])
async def test_unbound_confirmation_does_not_escalate_to_agent(guarded,message):
    state={'message':message,'session_id':'s','session_context':{'last_intent':'ADD_TO_CART'}}
    result=await intent_router_node(state)
    assert (await select_mode_node({**state,**result}))['execution_mode']=='clarify'
    guarded.assert_not_called()


def test_topic_switch_strips_request_word_but_preserves_filters():
    p=parse_query('Thôi tìm giày chạy bộ size 42 dưới 2 triệu')
    assert search_text(p)=='giày chạy bộ'
    assert p.size=='42' and p.price_max==2000000 and p.product_type=='FOOTWEAR'
    assert 'Shadow' in search_text(parse_query('Tìm Turf Shadow size 42'))


@pytest.mark.parametrize('message',['Áo này màu gì?','Cái thứ hai có màu nào?'])
def test_color_attribute_is_not_unknown_color_filter(message):
    assert not parse_query(message).unsupported_constraints


def test_unknown_color_filter_still_requires_clarification():
    assert parse_query('Tìm áo màu thiên thanh').unsupported_constraints


@pytest.mark.parametrize('name,pid',[('Áo Aero Navy','a'),('Áo Uni Cloud','b')])
async def test_color_question_uses_selected_product_not_search(guarded,name,pid):
    from app.graph.nodes.tool_selector import _build_tool_args
    s={'message':'Áo này màu gì?','session_id':'s','session_context':{'selected_product_id':pid,'selected_product_name':name,'last_product_ids':[pid],'last_products_summary':[{'id':pid,'name':name}]}}
    route=await intent_router_node(s)
    assert route['intent']=='PRODUCT_DETAIL'
    assert _build_tool_args(route['intent'],s)['product_id']==pid
    guarded.assert_not_called()


@pytest.mark.parametrize('stream',[False,True])
async def test_body_measurement_followup_and_unbound_confirm_via_graph(http_client,monkeypatch,guarded,stream):
    from app.graph.nodes import save_result
    from app.services import llm_client
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    generic=AsyncMock(side_effect=AssertionError('no generic agent'));monkeypatch.setattr(llm_client,'select_tool',generic)
    async def ask(message,sid):
        response=await http_client.post('/chat/stream' if stream else '/chat',json={'sessionId':sid,'message':message})
        assert response.status_code==200
        return response.json() if not stream else next(json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ') and json.loads(line[6:]).get('done'))
    sid='synthetic-body-context-'+str(stream)
    first=await ask('Tôi 65kg mặc size gì?',sid)
    assert first['sessionState']['intent']=='SIZE_ADVISOR' and 'chiều cao' in first['reply']
    assert 'size L' not in first['reply']
    second=await ask('170cm',sid)
    assert second['sessionState']['intent']=='SIZE_ADVISOR' and 'L' in second['reply'] and 'tham khảo' in second['reply']
    confirm=await ask('Đồng ý nha','synthetic-no-pending-'+str(stream))
    assert 'chưa có thao tác nào đang chờ' in confirm['reply']
    generic.assert_not_called();guarded.assert_not_called()
    await save_result.drain_pending_saves()
