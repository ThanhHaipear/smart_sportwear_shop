from unittest.mock import AsyncMock
import pytest
from app.retrieval.product.parser.query_parser import parse_query
from app.services.product_search_service import _to_item, _matches_request, _search_filters
from app.graph.nodes.response_generator import _fallback_recommend
from app.graph.nodes.validate_answer import _stated_prices
from app.clients import order_api_client


def test_default_brand_is_exact_and_slug_is_sent_to_search():
    parsed=parse_query('Shop có áo Nike không?')
    assert parsed.brand=='Nike'
    assert _search_filters(parsed)['brandSlug']=='nike'
    assert parse_query('Niketown').brand is None
    assert not _matches_request({'name':'Giày Nike','category':'Giày','brand':'Nike'},parsed)
    assert not _matches_request({'name':'Áo Adidas','category':'Áo','brand':'Adidas'},parsed)
    assert _matches_request({'name':'Nike Home Jersey','category':'Áo','brand':'Nike'},parsed)


def test_retrieval_keeps_accents_and_removes_only_facet_words():
    parsed=parse_query('Tôi muốn mua giày size 42 màu đen dưới 2 triệu')
    assert parsed.semantic_text=='Tôi muốn mua giày'
    assert parsed.size=='42' and parsed.price_max==2000000 and parsed.color_family=='BLACK'


def test_stock_price_size_color_must_match_same_variant():
    doc={'productId':'p','name':'Áo Nike','variants':[
        {'status':'ACTIVE','size':'M','color':'Trắng','price':100000,'availableQuantity':1},
        {'status':'ACTIVE','size':'L','color':'Đen','price':500000,'availableQuantity':3},
        {'status':'ACTIVE','size':'M','color':'Đen','price':100000,'availableQuantity':0}]}
    assert _to_item(doc,_search_filters(parse_query('áo size M màu đen dưới 200k'))) is None
    item=_to_item(doc,_search_filters(parse_query('áo size M màu trắng dưới 200k')))
    assert item.totalAvailable==1 and item.availableColors==['Trắng'] and item.priceMax==100000


@pytest.mark.parametrize('text,expected',[('999.000₫',999000),('999000 VND',999000),('999k',999000),('2,49 triệu',2490000),('2.490.000đ',2490000)])
def test_price_grounding_recognizes_common_currency_formats(text,expected):
    assert _stated_prices(text)==[expected]


def test_recommendation_fallback_shows_real_items():
    reply=_fallback_recommend({'items':[{'name':'Áo thật','priceMin':100000}]})
    assert 'Áo thật' in reply and '100,000' in reply


async def test_order_lookup_paginates_user_owned_orders(monkeypatch):
    get=AsyncMock(side_effect=[{'data':[{'orderCode':'ORD-11111111'}],'meta':{'totalPages':2}},{'data':[{'id':'mine','orderCode':'ORD-12AB34CD'}],'meta':{'totalPages':2}}])
    monkeypatch.setattr(order_api_client.http,'get',get)
    result=await order_api_client.find_by_code('token','ord-12ab34cd')
    assert result['id']=='mine'
    assert get.await_args.kwargs['params']['page']==2
