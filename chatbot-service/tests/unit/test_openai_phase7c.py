"""Targeted OpenAI compatibility checks; every HTTP request uses MockTransport."""
import asyncio
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

from app.config.settings import Settings
from app.providers.base_provider import ModelTarget, ProviderError
from app.providers.openai_provider import OpenAIProvider
from app.routing import fallback_router

TARGET = ModelTarget('openai', 'gpt-6-luna')
MESSAGES = [{'role':'user', 'content':'Reply with OK.'}]


def config(**updates):
    return Settings(_env_file=None, **dict(MODEL_PROVIDER='openai', MODEL_NAME=TARGET.model,
        OPENAI_API_KEY='synthetic-openai-key', OPENAI_REASONING_EFFORT='none',
        LLM_APPROVED_FALLBACKS=[], LLM_ADVANCED_PROVIDER='', LLM_ADVANCED_MODEL='',
        **updates))


def completion(**choice):
    return {'choices':[{'message':{'content':'OK'}, 'finish_reason':'stop', **choice}],
            'usage':{'prompt_tokens':11, 'completion_tokens':8, 'completion_tokens_details':{'reasoning_tokens':3}}}


async def test_serialization_pool_usage_and_no_reasoning_double_count():
    seen = []
    async def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        assert str(request.url) == 'https://api.openai.com/v1/chat/completions'
        assert body['store'] is False and body['service_tier'] == 'default'
        assert body['reasoning_effort'] == 'none' and body['max_completion_tokens'] == 32
        assert 'temperature' not in body
        assert body['prompt_cache_options'] == {'mode':'explicit'}
        return httpx.Response(200, json=completion())
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAIProvider(config(), client=client)
        for _ in range(2):
            result = await provider.complete(TARGET, MESSAGES, temperature=0, max_tokens=32)
            assert result.usage.output_tokens == 8 and result.usage.reasoning_tokens == 3
            assert not client.is_closed
    assert len(seen) == 2


async def test_strict_schema_and_existing_function_call_interface():
    schema = {'type':'object', 'properties':{'ok':{'type':'boolean'}}, 'required':['ok'], 'additionalProperties':False}
    cfg = config(OPENAI_RESPONSE_SCHEMA=schema)
    async def handler(request):
        body = json.loads(request.content)
        assert body['response_format']['json_schema'] == {'name':'shopping_answer', 'strict':True, 'schema':schema}
        assert body['tools'][0]['function']['name'] == 'search_products'
        return httpx.Response(200, json=completion(message={'tool_calls':[{'function':{
            'name':'search_products', 'arguments':'{"query":"Aero"}'}}]}, finish_reason='tool_calls'))
    provider = OpenAIProvider(cfg, httpx.MockTransport(handler))
    result = await provider.complete(TARGET, MESSAGES, temperature=0, max_tokens=32,
        tools=[{'type':'function', 'function':{'name':'search_products', 'parameters':{'type':'object'}}}])
    assert result.tool_call == ('search_products', {'query':'Aero'})


@pytest.mark.parametrize('choice,category', [
    ({'finish_reason':'length'}, 'token_budget_exhausted'),
    ({'message':{'content':None, 'refusal':'synthetic refusal'}}, 'refusal'),
    ({'finish_reason':'content_filter'}, 'refusal'),
    ({'finish_reason':None}, 'incomplete_output'),
])
async def test_rejected_output_preserves_usage(choice, category):
    provider = OpenAIProvider(config(), httpx.MockTransport(lambda _: httpx.Response(200, json=completion(**choice))))
    with pytest.raises(ProviderError) as caught:
        await provider.complete(TARGET, MESSAGES, temperature=0, max_tokens=32)
    assert caught.value.category == category and caught.value.usage.output_tokens == 8


@pytest.mark.parametrize('status,code,category,retryable', [
    (400, None, 'invalid_request', False), (401, None, 'authentication', False),
    (403, None, 'permission', False), (429, 'insufficient_quota', 'insufficient_quota', False),
    (429, 'rate_limit_exceeded', 'rate_limit', True), (500, None, 'unavailable', True),
    (502, None, 'unavailable', True), (503, None, 'unavailable', True), (504, None, 'unavailable', True),
])
async def test_normalized_errors_hide_upstream_secrets(status, code, category, retryable):
    provider = OpenAIProvider(config(), httpx.MockTransport(lambda _: httpx.Response(status,
        headers={'retry-after':'17'}, json={'error':{'code':code, 'message':'private-provider-body'}})))
    with pytest.raises(ProviderError) as caught:
        await provider.complete(TARGET, MESSAGES, temperature=0, max_tokens=32)
    assert caught.value.category == category and caught.value.retryable is retryable
    assert caught.value.retry_after_seconds == 17 and 'private' not in str(caught.value)


async def test_no_early_retry_or_cross_provider_on_quota_or_retry_after(monkeypatch):
    calls = []
    class Fake:
        async def complete(self, target, *args, **kwargs):
            calls.append(target)
            raise ProviderError('rate_limit', True, retry_after_seconds=60)
    monkeypatch.setattr(fallback_router, 'build_provider', lambda *_:Fake())
    assert await fallback_router.complete(config(), MESSAGES) is None
    assert calls == [TARGET]


async def test_stream_refusal_truncation_incomplete_and_usage():
    async def collect(events):
        text = ''.join('data: '+json.dumps(event)+'\n\n' for event in events) + 'data: [DONE]\n\n'
        provider = OpenAIProvider(config(), httpx.MockTransport(lambda _:httpx.Response(200, text=text)))
        return [chunk async for chunk in provider.stream(TARGET, MESSAGES, temperature=0, max_tokens=32)]
    events = [{'choices':[{'delta':{'content':'OK'}}]}, {'choices':[{'delta':{}, 'finish_reason':'stop'}]},
              {'choices':[], 'usage':completion()['usage']}]
    chunks = await collect(events)
    assert chunks[-1].finished and chunks[-2].usage.reasoning_tokens == 3
    for event, category in [({'choices':[{'delta':{}, 'finish_reason':'length'}]}, 'token_budget_exhausted'),
                            ({'choices':[{'delta':{'refusal':'refused'}}]}, 'refusal'),
                            ({'choices':[]}, 'incomplete_stream')]:
        with pytest.raises(ProviderError) as caught:
            await collect([event])
        assert caught.value.category == category


async def test_cancellation_closes_stream_and_invalid_endpoint_never_dispatches():
    closed = []
    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.sleep(60)
            yield b''
        async def aclose(self): closed.append(True)
    provider = OpenAIProvider(config(), httpx.MockTransport(lambda _:httpx.Response(200, stream=Slow())))
    iterator = provider.stream(TARGET, MESSAGES, temperature=0, max_tokens=32)
    task = asyncio.create_task(anext(iterator))
    await asyncio.sleep(.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError): await task
    await iterator.aclose()
    assert closed
    cfg = config(OPENAI_API_BASE_URL='https://unapproved.invalid/v1')
    with pytest.raises(ProviderError, match='unapproved_endpoint'):
        await OpenAIProvider(cfg).complete(TARGET, MESSAGES, temperature=0, max_tokens=32)


def load_harness():
    path = Path(__file__).resolve().parents[3] / 'scripts/qa/openai-phase7c-smoke.py'
    spec = importlib.util.spec_from_file_location('phase7c_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_persistent_budget_and_minimal_payload_gate(tmp_path):
    module = load_harness()
    path = tmp_path / 'ledger.json'
    ledger = module.Ledger(path)
    events = []
    dispatched = []
    async def raw(request):
        dispatched.append(request)
        raise httpx.ReadTimeout('synthetic', request=request)
    transport = module.MinimalTransport(httpx.MockTransport(raw), ledger, (), events)
    async with httpx.AsyncClient(transport=transport) as client:
        provider = OpenAIProvider(module.experimental_config(config()), client=client)
        with pytest.raises(module.SecurityStop, match='minimal_payload_mismatch'):
            await provider.complete(TARGET, [{'role':'user','content':'unapproved'}], temperature=0, max_tokens=32)
        assert not dispatched and ledger.budget.attempts == 0
        with pytest.raises(httpx.ReadTimeout):
            await provider.complete(TARGET, MESSAGES, temperature=0, max_tokens=32)
    resumed = module.Ledger(path)
    assert resumed.budget.attempts == 1 and resumed.budget.http_requests == 1
    assert resumed.budget.reserved_usd == pytest.approx(.000442)
    assert resumed.doc['unresolved_usage_attempts'] == 1
    resumed.budget.reserved_usd = .9999
    with pytest.raises(module.SecurityStop, match='inference_or_cost_budget_exhausted'):
        resumed.admit(generation=True)
    assert resumed.budget.attempts == 1


async def test_missing_approval_blocks_before_transport(tmp_path):
    module = load_harness()
    ledger = module.Ledger(tmp_path/'ledger.json')
    with pytest.raises(module.SecurityStop, match='missing_owner_approval'):
        await module.minimal(config(), ledger, (), None, {})
    assert ledger.budget.attempts == ledger.budget.http_requests == 0


async def test_existing_langgraph_to_openai_adapter_validates_product_before_reply(monkeypatch):
    from unittest.mock import AsyncMock
    from app.config.settings import settings
    from app.graph.chat_graph import run_chat_graph
    from app.graph.nodes import save_result
    from app.tools.registry import registry
    from app.services import llm_client
    for name, value in dict(MODEL_PROVIDER='openai', MODEL_NAME=TARGET.model,
        OPENAI_API_KEY='synthetic-openai-key', OPENAI_REASONING_EFFORT='none',
        LLM_EXTERNAL_ENABLED=True, LLM_FAST_PROVIDER='', LLM_FAST_MODEL='',
        LLM_ADVANCED_PROVIDER='', LLM_ADVANCED_MODEL='', LLM_APPROVED_FALLBACKS=[],
        LLM_MAX_ATTEMPTS=1, LLM_RETRIES_PER_MODEL=0, RETRIEVAL_INTELLIGENCE_ENABLED=True,
        LLM_SHOPPING_SYNTHESIS_ENABLED=True).items():
        monkeypatch.setattr(settings, name, value)
    product = dict(productId='fixture-public-product', slug='fixture-aero', name='Áo Aero Navy',
        description='Áo thoáng khí.', priceMin=400000, priceMax=400000, totalAvailable=1,
        verifiedFeatures=['breathable'], matchingVariants=[{'size':'M', 'color':'Xanh', 'price':400000, 'available':1}])
    answer = json.dumps({'products':[{'name':product['name'], 'size':'M', 'color':'Xanh',
        'price':400000, 'available':True, 'features':['breathable']}]}, ensure_ascii=False)
    definition, _ = registry.get('recommend_products')
    monkeypatch.setitem(registry._tools, 'recommend_products',
        (definition, AsyncMock(return_value={'items':[product]})))
    monkeypatch.setattr(save_result, '_db_save', AsyncMock())
    select = AsyncMock(side_effect=AssertionError('No extra model call'))
    monkeypatch.setattr(llm_client, 'select_tool', select)
    calls = []
    async def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        assert 'fixture-public-product' not in request.content.decode()
        return httpx.Response(200, json=completion(message={'content':answer}))
    monkeypatch.setattr(fallback_router, 'build_provider',
        lambda cfg, target:OpenAIProvider(cfg, httpx.MockTransport(handler)))
    result = await run_chat_graph('synthetic-phase7c-graph', None, 'test', 'Gợi ý áo thoáng khí', is_new_session=True)
    await save_result.drain_pending_saves()
    assert len(calls) == 1 and result['llm_attempts'] == 1
    assert '400,000đ' in result['reply'] and 'Áo Aero Navy' in result['reply']
    assert '{"products"' not in result['reply']
    select.assert_not_awaited()
