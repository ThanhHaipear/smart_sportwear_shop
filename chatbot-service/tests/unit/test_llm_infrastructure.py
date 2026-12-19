import asyncio
import json
import logging
import time
from unittest.mock import AsyncMock
import httpx
import pytest

from app.config.settings import Settings
from app.providers.base_provider import Completion, Usage, StreamChunk, ProviderError, PartialStreamError, ModelTarget
from app.providers.openai_provider import OpenAIProvider
from app.providers.anthropic_provider import AnthropicProvider
from app.routing import fallback_router as engine
from app.routing.model_router import generation_tier, targets
from app.routing.request_budget import request_budget
from app.observability import llm_metrics


def config(**kwargs):
    values=dict(_env_file=None,MODEL_PROVIDER='openai',MODEL_NAME='fast-test',OPENAI_API_KEY='test-key',ANTHROPIC_API_KEY='test-key',
                LLM_RETRIES_PER_MODEL=0,LLM_RETRY_BACKOFF_SECONDS=0,
                LLM_ALLOWED_PROVIDERS=['openai','anthropic'])  # Historical explicit multi-provider coverage.
    values.update(kwargs)
    return Settings(**values)


MESSAGES=[{'role':'user','content':'Tư vấn áo tập thể thao'}]


@pytest.mark.parametrize('intent,message,tier',[
    ('UNKNOWN','xin chào','template'),('ORDER_STATUS','đơn hàng của tôi','template'),
    ('PRODUCT_SEARCH','tìm giày size 42','template'),('KNOWLEDGE_QA','phí ship','template'),
    ('RECOMMEND_PRODUCTS','gợi ý áo tập','fast'),('PRODUCT_SEARCH','tư vấn áo phù hợp','fast'),
    ('RECOMMEND_PRODUCTS','so sánh chi tiết ưu nhược điểm','advanced')])
def test_deterministic_routing(intent,message,tier):
    assert generation_tier(intent,message)==tier


def test_fallbacks_are_explicit_and_unavailable_providers_are_skipped():
    cfg=config(LLM_APPROVED_FALLBACKS=['anthropic:approved','local:not-enabled','openai:fast-test'])
    assert targets(cfg)==[ModelTarget('openai','fast-test'),ModelTarget('anthropic','approved')]
    assert targets(config(LLM_EXTERNAL_ENABLED=False))==[]


async def test_transient_failure_uses_only_approved_fallback(monkeypatch):
    calls=[]
    class Fake:
        async def complete(self,target,*args,**kwargs):
            calls.append(target)
            if target.provider=='openai':raise ProviderError('unavailable',True)
            return Completion('thành công',usage=Usage(10,5))
    monkeypatch.setattr(engine,'build_provider',lambda *_:Fake())
    cfg=config(LLM_APPROVED_FALLBACKS=['anthropic:approved'])
    result=await engine.complete(cfg,MESSAGES)
    assert result.text=='thành công'
    assert [c.provider for c in calls]==['openai','anthropic']


async def test_auth_error_does_not_retry_or_fallback(monkeypatch):
    call=AsyncMock(side_effect=ProviderError('authentication'))
    class Fake: complete=call
    monkeypatch.setattr(engine,'build_provider',lambda *_:Fake())
    assert await engine.complete(config(LLM_RETRIES_PER_MODEL=2,LLM_APPROVED_FALLBACKS=['anthropic:backup']),MESSAGES) is None
    assert call.await_count==1


async def test_all_operations_share_attempt_budget(monkeypatch):
    call=AsyncMock(return_value=Completion('ok'))
    class Fake: complete=call
    monkeypatch.setattr(engine,'build_provider',lambda *_:Fake())
    cfg=config(LLM_MAX_ATTEMPTS=1)
    with request_budget(cfg):
        assert await engine.complete(cfg,MESSAGES,operation='rewrite')
        assert await engine.complete(cfg,MESSAGES,operation='generation') is None
    assert call.await_count==1


async def test_zero_attempt_cap_allows_more_than_three_calls_in_one_message(monkeypatch):
    call = AsyncMock(return_value=Completion('ok'))

    class Fake:
        complete = call

        async def stream(self, *args, **kwargs):
            yield StreamChunk(text='ok', finished=True)

    monkeypatch.setattr(engine, 'build_provider', lambda *_: Fake())
    cfg = config(LLM_MAX_ATTEMPTS=0)
    with request_budget(cfg) as budget:
        for _ in range(4):
            assert await engine.complete(cfg, MESSAGES)
        assert [chunk async for chunk in engine.stream(cfg, MESSAGES)] == ['ok']
        assert budget.attempts == 5
    assert call.await_count == 4


@pytest.mark.parametrize('attempt_limit', [0, 3])
async def test_timeout_cancels_provider_and_caps_total_budget(monkeypatch, attempt_limit):
    closed=[]
    class Slow:
        async def complete(self,*args,**kwargs):
            try:await asyncio.sleep(1)
            finally:closed.append(True)
    monkeypatch.setattr(engine,'build_provider',lambda *_:Slow())
    cfg=config(LLM_MAX_ATTEMPTS=attempt_limit,LLM_REQUEST_BUDGET_SECONDS=.04,LLM_ATTEMPT_TIMEOUT_SECONDS=1,LLM_RETRIES_PER_MODEL=2)
    before=time.monotonic()
    assert await engine.complete(cfg,MESSAGES) is None
    assert time.monotonic()-before<.5 and closed


async def test_sensitive_data_is_blocked_before_any_provider_call(monkeypatch,caplog):
    call=AsyncMock()
    monkeypatch.setattr(engine,'build_provider',call)
    with caplog.at_level(logging.INFO,logger='chatbot.llm'):
        assert await engine.complete(config(),[{'role':'user','content':'email customer@example.com số tài khoản 123456789'}]) is None
    call.assert_not_called()
    assert 'customer@example.com' not in caplog.text
    assert '123456789' not in caplog.text
    assert 'privacy_blocked' in caplog.text


async def test_redaction_is_applied_to_primary_and_fallback(monkeypatch):
    seen=[]
    class Fake:
        async def complete(self,target,messages,**kwargs):
            seen.append(messages)
            if target.provider=='openai':raise ProviderError('unavailable',True)
            return Completion('ok')
    monkeypatch.setattr(engine,'build_provider',lambda *_:Fake())
    cfg=config(LLM_SENSITIVE_DATA_POLICY='redact',LLM_APPROVED_FALLBACKS=['anthropic:backup'])
    await engine.complete(cfg,[{'role':'user','content':'Email customer@example.com'}])
    assert len(seen)==2 and all('customer@example.com' not in str(item) for item in seen)


async def test_stream_fallback_only_before_first_token(monkeypatch):
    calls=[]
    class Fake:
        async def stream(self,target,*args,**kwargs):
            calls.append(target.provider)
            if target.provider=='openai':raise ProviderError('rate_limit',True)
            yield StreamChunk(text='hello')
            yield StreamChunk(usage=Usage(4,2),finished=True)
    monkeypatch.setattr(engine,'build_provider',lambda *_:Fake())
    output=[chunk async for chunk in engine.stream(config(LLM_APPROVED_FALLBACKS=['anthropic:backup']),MESSAGES)]
    assert output==['hello'] and calls==['openai','anthropic']


async def test_partial_stream_is_closed_and_never_replayed(monkeypatch):
    calls=[];closed=[]
    class Fake:
        async def stream(self,target,*args,**kwargs):
            calls.append(target.provider)
            try:
                yield StreamChunk(text='partial')
                raise ProviderError('connection',True)
            finally:closed.append(True)
    monkeypatch.setattr(engine,'build_provider',lambda *_:Fake())
    with pytest.raises(PartialStreamError):
        async for _ in engine.stream(config(LLM_APPROVED_FALLBACKS=['anthropic:backup']),MESSAGES):pass
    assert calls==['openai'] and closed


async def test_stream_ttft_timeout_and_cancellation_close_source(monkeypatch):
    closed=[]
    class Fake:
        async def stream(self,*args,**kwargs):
            try:
                await asyncio.sleep(1)
                yield StreamChunk(text='late')
            finally:closed.append(True)
    monkeypatch.setattr(engine,'build_provider',lambda *_:Fake())
    cfg=config(LLM_TTFT_TIMEOUT_SECONDS=.02)
    assert [x async for x in engine.stream(cfg,MESSAGES)]==[]
    assert closed
    iterator=engine.stream(config(),MESSAGES)
    task=asyncio.create_task(iterator.__anext__())
    await asyncio.sleep(.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):await task
    assert len(closed)==2


async def test_openai_contract_includes_usage_and_tool_schema():
    async def handler(request):
        body=json.loads(request.content)
        assert body['model']=='fast-test' and body['max_completion_tokens']==50
        assert request.headers['authorization']=='Bearer test-key'
        return httpx.Response(200,json={'choices':[{'message':{'content':'hello'}}],'usage':{'prompt_tokens':8,'completion_tokens':3}})
    provider=OpenAIProvider(config(),httpx.MockTransport(handler))
    result=await provider.complete(ModelTarget('openai','fast-test'),MESSAGES,temperature=.4,max_tokens=50)
    assert result.text=='hello' and result.usage==Usage(8,3)


async def test_anthropic_sse_cumulative_usage_is_not_added_twice():
    events=[{'type':'message_start','message':{'usage':{'input_tokens':10,'output_tokens':1}}},
            {'type':'content_block_delta','delta':{'type':'text_delta','text':'hello'}},
            {'type':'message_delta','usage':{'output_tokens':4}},
            {'type':'message_delta','usage':{'output_tokens':7}}, {'type':'message_stop'}]
    async def handler(request):
        return httpx.Response(200,text=''.join('data: '+json.dumps(event)+'\n\n' for event in events))
    chunks=[item async for item in AnthropicProvider(config(),httpx.MockTransport(handler)).stream(ModelTarget('anthropic','test'),MESSAGES,temperature=.4,max_tokens=50)]
    assert chunks[-1].usage==Usage(10,7) and chunks[-1].finished


async def test_openai_sse_final_usage_and_terminal_marker():
    events=[{'choices':[{'delta':{'content':'hello'}}]}, {'choices':[],'usage':{'prompt_tokens':12,'completion_tokens':4}}]
    async def handler(request):
        assert json.loads(request.content)['stream_options']['include_usage']
        return httpx.Response(200,text=''.join('data: '+json.dumps(event)+'\n\n' for event in events)+'data: [DONE]\n\n')
    chunks=[item async for item in OpenAIProvider(config(),httpx.MockTransport(handler)).stream(ModelTarget('openai','test'),MESSAGES,temperature=.4,max_tokens=50)]
    assert chunks[1].usage==Usage(12,4) and chunks[-1].finished


def test_telemetry_records_usage_without_prompt(caplog):
    with caplog.at_level(logging.INFO,logger='chatbot.llm'):
        llm_metrics.record(config(),ModelTarget('openai','fast-test'),'generation','success',.2,.05,Usage(5,3))
    record=json.loads(caplog.records[-1].message)
    assert record['input_tokens']==5 and record['output_tokens']==3
    assert record['estimated_cost_usd'] is None
    assert not {'messages','api_key','content','prompt'} & record.keys()


def test_otel_span_contains_provider_metrics_without_content(monkeypatch):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry import trace
    provider=TracerProvider();exporter=InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace,'get_tracer',lambda *_:provider.get_tracer('test'))
    with llm_metrics.span('llm.test',{'gen_ai.request.model':'test-model'}):pass
    assert exporter.get_finished_spans()[0].attributes['gen_ai.request.model']=='test-model'
    provider.shutdown()


async def test_anthropic_tool_call_maps_schema_and_usage():
    tools=[{'type':'function','function':{'name':'search_products','description':'search','parameters':{'type':'object','properties':{'query':{'type':'string'}}}}}]
    async def handler(request):
        body=json.loads(request.content)
        assert body['system']=='instructions'
        assert body['tools'][0]['input_schema']==tools[0]['function']['parameters']
        return httpx.Response(200,json={'content':[{'type':'tool_use','name':'search_products','input':{'query':'áo'}}],
                                      'usage':{'input_tokens':15,'output_tokens':6}})
    result=await AnthropicProvider(config(),httpx.MockTransport(handler)).complete(ModelTarget('anthropic','test'),
        [{'role':'system','content':'instructions'},*MESSAGES],temperature=0,max_tokens=150,tools=tools)
    assert result.tool_call==('search_products',{'query':'áo'}) and result.usage==Usage(15,6)


async def test_openai_tool_call_decodes_only_object_arguments():
    async def handler(request):
        return httpx.Response(200,json={'choices':[{'message':{'content':None,'tool_calls':[{'function':{'name':'search_products','arguments':'{"query":"áo"}'}}]}}]})
    result=await OpenAIProvider(config(),httpx.MockTransport(handler)).complete(ModelTarget('openai','test'),MESSAGES,temperature=0,max_tokens=150)
    assert result.tool_call==('search_products',{'query':'áo'})


async def test_model_cannot_select_a_write_tool_outside_whitelist(monkeypatch):
    from app.services import llm_client
    monkeypatch.setattr(engine,'complete',AsyncMock(return_value=Completion(tool_call=('cancel_order',{'order_code':'ORD-12AB34CD'}))))
    selected=await llm_client.select_tool('instructions','help',[{'function':{'name':'search_products'}}])
    assert selected is None
