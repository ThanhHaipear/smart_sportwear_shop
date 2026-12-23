"""Simulated transport tests only. No Anthropic calls or cloud performance claims."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.config.settings import Settings
from app.evaluation.phase4 import SpendBudget

spec=importlib.util.spec_from_file_location('anthropic_phase4',Path(__file__).parents[3]/'scripts/qa/benchmark-anthropic-phase4.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def setup():
    config=Settings(_env_file=None,MODEL_PROVIDER='anthropic',MODEL_NAME='claude-unit-test',
                    ANTHROPIC_API_KEY='unit-test-credential',OPENAI_API_KEY='',JWT_ACCESS_SECRET='',
                    LLM_APPROVED_FALLBACKS=['openai:forbidden'],LLM_RETRY_BACKOFF_SECONDS=0,
                    LLM_FAST_PROVIDER='',LLM_FAST_MODEL='',
                    LLM_ALLOWED_PROVIDERS=['anthropic'])  # Historical MockTransport benchmark only.
    corpus=Path(__file__).parents[3]/'services/search-service/evaluation/phase3/corpus.json'
    budget=SpendBudget()
    cases,secrets,report=module.prepare(corpus,config,budget)
    args=SimpleNamespace(input_usd_per_million=3,output_usd_per_million=15,pricing_source='https://platform.claude.com/docs/en/about-claude/pricing')
    return config,budget,cases,secrets,report,args


def transport(events,wrong_price=False):
    def handler(request):
        assert request.url.host=='api.anthropic.com'
        assert request.headers['x-api-key']=='unit-test-credential'
        events.append(request.url.path)
        if request.method=='GET':return httpx.Response(200,json={'id':'claude-unit-test'})
        body=json.loads(request.content)
        assert 'unit-test-credential' not in request.content.decode()
        if request.url.path.endswith('count_tokens'):return httpx.Response(200,json={'input_tokens':100})
        context=json.loads(body['messages'][-1]['content'])
        if body.get('tools'):
            blocks=[{'type':'tool_use','id':'synthetic-tool-call','name':'search_products','input':{'query':'Tìm áo Aero Navy'}}]
        else:
            products=[]
            for p in context['products']:
                variants=p['variants']
                chosen=next((v for v in variants if v['size']==context.get('filters',{}).get('size')),variants[0])
                products.append({'name':p['name'],**chosen})
            if wrong_price and products:products[0]['price']=1
            answer=json.dumps({'answer':'Thông tin giả lập.','products':products,
                               'no_results':not context['products'] and context['question']!='Xin chào',
                               'needs_size_chart':'70kg' in context['question']},ensure_ascii=False)
            blocks=[{'type':'text','text':answer}]
        if body.get('stream'):
            values=[{'type':'message_start','message':{'usage':{'input_tokens':100}}},
                    {'type':'content_block_delta','delta':{'type':'text_delta','text':blocks[0]['text']}},
                    {'type':'message_delta','usage':{'output_tokens':20}},{'type':'message_stop'}]
            return httpx.Response(200,content=''.join('data: '+json.dumps(v)+'\n\n' for v in values),headers={'content-type':'text/event-stream'})
        return httpx.Response(200,json={'content':blocks,'usage':{'input_tokens':100,'output_tokens':20}})
    return httpx.MockTransport(handler)


async def test_mock_transport_covers_usage_streaming_and_provider_lock(monkeypatch):
    config,budget,cases,secrets,report,args=setup();events=[]
    mock=transport(events)
    monkeypatch.setattr(httpx,'AsyncHTTPTransport',lambda **kw:mock)
    await module.cloud_run(args,cases,secrets,report,budget,config)
    assert report['status']=='evaluated_cloud'
    assert report['inference_requests']==21 and len(report['runs'])==21
    assert report['network_requests']==43==len(events)
    assert report['cloud_measurements']['usage_complete']
    assert report['cloud_measurements']['input_tokens_known']==2100
    streams=[r for r in report['runs'] if r['case']=='stream']
    assert len(streams)==2 and all(r['provider_ttft_ms'] is not None and r['output_tokens']==20 for r in streams)
    assert all(r['quality']['machine_checks_passed'] for r in report['runs'])
    assert 'unit-test-credential' not in json.dumps(report)


async def test_mock_smoke_failure_prevents_concurrency_escalation(monkeypatch):
    config,budget,cases,secrets,report,args=setup();events=[]
    mock=transport(events,wrong_price=True)
    monkeypatch.setattr(httpx,'AsyncHTTPTransport',lambda **kw:mock)
    await module.cloud_run(args,cases,secrets,report,budget,config)
    assert report['status']=='stopped_smoke'
    assert report['inference_requests']==1 and len(events)==3


async def test_mock_quality_failure_after_smoke_prevents_concurrency_two(monkeypatch):
    config,budget,cases,secrets,report,args=setup();events=[];normal=transport(events);inferences=0
    async def handler(request):
        nonlocal inferences
        response=await normal.handle_async_request(request)
        if request.url.path=='/v1/messages':
            inferences+=1
            if inferences==3:
                body=response.json();answer=json.loads(body['content'][0]['text'])
                answer['products'][0]['price']=1
                body['content'][0]['text']=json.dumps(answer,ensure_ascii=False)
                return httpx.Response(200,json=body)
        return response
    mock=httpx.MockTransport(handler)
    monkeypatch.setattr(httpx,'AsyncHTTPTransport',lambda **kw:mock)
    await module.cloud_run(args,cases,secrets,report,budget,config)
    assert report['status']=='stopped_unstable'
    assert not any(row['concurrency']==2 for row in report['runs'])


async def test_missing_key_or_pricing_never_creates_transport(monkeypatch):
    config,budget,cases,secrets,report,args=setup()
    monkeypatch.setattr(httpx,'AsyncHTTPTransport',lambda **kw:pytest.fail('network transport must not be created'))
    report['credential_present']=False
    await module.cloud_run(args,cases,secrets,report,budget,config)
    assert report['status']=='blocked_missing_key' and report['network_requests']==0
    args.input_usd_per_million=None
    await module.cloud_run(args,cases,secrets,report,budget,config)
    assert report['status']=='blocked_pricing'


@pytest.mark.parametrize('failure,expected_attempts',[(401,1),(503,2),(429,2),('timeout',2)])
async def test_simulated_provider_failure_stays_within_retry_budget(monkeypatch,failure,expected_attempts):
    config,budget,cases,secrets,report,args=setup();events=[]
    normal=transport(events)
    async def handler(request):
        if request.url.path=='/v1/messages':
            if failure=='timeout':raise httpx.ReadTimeout('simulated timeout')
            return httpx.Response(failure,json={'error':{'message':'must not be logged'}})
        return await normal.handle_async_request(request)
    mock=httpx.MockTransport(handler)
    monkeypatch.setattr(httpx,'AsyncHTTPTransport',lambda **kw:mock)
    await module.cloud_run(args,cases,secrets,report,budget,config)
    assert report['status']=='stopped_smoke'
    assert report['inference_requests']==expected_attempts
    assert report['cloud_measurements']['estimated_cost_usd_known_usage'] is None
    assert report['cloud_measurements']['cost_ceiling_reserved_usd']>0
    assert not report['cloud_measurements']['usage_complete']
    assert 'must not be logged' not in json.dumps(report)


async def test_mutated_adapter_payload_is_blocked_before_inference(monkeypatch):
    from app.providers.anthropic_provider import AnthropicProvider
    config,budget,cases,secrets,report,args=setup();events=[]
    mock=transport(events)
    monkeypatch.setattr(httpx,'AsyncHTTPTransport',lambda **kw:mock)
    original=AnthropicProvider._body
    def altered(self,*a,**kw):
        body=original(self,*a,**kw);body['messages'][0]['content']='unapproved replacement'
        return body
    monkeypatch.setattr(AnthropicProvider,'_body',altered)
    await module.cloud_run(args,cases,secrets,report,budget,config)
    assert report['inference_requests']==0
    assert report['security_stops']==['payload_differs_from_approved_fixture','stop_after_unsuccessful_completion']
    assert events==['/v1/models/claude-unit-test']


async def test_simulated_partial_stream_stops_without_retry_or_escalation(monkeypatch):
    config,budget,cases,secrets,report,args=setup();events=[]
    normal=transport(events)
    async def handler(request):
        if request.url.path=='/v1/messages' and json.loads(request.content).get('stream'):
            events.append(request.url.path)
            values=[{'type':'message_start','message':{'usage':{'input_tokens':100}}},
                    {'type':'content_block_delta','delta':{'type':'text_delta','text':'partial'}},
                    {'type':'error','error':{'message':'do not log this'}}]
            return httpx.Response(200,content=''.join('data: '+json.dumps(v)+'\n\n' for v in values))
        return await normal.handle_async_request(request)
    mock=httpx.MockTransport(handler)
    monkeypatch.setattr(httpx,'AsyncHTTPTransport',lambda **kw:mock)
    await module.cloud_run(args,cases,secrets,report,budget,config)
    assert report['status']=='stopped_unstable'
    streams=[r for r in report['runs'] if r['case']=='stream']
    assert len(streams)==1 and streams[0]['llm_calls']==1 and streams[0]['answer']==''
    assert not any(r['concurrency']==2 for r in report['runs'])
    assert not report['cloud_measurements']['usage_complete']
    assert 'do not log this' not in json.dumps(report)
