from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.retrieval.product.parser.query_parser import parse_query
from app.retrieval.product.facts import matches
from app.services.product_search_service import verified_item
from app.graph.nodes.intent_router import detect_intent
from app.graph.nodes.response_generator import response_generator_node


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)


@pytest.mark.parametrize('query,expected',[
    ('Áo Aero Navy từ 400 đến 450 nghìn',None),
    ('Giày Cobalt Ride size 42 từ 1tr đến 1tr5',None),
    ('Giày đen từ 1tr đến 1tr5','BLACK'),
    ('Giày từ 1tr đến 1tr5 màu đen','BLACK'),
    ('Áo từ 400 đến 450 nghìn không màu đen',None),
])
def test_price_connector_does_not_become_color(query,expected):
    parsed=parse_query(query)
    assert parsed.color==expected and parsed.color_family==expected
    if 'không' in query:assert parsed.excluded_colors==['BLACK']


def test_valid_blue_variant_survives_price_range_and_other_variants_do_not():
    parsed=parse_query('Giày Cobalt Ride size 42 từ 1tr đến 1tr5')
    doc={'productId':'p','name':'Giày Cobalt Ride','status':'ACTIVE','description':'Giày chạy bộ.',
        'variants':[{'id':'v','status':'ACTIVE','color':'Xanh dương','size':'42','price':1200000,'availableQuantity':2}]}
    assert verified_item(doc,parsed).matchingVariants[0]['price']==1200000
    doc['variants'][0]['price']=1600000
    assert verified_item(doc,parsed) is None
    doc['variants'][0].update(price=1200000,size='43')
    assert verified_item(doc,parsed) is None


@pytest.mark.parametrize('gender,name', [('nữ','Turf Spark'),('nam','Turf Shadow')])
def test_football_word_order_preserves_other_identity_and_surface_checks(gender,name):
    parsed=parse_query(f'Tìm Giày đá bóng {gender} {name}')
    doc={'name':f'Giày đá bóng {gender} {name}','status':'ACTIVE','description':'Giày sân cỏ nhân tạo.'}
    assert matches(doc,parsed)
    assert not matches({**doc,'name':f'Giày chạy bộ {gender} {name}'},parsed)
    assert not matches({**doc,'name':f'Giày đá bóng {gender} Other Model'},parsed)


@pytest.mark.parametrize('message,intent',[
    ('Giày Uni Red Court size 42 màu đỏ','PRODUCT_SEARCH'),
    ('Mẫu đó còn size 42 không?','PRODUCT_DETAIL'),
    ('mau do con size 42 khong?','PRODUCT_DETAIL'),
    ('Mẫu thứ hai màu đỏ','PRODUCT_DETAIL'),
    ('Thêm mẫu đó màu đỏ vào giỏ','ADD_TO_CART'),
])
def test_color_is_not_a_product_reference(message,intent):
    assert detect_intent(message)[0]==intent


@pytest.mark.parametrize('message',['Chào shop','xin chào shop!','chao ban','Hello shop'])
async def test_greeting_does_not_call_llm(message,monkeypatch):
    from app.graph.nodes import response_generator as generator
    llm=AsyncMock(side_effect=AssertionError('Greeting must not call LLM'))
    monkeypatch.setattr(generator,'_llm_reply',llm)
    result=await response_generator_node({'session_id':'synthetic','intent':'UNKNOWN','message':message,'execution_blocked':False})
    assert 'Chào' in result['reply'];llm.assert_not_awaited()


async def test_greeting_skips_tool_selector_llm_and_keeps_shopping_message(monkeypatch):
    from app.graph.nodes.select_mode import select_mode_node
    from app.services import llm_client
    from app.services.greetings import is_greeting
    monkeypatch.setattr(llm_client,'is_available',lambda: (_ for _ in ()).throw(AssertionError('Greeting must short circuit')))
    assert await select_mode_node({'session_id':'synthetic','intent':'UNKNOWN','message':'Chào shop','intent_confidence':.4})=={'execution_mode':'clarify'}
    assert not is_greeting('Chào shop, tìm giày màu đỏ size 42')
