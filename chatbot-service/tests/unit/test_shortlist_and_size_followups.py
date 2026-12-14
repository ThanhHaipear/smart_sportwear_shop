from dataclasses import asdict
import json
from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.graph.nodes.intent_router import intent_router_node
from app.memory.shopping_request import merged_query
from app.retrieval.product.parser.query_parser import parse_query
from app.services.comparison_service import references
from app.services.product_answers import comparison_conclusion
from app.services.shopping_clarification import shortlist_preference


def context():
    return {'last_intent':'SHOPPING_CLARIFY','last_product_ids':['a','b'],
            'last_products_summary':[{'id':'a','name':'Áo Aero Navy'},{'id':'b','name':'Áo Uni Cloud'}]}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',False)


@pytest.mark.parametrize('message',['Ưu tiên thoáng mát','Mình thích thoáng khí','Ưu tiên dài tay'])
async def test_preference_resolves_same_shortlist_without_generic_agent(message):
    ctx=context()
    route=await intent_router_node(dict(message=message,session_id='s',session_context=ctx))
    assert route['intent']=='PRODUCT_COMPARE'
    assert references(message,ctx)==['Áo Aero Navy','Áo Uni Cloud']


@pytest.mark.parametrize('message',['Ưu tiên áo khác','Ưu tiên tìm giày','Không ưu tiên thoáng khí','Ưu tiên thoáng mát nhưng không mua','Hủy đơn TEST-0001','Ưu tiên mức giá'])
def test_other_requests_are_not_reinterpreted_as_positive_feature(message):
    assert not shortlist_preference(message,context())


def test_no_shortlist_does_not_resolve_a_preference():
    assert not shortlist_preference('Ưu tiên thoáng mát',{})


@pytest.mark.parametrize('message,size',[('Đổi sang L màu trắng','L'),('Chuyển sang XL màu đen','XL'),('Đổi sang size S','S')])
def test_size_change_replaces_old_size_and_color_together(message,size):
    ctx={'last_intent':'RECOMMEND_PRODUCTS','selected_product_id':'a',
         'shopping_request':{'parsed':asdict(parse_query('Áo chạy bộ nam size M màu navy dưới 600k'))}}
    result=merged_query(message,ctx)
    assert result.size==size and result.price_max==600000 and result.gender=='MEN'
    if 'trắng' in message:assert result.color_family=='WHITE'


@pytest.mark.parametrize('message',['Đổi sang màu trắng','Áo L Arsenal','L là ký hiệu gì?'])
def test_unrelated_letter_is_not_a_size(message):
    assert parse_query(message).size is None


def test_breathability_recommendation_requires_verified_description():
    items=[{'name':'Áo Aero Navy','description':'Thoáng khí, thấm hút mồ hôi.','verifiedFeatures':['breathable','wicking']},
           {'name':'Áo Uni Cloud','description':'Áo dài tay.','verifiedFeatures':['long_sleeve']}]
    assert 'nghiêng về Áo Aero Navy' in comparison_conclusion(items,'Ưu tiên thoáng mát')
    items[0]['description']='Chưa xác nhận thoáng khí.'
    assert 'nghiêng về' not in comparison_conclusion(items,'Ưu tiên thoáng mát')


@pytest.mark.parametrize('stream',[False,True])
async def test_preference_through_actual_graph_and_http(http_client,monkeypatch,stream):
    from app.memory import session_store
    from app.tools.registry import registry
    from app.graph.nodes import save_result
    from app.services import llm_client
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    generic=AsyncMock(side_effect=AssertionError('generic agent must not run'))
    monkeypatch.setattr(llm_client,'select_tool',generic)
    calls=[]
    async def compare(args):
        calls.append(args)
        return {'comparisonStatus':'complete','items':[
          {'productId':'a','slug':'a','name':'Áo Aero Navy','priceMin':429000,'priceMax':429000,'totalAvailable':1,'description':'Thoáng khí.','verifiedFeatures':['breathable'],'matchingVariants':[{'size':'L','color':'Xanh navy','price':429000,'available':1}]},
          {'productId':'b','slug':'b','name':'Áo Uni Cloud','priceMin':499000,'priceMax':499000,'totalAvailable':1,'description':'Dài tay.','verifiedFeatures':['long_sleeve'],'matchingVariants':[{'size':'L','color':'Trắng','price':499000,'available':1}]}]}
    definition,_=registry.get('compare_products');monkeypatch.setitem(registry._tools,'compare_products',(definition,compare))
    sid='synthetic-shortlist-'+str(stream)
    await session_store.save_context('guest:'+sid,context())
    response=await http_client.post('/chat/stream' if stream else '/chat',json={'sessionId':sid,'message':'Ưu tiên thoáng mát','isNewSession':False})
    assert response.status_code==200
    result=response.json() if not stream else next(json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ') and json.loads(line[6:]).get('done'))
    assert 'nghiêng về Áo Aero Navy' in result['reply']
    assert result['sessionState']['intent']=='PRODUCT_COMPARE'
    assert references(calls[0]['message'],calls[0]['context'])==['Áo Aero Navy','Áo Uni Cloud']
    generic.assert_not_called()
    await save_result.drain_pending_saves()
