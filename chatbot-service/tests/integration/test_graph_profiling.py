import uuid
from unittest.mock import AsyncMock
import pytest
from app.services import llm_client
from app.clients import search_api_client
from app.graph.chat_graph import run_chat_graph
from app.observability.graph_metrics import snapshot


@pytest.mark.parametrize('message',['Xin chào','Phí ship bao nhiêu?','Tìm áo Nike size M','Đơn hàng ORD-12AB34CD đâu rồi?'])
async def test_simple_graph_routes_do_not_call_llm_even_when_available(monkeypatch,null_db,message):
    monkeypatch.setattr(llm_client,'is_available',lambda:True)
    # Empty search results would trigger the OpenAI keyword fallback; that path has its own tests.
    from app.services import product_search_service
    monkeypatch.setattr(product_search_service.settings,'LLM_EXTERNAL_ENABLED',False)
    complete=AsyncMock();select=AsyncMock()
    monkeypatch.setattr(llm_client,'chat_complete',complete)
    monkeypatch.setattr(llm_client,'select_tool',select)
    monkeypatch.setattr(search_api_client,'search_products',AsyncMock(return_value={'items':[],'total':0}))
    state=await run_chat_graph(uuid.uuid4().hex,None,'web',message,is_new_session=True)
    assert state['model_tier']=='template'
    assert state['llm_attempts']==0
    assert all(row['latency_ms']>=0 for row in state['node_timings'])
    names=[row['node'] for row in state['node_timings']]
    assert 'model_router' in names and 'generate_template' in names
    if state['execution_blocked']:assert 'tool_executor' not in names
    complete.assert_not_awaited();select.assert_not_awaited()


async def test_diagnostics_requires_admin_and_omits_customer_content(http_client):
    response=await http_client.get('/admin/performance')
    assert response.status_code==401
    data=snapshot()
    assert 'nodes' in data and 'recent_runs' in data
    for run in data['recent_runs']:
        assert not {'message','user_id','access_token','session_id'} & run.keys()


async def test_partial_model_text_is_replaced_by_safe_final_reply(monkeypatch):
    from app.graph.nodes.response_generator import response_generator_node
    from app.graph.stream_context import stream_sink
    import asyncio
    async def failed(*args,**kwargs):
        yield 'unverified partial sentence'
        raise ConnectionError('private provider error')
    monkeypatch.setattr(llm_client,'stream_once',failed)
    token=stream_sink.set(asyncio.Queue())
    try:
        result=await response_generator_node({'session_id':'test','message':'gợi ý áo','intent':'RECOMMEND_PRODUCTS','model_tier':'fast',
            'execution_blocked':False,'selected_tool':'recommend_products','tool_result':{'items':[{'name':'Áo thật','priceMin':100000}]}})
    finally:stream_sink.reset(token)
    assert 'Áo thật' in result['reply'] and 'unverified' not in result['reply']
