import json
from dataclasses import asdict
from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.graph.nodes.intent_router import detect_intent
from app.memory.shopping_request import merged_query,refinement
from app.retrieval.product.parser.query_parser import parse_query
from app.services.comparison_service import references,compare

@pytest.mark.parametrize('message,intent',[
 ('Bạn giúp được những gì?','CAPABILITIES'),
 ('Vậy hiện tại shop có thể hỗ trợ mình việc gì?','CAPABILITIES'),
 ('Bạn là ai?','CAPABILITIES'),
 ('Mình cao 1m70, nặng 65kg, mặc size M có vừa không?','SIZE_ADVISOR'),
 ('Em cao 170cm, nặng 65kg','SIZE_ADVISOR'),
 ('Mặc size L có rộng không?','SIZE_ADVISOR'),
 ('Nếu mặc không vừa thì mình có được đổi size không?','KNOWLEDGE_QA'),
 ('Chính sách đổi size được không?','KNOWLEDGE_QA'),
 ('Kiểm tra trạng thái đơn hàng TEST-0001 giúp tôi','ORDER_STATUS'),
 ('Tra cứu SKU TEST-0001','SKU_LOOKUP'),
 ('Không hủy đơn TEST-0001','REJECT_ACTION'),
 ('Hủy đơn TEST-0001','CANCEL_ORDER'),
])
def test_customer_paraphrases(message,intent):assert detect_intent(message)[0]==intent

def draft():
 return {'shopping_request':{'parsed':asdict(parse_query('Tìm áo chạy bộ nam dưới 600 nghìn')),'unavailable':True}}

def test_refinement_preserves_draft_budget_category_and_replaces_size_color():
 ctx=draft();p=merged_query('Ưu tiên màu đen, size M nhé.',ctx)
 assert p.product_type=='APPAREL' and p.gender=='MEN' and p.price_max==600000
 assert p.color_family=='BLACK' and p.size=='M'
 ctx['shopping_request']['parsed']=asdict(p)
 p=merged_query('Đổi sang size L',ctx)
 assert p.size=='L' and p.color_family=='BLACK' and p.price_max==600000

@pytest.mark.parametrize('message',[
 'Tìm giày nữ size 38','Hủy đơn TEST-0001','Mẫu đầu tiên size M còn hàng không?',
 'Nếu không vừa thì có đổi size không?','Mình cao 170cm, mặc size M vừa không?'])
def test_unrelated_actions_references_and_new_search_do_not_inherit_draft(message):
 assert not refinement(message,draft())

@pytest.mark.parametrize('question',[
 'So sánh Aero Navy với Uni Cloud, mình nên chọn mẫu nào để chạy bộ?',
 'So sánh Aero Navy và Uni Cloud: công dụng, tay áo và giá.',
 'So sánh Aero Navy với Uni Cloud nên chọn cái nào?',
 'So sánh Aero Navy với Uni Cloud. Nếu đi xem bóng đá thì nên chọn mẫu nào?',
 'so sanh Aero Navy vs. Uni Cloud. Neu mua tang thi lay cai nao?',
])
def test_comparison_excludes_advisory_clauses(question):
 assert references(question)==['Aero Navy','Uni Cloud']

async def test_comparison_outage_is_not_missing_product(monkeypatch):
 from app.services import comparison_service
 monkeypatch.setattr(comparison_service,'intelligent_candidates',AsyncMock(side_effect=RuntimeError('synthetic outage')))
 catalog=AsyncMock(side_effect=AssertionError('No hydration when retrieval failed'))
 monkeypatch.setattr(comparison_service.catalog_api_client,'get_index_documents',catalog)
 result=await compare('So sánh Aero Navy và Uni Cloud')
 assert result['comparisonStatus']=='unavailable' and result['error']=='dependency_unavailable'
 assert not result['items'];catalog.assert_not_called()

@pytest.mark.parametrize('stream',[False,True])
async def test_same_session_refinement_after_outage_and_fresh_search(http_client,monkeypatch,stream):
 from app.tools.registry import registry
 from app.graph.nodes import save_result
 monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)
 monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',False)
 monkeypatch.setattr(save_result,'_db_save',AsyncMock())
 captured=[]
 async def fail(args):
  captured.append(args);raise RuntimeError('synthetic unavailable')
 for name in ('search_products','recommend_products'):
  definition,_=registry.get(name);monkeypatch.setitem(registry._tools,name,(definition,fail))
 async def ask(message,first=False):
  r=await http_client.post('/chat/stream' if stream else '/chat',json=dict(sessionId='refine-'+str(stream),message=message,isNewSession=first))
  assert r.status_code==200
  if not stream:return r.json()
  return next(json.loads(line[6:]) for line in r.text.splitlines() if line.startswith('data: ') and json.loads(line[6:]).get('done'))
 await ask('Mình là nam, cần áo chạy bộ dưới 600 nghìn, shop gợi ý giúp nhé.',True)
 result=await ask('Ưu tiên màu đen, size M nhé.')
 assert result['sessionState']['intent']=='PRODUCT_SEARCH'
 p=captured[-1]['parsed_query']
 assert p['gender']=='MEN' and p['product_type']=='APPAREL' and p['price_max']==600000
 assert p['color_family']=='BLACK' and p['size']=='M'
 assert 'ghi nhận' in result['reply']
 result=await ask('Mẫu đầu tiên giá bao nhiêu?')
 assert 'chưa lấy được danh sách' in result['reply']
 await ask('Tìm giày nữ size 38')
 p=captured[-1]['parsed_query']
 assert p['product_type']=='FOOTWEAR' and p['gender']=='WOMEN' and p['size']=='38'
 assert p['price_max'] is None and p['color_family'] is None
 await save_result.drain_pending_saves()

async def test_capabilities_match_allowed_tools_and_make_no_business_call(http_client,monkeypatch):
 from app.tools.registry import registry
 monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',False)
 allowed={k:v for k,v in registry._tools.items() if k in {'search_products','compare_products','size_advisor'}}
 monkeypatch.setattr(registry,'_tools',allowed)
 r=await http_client.post('/chat',json=dict(sessionId='capability-fix',message='Bạn giúp được những gì?',isNewSession=True))
 body=r.json();assert body['sessionState']['intent']=='CAPABILITIES'
 assert 'tìm và lọc' in body['reply'] and 'size' in body['reply']
 assert 'đơn hàng' not in body['reply'] and 'chính sách' not in body['reply']
 assert body['toolCalls']==[]
