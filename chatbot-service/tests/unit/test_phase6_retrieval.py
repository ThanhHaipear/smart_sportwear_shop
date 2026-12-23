import asyncio,copy,json
from unittest.mock import AsyncMock
import pytest
from app.config.settings import settings
from app.retrieval.product.parser.query_parser import parse_query
from app.retrieval.product.understanding import search_text
from app.retrieval.product.facts import matches,evidence
from app.retrieval.product.request_context import request_facts,current
from app.services import product_search_service as service
from app.clients import catalog_api_client


@pytest.fixture(autouse=True)
def enabled(monkeypatch):monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)


def doc(price=300000,stock=2,size='L',name='Áo chạy bộ Aero Navy',**extra):
    return {'productId':'p','status':'ACTIVE','name':name,'description':'Áo chạy bộ thoáng khí.',
            'brand':'Nike','category':'Áo thể thao','attributes':{},
            'variants':[{'status':'ACTIVE','size':size,'color':'Đen','price':price,'availableQuantity':stock}],**extra}


@pytest.mark.parametrize('query',['Giày đá bóng trong nhà','Giày bóng đá sân trong nhà','Giày futsal'])
def test_futsal_aliases_require_verified_indoor_football(query):
    parsed=parse_query(query)
    assert search_text(parsed)=='futsal' and parsed.surface=='IC'
    assert matches(doc(name='Giày futsal Uni Red Court',description='Giày futsal unisex.'),parsed)
    assert not matches(doc(name='Giày chạy bộ',description='Giày chạy bộ nhẹ.'),parsed)


@pytest.mark.parametrize('query',['Áo giữ ấm khi đá bóng','Áo giử nhiệt','Áo giữ nhiệt dài tay'])
def test_warmth_is_based_on_description_not_material_inference(query):
    parsed=parse_query(query)
    assert search_text(parsed)=='giữ nhiệt' or 'long_sleeve' in parsed.required_features
    assert matches(doc(name='Áo giữ nhiệt bóng đá Uni Core',description='Áo giữ nhiệt bóng đá unisex dài tay.'),parsed)
    assert not matches(doc(description='Áo thường.',attributes={'material':'THERMAL_POLYESTER'}),parsed)


@pytest.mark.parametrize('query',['binh nuoc Black Flow','Bình nuóc Black Flow','binh nuoc the thao Black Flow'])
def test_unaccented_bottle_preserves_exact_model_name(query):
    assert search_text(parse_query(query))=='Black Flow'
    assert matches(doc(name='Bình nước Black Flow',description='Bình nước thể thao.'),parse_query(query))


def test_negative_source_feature_is_not_positive_evidence():
    assert 'warmth' not in evidence(doc(description='Không giữ nhiệt.'))
    assert 'breathable' not in evidence(doc(description='Không có tính năng thoáng khí.'))


async def test_same_request_hydration_is_reused_and_cannot_be_poisoned(monkeypatch):
    fetch=AsyncMock(return_value=[doc()]);monkeypatch.setattr(catalog_api_client,'_fetch_index_documents',fetch)
    with request_facts():
        a,b=await asyncio.gather(catalog_api_client.get_index_documents(['p']),catalog_api_client.get_index_documents(['p','p']))
        a[0]['variants'][0]['price']=1
        again=await catalog_api_client.get_index_documents(['p'])
        assert again[0]['variants'][0]['price']==300000 and fetch.await_count==1
    assert current.get() is None


async def test_separate_requests_observe_new_prices_and_stock(monkeypatch):
    fetch=AsyncMock(side_effect=[[doc()],[doc(price=500000,stock=0)]])
    monkeypatch.setattr(catalog_api_client,'_fetch_index_documents',fetch)
    async def one():
        with request_facts():return await catalog_api_client.get_index_documents(['p'])
    assert (await one())[0]['variants'][0]['availableQuantity']==2
    assert (await one())[0]['variants'][0]['availableQuantity']==0
    assert fetch.await_count==2


async def test_concurrent_request_contexts_do_not_share_facts(monkeypatch):
    calls=0
    async def fetch(ids):
        nonlocal calls
        calls+=1;await asyncio.sleep(.01);return [doc()]
    monkeypatch.setattr(catalog_api_client,'_fetch_index_documents',fetch)
    async def one():
        with request_facts():return await catalog_api_client.get_index_documents(['p'])
    await asyncio.gather(one(),one());assert calls==2


async def test_stale_search_price_or_size_can_recover_only_with_fresh_validation(monkeypatch):
    calls=[]
    async def search(query,limit,filters):
        calls.append(filters)
        return {'items':[] if filters.get('maxPrice') is not None or filters.get('size') else [{'productId':'p'}]}
    monkeypatch.setattr(service.search_api_client,'search_products',search)
    monkeypatch.setattr(catalog_api_client,'get_index_documents',AsyncMock(return_value=[doc()]))
    result=await service.search('Áo Aero Navy size L dưới 400k')
    assert len(result.items)==1 and len(calls)==2
    assert calls[0]['maxPrice']==400000 and 'maxPrice' not in calls[1]
    assert result.items[0].priceMax==300000 and result.items[0].availableSizes==['L']
    # Same candidate is NOT eligible if the fresh Catalog price exceeds budget.
    monkeypatch.setattr(catalog_api_client,'get_index_documents',AsyncMock(return_value=[doc(price=500000)]))
    assert not (await service.search('Áo Aero Navy size L dưới 400k')).items


async def test_stale_search_availability_never_authorizes_current_stock(monkeypatch):
    search=AsyncMock(return_value={'items':[{'productId':'p'}]})
    monkeypatch.setattr(service.search_api_client,'search_products',search)
    monkeypatch.setattr(catalog_api_client,'get_index_documents',AsyncMock(return_value=[doc(stock=0)]))
    result=await service.search('Áo Aero Navy')
    assert not result.items and search.await_args.kwargs['filters']['inStockOnly'] is False


async def test_candidate_expansion_is_bounded_and_catalog_still_filters(monkeypatch):
    requests=[]
    async def search(query,limit,filters):
        requests.append(limit);return {'items':[{'productId':str(i)} for i in range(200)]}
    async def docs(ids):return [doc(name='Áo chạy bộ Aero Navy',productId=pid) for pid in ids]
    monkeypatch.setattr(service.search_api_client,'search_products',search)
    monkeypatch.setattr(catalog_api_client,'get_index_documents',AsyncMock(return_value=[]))
    result=await service.search('Áo Aero Navy size L')
    assert not result.items and requests==[20,80]
    assert max(len(c.args[0]) for c in catalog_api_client.get_index_documents.await_args_list)<=80


def test_parse_reuse_is_request_scoped_and_respects_flag_rollback(monkeypatch):
    with request_facts() as context:
        a=parse_query('Quần Swift Black size L')
        a.required_features.append('poison')
        b=parse_query('Quần Swift Black size L')
        assert 'poison' not in b.required_features and len(context.queries)==1
        monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',False)
        assert parse_query('Quần Swift Black size L').color_family=='BLACK'
    assert not context.queries


def test_metrics_have_only_bounded_labels_no_customer_text():
    from app.observability.retrieval_metrics import event,prometheus_lines
    event('recovery');text='\n'.join(prometheus_lines(True))
    assert 'chatbot_retrieval_intelligence_enabled 1' in text and 'event="recovery"' in text
    assert 'Aero' not in text and 'session' not in text
    with pytest.raises(ValueError):event('customer-id')


async def test_template_route_never_builds_unused_llm_context(monkeypatch):
    from app.graph.nodes import response_generator
    def forbidden(_):raise AssertionError('Template must not construct an LLM prompt')
    monkeypatch.setitem(response_generator._CTX_FORMATTERS,'PRODUCT_SEARCH',forbidden)
    monkeypatch.setattr(response_generator.llm_client,'chat_complete',AsyncMock(side_effect=AssertionError('No LLM')))
    reply=await response_generator._llm_reply({'message':'Tìm áo','model_tier':'template'},'PRODUCT_SEARCH',
        {'items':[{'name':'Áo thử','priceMin':100000,'totalAvailable':1}],'total':1})
    assert 'Áo thử' in reply


def test_monitoring_loggers_do_not_record_nested_secrets_or_customer_text(caplog):
    import logging
    from app.observability import trace_logger,tool_call_logger,evaluation_logger
    with caplog.at_level(logging.DEBUG):
        trace_logger.log_chat_request(logging.getLogger('phase6.test'),'private-session','private-user','web','test@example.com')
        trace_logger.log_tool_call(logging.getLogger('phase6.test'),'private-session','search_products',{'context':{'token':'nested-secret'}})
        tool_call_logger.log_tool_call('private-session','search_products',{'query':'test@example.com','context':{'token':'nested-secret'}})
        evaluation_logger.log_turn(session_id='private-session',user_id='private-user',query='test@example.com',
            intent='PRODUCT_SEARCH',tool='search_products',latency_ms=1,success=True,reply='public')
    for value in ('private-session','private-user','test@example.com','nested-secret'):
        assert value not in caplog.text


async def test_fresh_availability_survives_stale_search_stock(monkeypatch):
    async def search(query,limit,filters):
        return {'items':[] if filters.get('inStockOnly',True) else [{'productId':'p'}]}
    monkeypatch.setattr(service.search_api_client,'search_products',search)
    monkeypatch.setattr(catalog_api_client,'get_index_documents',AsyncMock(return_value=[doc(stock=3)]))
    assert len((await service.search('Áo Aero Navy')).items)==1


async def test_missing_or_inactive_index_record_remains_an_explicit_false_negative(monkeypatch):
    monkeypatch.setattr(service.search_api_client,'search_products',AsyncMock(return_value={'items':[]}))
    hydrate=AsyncMock(return_value=[]);monkeypatch.setattr(catalog_api_client,'get_index_documents',hydrate)
    assert not (await service.search('Áo Aero Navy size L')).items
    assert doc()['variants'][0]['availableQuantity']>0  # eligible source record not discoverable in Search
    assert all(not call.args[0] for call in hydrate.await_args_list)


def test_isolated_canary_plan_and_port_guards():
    import importlib.util
    from pathlib import Path
    spec=importlib.util.spec_from_file_location('canary',Path(__file__).parents[3]/'scripts/run/phase6-canary.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    assert module.plan(.5)['status']=='blocked_resources'
    prepared=module.plan(2)
    assert prepared['config']['RETRIEVAL_INTELLIGENCE_ENABLED'] is True
    assert prepared['config']['LLM_EXTERNAL_ENABLED'] is False
    assert prepared['config']['CHATBOT_DATABASE_URL']==prepared['config']['REDIS_URL']==''
    with pytest.raises(ValueError):module.plan(2,8002)
    assert settings.model_fields['RETRIEVAL_INTELLIGENCE_ENABLED'].default is False


@pytest.mark.parametrize('enhanced',[False,True])
async def test_actual_sse_handler_and_cards_with_fixture_backend(monkeypatch,enhanced):
    import importlib.util
    from pathlib import Path
    import httpx
    from app.evaluation.phase6 import FixtureBackend
    from app.memory.store_factory import init_store
    from app.tools.registry import setup_registry
    from app.graph.nodes import save_result
    from app.api.chat_stream import chat_stream
    from app.schemas.chat import ChatRequest
    root=Path(__file__).parents[3]
    docs=json.loads((root/'services/search-service/evaluation/phase3/corpus.json').read_text(encoding='utf-8'))
    spec=importlib.util.spec_from_file_location('words',root/'services/search-service/app/services/query_terms.py')
    words=importlib.util.module_from_spec(spec);spec.loader.exec_module(words)
    backend=FixtureBackend(docs,words.keyword_query)
    client=httpx.AsyncClient(transport=backend.transport(),trust_env=False)
    monkeypatch.setattr(catalog_api_client,'get_client',lambda _:client)
    monkeypatch.setattr(service.search_api_client,'get_client',lambda _:client)
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',enhanced)
    monkeypatch.setattr(settings,'LLM_EXTERNAL_ENABLED',False)
    monkeypatch.setattr(settings,'SEARCH_API_BASE_URL','http://127.0.0.1:8090')
    monkeypatch.setattr(settings,'CATALOG_API_BASE_URL','http://127.0.0.1:8092')
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    await init_store(redis_url='',ttl=3600);setup_registry()
    try:
        response=await chat_stream(ChatRequest(sessionId='phase6-synthetic-sse',message='Tìm áo Argentina',isNewSession=True))
        chunks=[]
        async for chunk in response.body_iterator:chunks.append(chunk.decode() if isinstance(chunk,bytes) else chunk)
        events=[json.loads(line[6:]) for line in ''.join(chunks).splitlines() if line.startswith('data: ')]
        done=next(event for event in events if event.get('done'))
        assert any(event.get('delta') for event in events)
        assert len(done['products'])==1 and 'Argentina' in done['products'][0]['name']
        assert done['ttftMs'] is not None and not any(event.get('error') for event in events)
        await save_result.drain_pending_saves()
    finally:await client.aclose()
