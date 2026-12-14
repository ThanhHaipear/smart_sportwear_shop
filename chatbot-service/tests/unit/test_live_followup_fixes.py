import asyncio
from dataclasses import asdict
from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.evaluation.token_preflight import precounted_stream
from app.retrieval.product.parser.query_parser import parse_query
from app.retrieval.product.understanding import search_text,shopping_content
from app.retrieval.product.facts import matches


@pytest.fixture(autouse=True)
def retrieval_intelligence(monkeypatch):
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)


def product(**updates):
    doc=dict(status='ACTIVE',name='Áo chạy bộ nam Aero Navy',
        description='Áo thoáng khí, thấm hút mồ hôi.',brand='Nike',category='Áo thể thao',
        attributes={},sportCodes=['RUNNING'])
    return {**doc,**updates}


def test_natural_request_keeps_constraints_without_request_words():
    p=parse_query('Mình là nam, cần áo chạy bộ dưới 600 nghìn, shop gợi ý giúp nhé.')
    assert search_text(p)=='áo chạy bộ'
    assert p.gender=='MEN' and p.price_max==600000 and p.sport_type_hint=='chạy bộ'
    assert matches(product(),p)
    assert not matches(product(name='Áo chạy bộ nữ Coral Flow'),p)
    assert not matches(product(name='Áo bóng đá nam Blaze Red',sportCodes=['FOOTBALL']),p)


def test_instruction_suffix_does_not_become_product_identity():
    p=parse_query('Gợi ý áo Aero Navy và giải thích dựa trên mô tả.')
    assert search_text(p)=='áo Aero Navy'
    assert matches(product(),p)
    assert not matches(product(name='Áo chạy bộ nam Uni Cloud'),p)


def test_polite_nhe_does_not_erase_lightweight_requirement():
    polite=parse_query('Mình cần áo chạy bộ nhé.')
    light=parse_query('Mình cần áo chạy bộ nhẹ nhé.')
    assert 'lightweight' not in polite.required_features
    assert 'lightweight' in light.required_features
    assert matches(product(),polite)
    assert not matches(product(),light)
    assert matches(product(description='Áo nhẹ thoáng khí.'),light)


@pytest.mark.parametrize('name',['La Sportiva','Aero Navy 2.0','Phantom Rocket'])
def test_unrecognized_identity_is_preserved(name):
    p=parse_query('Mình cần áo '+name+' nhé.')
    assert name in shopping_content(p.semantic_text)
    assert not matches(product(),p)


async def test_merged_followup_reaches_search_without_folded_reparse(monkeypatch):
    from app.memory.shopping_request import merged_query
    from app.graph.nodes.tool_selector import _build_tool_args
    from app.services import product_search_service as service
    initial=parse_query('Mình là nam, cần áo chạy bộ dưới 600 nghìn, shop gợi ý giúp nhé.')
    context={'shopping_request':{'parsed':asdict(initial)},'selected_product_id':'p'}
    message='Ưu tiên màu xanh navy, size M nhé.'
    merged=merged_query(message,context)
    args=_build_tool_args('PRODUCT_SEARCH',dict(message=message,session_context=context,parsed_query=asdict(merged)))
    assert args['query']==merged.raw
    row=product(productId='p',variants=[dict(status='ACTIVE',size='M',color='Xanh navy',price=429000,availableQuantity=16)])
    candidates=AsyncMock(return_value={'items':[{'productId':'p'}]})
    monkeypatch.setattr(service.search_api_client,'search_products',candidates)
    monkeypatch.setattr(service.catalog_api_client,'get_index_documents',AsyncMock(return_value=[row]))
    result=await service.search(**args)
    assert len(result.items)==1
    assert result.items[0].availableSizes==['M'] and result.items[0].availableColors==['Xanh navy']
    assert result.items[0].priceMin==429000
    assert result.appliedFilters.gender=='MEN' and result.appliedFilters.priceMax==600000
    assert candidates.await_args.args[0]=='áo chạy bộ'


async def test_token_preflight_is_outside_provider_deadline():
    order=[]
    async def preflight(messages):
        order.append('count_start')
        await asyncio.sleep(.03)
        order.append('count_end')
    async def stream(config,messages,**kwargs):
        assert order==['count_start','count_end']
        assert kwargs=={'tier':'fast'}
        order.append('provider_started')
        # Deliberately shorter than count duration: only generation is timed.
        await asyncio.wait_for(asyncio.sleep(0),timeout=.01)
        yield 'validated text'
    assert [v async for v in precounted_stream(stream,preflight,None,[],tier='fast')]==['validated text']
    assert order[-1]=='provider_started'


async def test_count_failure_prevents_generation():
    started=[]
    async def preflight(messages):raise ValueError('token_cap')
    async def stream(*args,**kwargs):
        started.append(True)
        yield 'must not dispatch'
    with pytest.raises(ValueError,match='token_cap'):
        [v async for v in precounted_stream(stream,preflight,None,[])]
    assert not started


async def test_overall_deadline_still_cancels_token_preflight():
    count_cancelled=asyncio.Event()
    async def preflight(messages):
        try:await asyncio.Event().wait()
        finally:count_cancelled.set()
    async def stream(*args,**kwargs):
        raise AssertionError('Do not dispatch after cancellation')
        yield
    async def collect():return [v async for v in precounted_stream(stream,preflight,None,[])]
    with pytest.raises(asyncio.TimeoutError):await asyncio.wait_for(collect(),timeout=.01)
    assert count_cancelled.is_set()
