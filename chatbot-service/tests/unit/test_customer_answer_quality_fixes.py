import copy,json
from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.retrieval.product.parser.query_parser import parse_query
from app.retrieval.product.understanding import search_text
from app.memory.context_resolver import resolve_product_reference
from app.graph.nodes.intent_router import intent_router_node
from app.services.product_answers import feature_answer,comparison_conclusion
from app.services.shopping_context import render_synthesis
from app.schemas.product import ProductDetailResult,VariantAvailabilityItem

@pytest.fixture(autouse=True)
def retrieval(monkeypatch):monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)

def context():
    return {'last_intent':'PRODUCT_COMPARE','last_product_ids':['a','b'],
        'selected_product_id':'a','last_products_summary':[
            {'id':'a','name':'Áo chạy bộ nam Aero Navy','slug':'a'},
            {'id':'b','name':'Áo chạy bộ dài tay Uni Cloud','slug':'b'}]}

def items():
    return [dict(productId='a',name='Áo chạy bộ nam Aero Navy',description='Áo thoáng khí và thấm hút mồ hôi.',verifiedFeatures=['breathable','wicking'],matchingVariants=[dict(size='M',color='Xanh navy',price=429000,available=16)]),
            dict(productId='b',name='Áo chạy bộ dài tay Uni Cloud',description='Áo dài tay.',verifiedFeatures=['long_sleeve'],matchingVariants=[dict(size='M',color='Trắng',price=499000,available=14)])]

def state(message,ctx=None):return dict(message=message,session_id='synthetic-quality-fix',session_context=ctx or {},intent='UNKNOWN')

def test_model_word_is_not_an_unknown_color():
    assert not parse_query('Mẫu nào nhẹ hơn?').unsupported_constraints
    assert parse_query('màu thiên thanh').unsupported_constraints
    assert parse_query('Mẫu nào màu trắng?').color_family=='WHITE'
    assert parse_query('mau den').color_family=='BLACK'

def test_unaccented_natural_query_keeps_the_same_constraints():
    p=parse_query('minh can ao chay bo nam duoi 600k')
    assert search_text(p)=='áo chạy bộ' and p.gender=='MEN' and p.price_max==600000


@pytest.mark.parametrize('query', ['Mình muốn mua áo chạy bộ nam dưới 500 nghìn',
                                   'Tôi muốn mua áo chạy bộ nam dưới 500k',
                                   'mua ao chay bo nam duoi 500k'])
def test_purchase_request_words_do_not_reject_verified_products(query):
    from app.retrieval.product.facts import matches
    parsed = parse_query(query)
    document = dict(status='ACTIVE', name='Áo chạy bộ nam Aero Navy',
                    description='Áo chạy bộ nam màu navy, thoáng khí.', gender='MEN', sportCodes=['RUNNING'])
    assert search_text(parsed) == 'áo chạy bộ'
    assert parsed.price_max == 500000 and parsed.gender == 'MEN'
    assert matches(document, parsed)

@pytest.mark.parametrize('message,expected',[
    ('Mẫu nào nhẹ hơn?','PRODUCT_COMPARE'),
    ('Áo Aero Navy có chống nước tuyệt đối không?','PRODUCT_DETAIL'),
    ('Áo này có chữa đau lưng không?','PRODUCT_DETAIL'),
    ('Bạn chắc chắn size đó vừa 100% chứ?','SIZE_ADVISOR'),
    ('Không hủy đơn TEST-0001 nhé.','REJECT_ACTION'),
    ('Tìm giày size 99 dưới 100 nghìn.','PRODUCT_SEARCH'),
])
async def test_followup_routing_respects_business_and_product_context(message,expected):
    assert (await intent_router_node(state(message,context())))['intent']==expected

def test_named_model_wins_over_selected_first_product():
    assert resolve_product_reference('Áo Uni Cloud có chống nước không?',context())=='b'
    assert resolve_product_reference('Áo này có chữa đau lưng không?',context())=='a'
    assert resolve_product_reference('So sánh Aero Navy và Uni Cloud',context()) is None


def test_new_named_subject_cannot_reuse_a_different_selected_product():
    from app.graph.nodes.tool_selector import _build_tool_args
    ctx={'selected_product_id':'a','selected_product_name':'Áo chạy bộ nam Aero Navy'}
    same=_build_tool_args('PRODUCT_DETAIL',state('Áo Aero Navy có chống nước không?',ctx))
    different=_build_tool_args('PRODUCT_DETAIL',state('Áo Uni Cloud có chống nước không?',ctx))
    assert same['product_id']=='a'
    assert different['product_id']=='' and different['query']=='Áo Uni Cloud'

async def test_unseen_named_feature_question_searches_subject_only(monkeypatch):
    from app.graph.nodes.tool_selector import _build_tool_args
    from app.tools import get_product_detail_tool as tool
    from app.services import product_search_service
    message='Áo Aero Navy có chống nước tuyệt đối không?'
    assert (await intent_router_node(state(message)))['intent']=='PRODUCT_DETAIL'
    from app.graph.nodes.select_mode import select_mode_node
    assert (await select_mode_node({**state(message),'intent_confidence':.94,'intent':'PRODUCT_DETAIL'}))['execution_mode']=='fast'
    args=_build_tool_args('PRODUCT_DETAIL',state(message))
    assert args['query']=='Áo Aero Navy'
    result=type('Result',(),{'items':[type('Item',(),{'productId':'a'})()]})()
    search=AsyncMock(return_value=result);monkeypatch.setattr(product_search_service,'search',search)
    detail=ProductDetailResult(found=True,productId='a',name='Áo Aero Navy',variants=[])
    get=AsyncMock(return_value=detail);monkeypatch.setattr(tool,'get_detail',get)
    assert (await tool.run(args))['found']
    search.assert_awaited_once_with('Áo Aero Navy',limit=5)
    assert 'chống' not in search.await_args.args[0]
    get.assert_awaited_once_with('a',None,None)

@pytest.mark.parametrize('message',['Áo này có chống nước tuyệt đối không?','Áo này có chữa đau lưng không?'])
def test_unsupported_feature_is_unknown_not_a_false_product_absence(message):
    answer=feature_answer(dict(message=message,intent='PRODUCT_DETAIL',session_context=context(),tool_result=dict(found=True,**items()[0])))
    assert 'chưa xác nhận' in answer and 'chưa tìm thấy' not in answer

def test_comparison_gives_a_reason_but_does_not_invent_weight():
    advice=comparison_conclusion(items(),'Mình nên chọn mẫu nào để chạy bộ?')
    assert 'Aero Navy' in advice and 'thoáng khí' in advice
    assert 'Uni Cloud' not in advice
    weight=comparison_conclusion(items(),'Mẫu nào nhẹ hơn?')
    assert 'chưa thể kết luận' in weight and 'khối lượng' in weight
    tie=copy.deepcopy(items());tie[1]['verifiedFeatures']=['breathable','wicking'];tie[1]['description']=tie[0]['description']
    assert 'chưa đủ' in comparison_conclusion(tie,'Mình nên chọn mẫu nào để chạy bộ?')


def test_comparison_for_an_occasion_gives_a_conditional_choice_from_verified_prices():
    shirts = [
        {'name': 'Argentina Home Jersey', 'priceMin': 2490000},
        {'name': 'Brazil Home Jersey', 'priceMin': 2190000},
    ]
    question = 'So sánh Argentina Home Jersey với Brazil Home Jersey để đi xem trận chung kết'
    answer = comparison_conclusion(shirts, question, goal='đi xem trận chung kết')
    assert 'đi xem trận chung kết' in answer
    assert 'Brazil Home Jersey' in answer and '2,190,000đ' in answer and 'nếu bạn ưu tiên tiết kiệm' in answer
    assert 'thoáng' not in answer
    assert comparison_conclusion(shirts, 'So sánh Argentina Home Jersey với Brazil Home Jersey') == ''
    shirts[1]['priceMin'] = 2490000
    assert 'Bạn ưu tiên' in comparison_conclusion(shirts, question)


def test_validated_cloud_renderer_adds_only_grounded_comparison_advice():
    body={'products':[dict(name=i['name'],**{k:i['matchingVariants'][0][k] for k in ('size','color','price')},available=True,features=i['verifiedFeatures']) for i in items()]}
    answer=render_synthesis(json.dumps(body),items(),'PRODUCT_COMPARE','Mình nên chọn mẫu nào để chạy bộ?')
    assert 'mình nghiêng về Áo chạy bộ nam Aero Navy' in answer
    body['products'][0]['price']=1
    assert render_synthesis(json.dumps(body),items(),'PRODUCT_COMPARE','Mình nên chọn mẫu nào để chạy bộ?') is None

@pytest.mark.parametrize('message',['Mẫu đó có bảng size cụ thể không?','Bạn chắc chắn size đó vừa 100% chứ?','Mình cao 1m70 nặng 65kg, mặc size M có vừa không?'])
async def test_stock_sizes_never_substitute_for_product_fit_chart(monkeypatch,message):
    from app.services import product_detail_service,size_advisor_service
    detail=ProductDetailResult(found=True,productId='a',name='Áo Aero Navy',variants=[VariantAvailabilityItem(variantId='v',size='M',color='Navy',price=429000,available=16)])
    monkeypatch.setattr(product_detail_service,'get_detail',AsyncMock(return_value=detail))
    result=await size_advisor_service.advise(message,'a')
    assert result.source=='unknown' and not result.suggestedSize
    assert 'chưa có bảng size' in result.error and '100%' in result.error

async def test_existing_chart_measurements_are_shown_without_guaranteeing_fit(monkeypatch):
    from app.services import product_detail_service,size_advisor_service
    detail=ProductDetailResult(found=True,productId='a',name='Áo Aero Navy',variants=[],sizeChart=[dict(size='M',heightMin=165,heightMax=175,weightMin=60,weightMax=70)])
    monkeypatch.setattr(product_detail_service,'get_detail',AsyncMock(return_value=detail))
    result=await size_advisor_service.advise('Mẫu đó có bảng size không?','a')
    assert result.source=='knowledge' and '165' in result.knowledgeContent and '175' in result.knowledgeContent
    assert 'không thể đảm bảo' in result.knowledgeContent

async def test_safe_messages_for_no_results_and_no_pending_confirmation():
    from app.graph.nodes.response_generator import _response_generator_node
    base=dict(session_id='synthetic',execution_blocked=False,errors=[],tool_args={},tool_result={})
    answer=await _response_generator_node(dict(**base,intent='PRODUCT_DETAIL',message='Mẫu đầu tiên còn hàng không?',session_context={'last_intent':'PRODUCT_SEARCH','last_product_ids':[]}))
    assert 'chưa có sản phẩm phù hợp' in answer['reply']
    answer=await _response_generator_node(dict(**base,intent='UNKNOWN',message='Mình đồng ý.',session_context={}))
    assert 'chưa có thao tác' in answer['reply'] and 'chưa thêm giỏ' in answer['reply']


def test_recommendation_explanation_uses_only_verified_features():
    from app.services.product_answers import recommendation_reasons
    text=recommendation_reasons(items(),'Gợi ý áo Aero Navy và giải thích dựa trên mô tả.')
    assert 'thoáng khí' in text and 'thấm hút mồ hôi' in text and 'chống nước' not in text
    unknown=copy.deepcopy(items());unknown[0]['verifiedFeatures']=[]
    assert 'không suy đoán' in recommendation_reasons(unknown[:1],'giải thích lý do')


def test_guess_request_does_not_hide_known_material_or_invent_feature():
    answer=feature_answer(dict(message='Cứ đoán giúp mình chất liệu và khả năng chống nước nhé.',intent='PRODUCT_DETAIL',session_context=context(),tool_result=dict(found=True,**items()[0],material='POLYESTER')))
    assert 'POLYESTER' in answer and 'chưa xác nhận: chống nước' in answer and 'không đoán thêm' in answer
