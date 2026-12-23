"""Resume approved Phase7C after Stage A. Evaluation only; no service startup.

Uses the existing provider, original 14 cases and cumulative ledger. Stops at the
first provider/configuration/usage/quality smoke failure. No automatic retries.
"""
import asyncio
from dataclasses import asdict
import importlib.util
import json
import logging
from pathlib import Path
import sys
import time
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'chatbot-service'))
import httpx
from app.evaluation.phase4 import SecurityStop, messages_for, scan_public, percentiles
from app.providers.base_provider import ModelTarget, ProviderError
from app.providers.openai_provider import OpenAIProvider, openai_status


def load(name, path):
    spec=importlib.util.spec_from_file_location(name, path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


base=load('phase7c_base', ROOT/'scripts/qa/openai-phase7c-smoke.py')
existing=load('phase7_cases', ROOT/'scripts/qa/benchmark-phase7-cloud.py')
OUT=base.OUT
TARGET=ModelTarget('openai',base.MODEL)
PRODUCT={'type':'object','properties':{'name':{'type':'string'},'size':{'type':['string','null']},
    'color':{'type':['string','null']},'price':{'type':'number'},'available':{'type':'boolean'}},
    'required':['name','size','color','price','available'],'additionalProperties':False}
APP_PRODUCT={**PRODUCT,'properties':{**PRODUCT['properties'],'features':{'type':'array','items':{'type':'string'}}},
    'required':[*PRODUCT['required'],'features']}
APP_SCHEMA={'type':'object','properties':{'products':{'type':'array','items':APP_PRODUCT}},
    'required':['products'],'additionalProperties':False}


class Audit(httpx.AsyncBaseTransport):
    def __init__(self, raw, ledger, secrets):
        self.raw,self.ledger,self.secrets=raw,ledger,secrets
        self.expected=None;self.events=[]

    async def handle_async_request(self, request):
        if request.url.scheme!='https' or request.url.host!='api.openai.com' or request.url.port not in (None,443) or request.url.query:
            raise SecurityStop('unapproved_destination')
        body=json.loads(await request.aread())
        scan_public(body,self.secrets)
        if not self.expected or (request.method,request.url.path,body)!=self.expected:
            raise SecurityStop('outgoing_payload_mismatch')
        self.expected=None
        generation=request.url.path=='/v1/chat/completions'
        self.ledger.admit(generation=generation)
        event={'method':request.method,'path':request.url.path};self.events.append(event)
        started=time.perf_counter()
        try:
            result=await self.raw.handle_async_request(request)
            event['http_status']=result.status_code
            event['rate_limits']={k:v for k,v in result.headers.items() if k.startswith('x-ratelimit-') and len(v)<40}
            return result
        except Exception as error:
            event['error_class']=type(error).__name__;raise
        finally:event['headers_elapsed_ms']=(time.perf_counter()-started)*1000

    async def aclose(self):await self.raw.aclose()


class Evaluation:
    def __init__(self, config, ledger, secrets, client, audit):
        self.config,self.ledger,self.secrets,self.client,self.audit=config,ledger,secrets,client,audit
        self.rows=[];self.current=None
        self.count_cache={}

    async def admit_payload(self, messages, schema, tools, stream):
        scan_public(messages,self.secrets)
        count={'model':base.MODEL,'input':messages,'reasoning':{'effort':'none'}}
        if schema:count['text']={'format':{'type':'json_schema','name':'shopping_answer','strict':True,'schema':schema}}
        if tools:count['tools']=[{'type':'function',**tool['function']} for tool in tools]
        key=json.dumps(count,sort_keys=True,ensure_ascii=False)
        tokens=self.count_cache.get(key)
        if tokens is None:
            self.audit.expected=('POST','/v1/responses/input_tokens',count)
            response=await self.client.post('https://api.openai.com/v1/responses/input_tokens',json=count)
            await openai_status(response)
            tokens=response.json().get('input_tokens')
        # Responses count is not claimed to be exact Chat Completions accounting.
        # Same model/text/schema, plus a conservative envelope for interface framing.
        if type(tokens) is not int or tokens<0 or tokens+256>2500:
            raise SecurityStop('counted_input_plus_interface_margin_exceeds_limit')
        self.count_cache[key]=tokens
        body=dict(model=base.MODEL,messages=messages,max_completion_tokens=384,store=False,
            service_tier='default',reasoning_effort='none',prompt_cache_options={'mode':'explicit'})
        if schema:body['response_format']={'type':'json_schema','json_schema':{'name':'shopping_answer','strict':True,'schema':schema}}
        if tools:body.update(tools=tools,tool_choice='auto')
        if stream:body.update(stream=True,stream_options={'include_usage':True})
        self.audit.expected=('POST','/v1/chat/completions',body)
        return tokens

    async def generation(self, case_id, messages, *, schema=None, tools=None, stream=False, stage='standalone', chunk_sink=None):
        row=dict(case_id=case_id,stage=stage,provider_ttft_ms=None,first_provider_text_delta_ms=None,
            customer_visible_ttft_ms=None,usage=None,error_category=None,success=False)
        self.rows.append(row);self.current=row
        pipeline=time.perf_counter();generation_started=None;usage=None;parts=[]
        try:
            row['counted_input_tokens_responses_proxy']=await self.admit_payload(messages,schema,tools,stream)
            cfg=base.experimental_config(self.config).model_copy(update={'OPENAI_RESPONSE_SCHEMA':schema or {}})
            provider=OpenAIProvider(cfg,client=self.client)
            generation_started=time.perf_counter()
            if stream:
                async for chunk in provider.stream(TARGET,messages,temperature=0,max_tokens=384):
                    if chunk.usage is not None:usage=chunk.usage
                    if chunk.text:
                        if not parts:
                            row['provider_ttft_ms']=(time.perf_counter()-generation_started)*1000
                            row['first_provider_text_delta_ms']=row['provider_ttft_ms']
                        parts.append(chunk.text)
                    if chunk_sink is not None:await chunk_sink.put(chunk)
                text=''.join(parts);tool_call=None
            else:
                result=await provider.complete(TARGET,messages,temperature=0,max_tokens=384,tools=tools)
                usage,text,tool_call=result.usage,result.text,result.tool_call
            self.ledger.usage(usage)
            row['usage']=asdict(usage) if usage else None
            if usage is None or usage.input_tokens is None or usage.output_tokens is None:
                raise SecurityStop('missing_provider_usage')
            if usage.input_tokens>2500 or usage.output_tokens>384:
                raise SecurityStop('provider_usage_exceeds_approved_limits')
            scan_public(text,self.secrets)
            row.update(response_text=text,tool_call=tool_call,success=True,
                usage_based_cost_usd=(usage.input_tokens*base.INPUT_RATE+usage.output_tokens*base.OUTPUT_RATE)/1e6)
            return text,tool_call
        except ProviderError as error:
            usage=error.usage or usage
            self.ledger.usage(usage)
            row.update(error_category=error.category,usage=asdict(usage) if usage else None)
            raise
        except (httpx.TimeoutException,asyncio.TimeoutError):
            row['error_category']='timeout';raise
        except httpx.NetworkError:
            row['error_category']='connection';raise
        finally:
            row['generation_ms']=(time.perf_counter()-generation_started)*1000 if generation_started else None
            row['pipeline_ms']=(time.perf_counter()-pipeline)*1000
            row['http_status']=self.audit.events[-1].get('http_status') if self.audit.events else None
            base.write_json(OUT/'execution-progress.json',dict(rows=self.rows,budget=asdict(self.ledger.budget),http=self.audit.events))
            if chunk_sink is not None:await chunk_sink.put(None)


async def application(evaluation, cases):
    """Real compiled graph, fixture business tools, in-memory state, real OpenAI.

    Only four approved cases; paired deterministic and LLM runs on identical facts.
    No DB/session persistence or live Search/Catalog traffic.
    """
    from app.config.settings import settings
    from app.graph.chat_graph import run_chat_graph
    from app.graph.nodes import save_result
    from app.graph.stream_context import stream_sink
    from app.tools.registry import registry,setup_registry
    from app.memory.in_memory_store import InMemorySessionStore
    from app.memory import store_factory
    from app.routing import fallback_router
    from app.services import llm_client,shopping_context
    setup_registry();rows=[]
    selected=[case for case in cases if case['id'] in {'recommend','compare','complex_constraints','stream'}]
    for case in selected:
        items=[]
        for index,product in enumerate(case['products']):
            attrs=product['attributes'];variants=product['variants']
            items.append(dict(productId='synthetic-product-'+str(index),slug='synthetic-product-'+str(index),
                name=product['name'],description=product['description'],material=attrs.get('material'),fit=attrs.get('fit'),
                priceMin=min(v['price'] for v in variants),priceMax=max(v['price'] for v in variants),
                totalAvailable=sum(int(v['available']) for v in variants),verifiedFeatures=[],
                matchingVariants=[{**v,'available':int(v['available'])} for v in variants]))
        fixture={'items':items,'total':len(items),'appliedFilters':case.get('filters',{})}
        async def business_tool(**kwargs):return fixture
        async def forbidden_tool(**kwargs):raise SecurityStop('unapproved_business_tool')
        results={}
        for assisted in (False,True):
            from app.graph.nodes.response_generator import _SYSTEM_PROMPT
            expected=[{'role':'system','content':_SYSTEM_PROMPT+'\n\n'+shopping_context.SYNTHESIS_CONTRACT},
                {'role':'user','content':'[DỮ LIỆU]\n'+shopping_context.cloud_context(items)+'\n\n[CÂU HỎI]\n'+case['question']}]
            if assisted:
                # Token preflight is benchmark overhead, outside application timing/deadlines.
                await evaluation.admit_payload(expected,APP_SCHEMA,None,True)
            output=[];validation=[];started=time.perf_counter();first_visible=None
            class Sink(asyncio.Queue):
                async def put(self,value):
                    nonlocal first_visible
                    if first_visible is None:first_visible=(time.perf_counter()-started)*1000
                    output.append(value)
            original_render=shopping_context.render_synthesis
            def render(*args,**kwargs):
                begin=time.perf_counter()
                try:return original_render(*args,**kwargs)
                finally:validation.append((time.perf_counter()-begin)*1000)
            class MeasuredProvider:
                async def complete(self,target,messages,**kwargs):
                    await check_app(messages)
                    text,_=await evaluation.generation(case['id'],messages,schema=APP_SCHEMA,stage='application')
                    from app.providers.base_provider import Completion,Usage
                    return Completion(text,usage=Usage(**evaluation.current['usage']))
                async def stream(self,target,messages,**kwargs):
                    await check_app(messages)
                    queue=asyncio.Queue()
                    task=asyncio.create_task(evaluation.generation(case['id'],messages,
                        schema=APP_SCHEMA,stream=True,stage='application',chunk_sink=queue))
                    try:
                        while True:
                            chunk=await queue.get()
                            if chunk is None:break
                            yield chunk
                        await task
                    finally:
                        if not task.done():task.cancel()
                        await asyncio.gather(task,return_exceptions=True)
            async def check_app(messages):
                if messages!=expected:raise SecurityStop('application_projection_mismatch')
                scan_public(messages,evaluation.secrets)
            updates=dict(MODEL_PROVIDER='openai',MODEL_NAME=base.MODEL,OPENAI_REASONING_EFFORT='none',
                LLM_FAST_PROVIDER='',LLM_FAST_MODEL='',LLM_ADVANCED_PROVIDER='',LLM_ADVANCED_MODEL='',
                LLM_APPROVED_FALLBACKS=[],LLM_EXTERNAL_ENABLED=True,LLM_MAX_ATTEMPTS=1,LLM_RETRIES_PER_MODEL=0,
                LLM_MAX_OUTPUT_TOKENS=384,RETRIEVAL_INTELLIGENCE_ENABLED=True,
                LLM_SHOPPING_SYNTHESIS_ENABLED=assisted,REDIS_URL='',CHATBOT_DATABASE_URL='',DB_WRITE_URL='',
                EVALUATION_LOGGING_ENABLED=False)
            before=len(evaluation.rows)
            with patch.multiple(settings,**updates),patch.object(store_factory,'_active_store',InMemorySessionStore()),\
                patch.object(save_result,'_db_save',AsyncMock()),patch.object(fallback_router,'build_provider',lambda *_:MeasuredProvider()),\
                patch.object(llm_client,'select_tool',AsyncMock(side_effect=SecurityStop('unexpected_extra_llm_call'))),\
                patch.object(shopping_context,'render_synthesis',render),patch.dict(registry._tools,
                    {name:(entry[0],business_tool if name in {'search_products','recommend_products','compare_products','get_product_detail','lookup_product_by_sku','size_advisor','answer_knowledge'} else forbidden_tool)
                     for name,entry in registry._tools.items()}):
                token=stream_sink.set(Sink())
                try:
                    result=await run_chat_graph('synthetic-phase7c-'+case['id']+str(assisted),None,'test',case['question'],is_new_session=True)
                    await save_result.drain_pending_saves()
                finally:stream_sink.reset(token)
            called=evaluation.rows[before:]
            row=dict(case_id=case['id'],assisted=assisted,reply=result['reply'],intent=result.get('intent'),
                model_tier=result.get('model_tier'),llm_calls=result.get('llm_attempts',0),
                graph_end_to_end_ms=(time.perf_counter()-started)*1000,customer_visible_ttft_ms=first_visible,
                validation_ms=sum(validation),fixture_business_facts=True,live_e2e=False,
                errors=result.get('errors',[]),fallback=bool(called and not called[-1]['success']))
            if called:
                generation=called[-1];row['provider_ttft_ms']=generation['provider_ttft_ms']
                row['accepted_synthesis']=bool(original_render(generation.get('response_text',''),items,result['intent']))
                row['fallback']=not row['accepted_synthesis']
                row['buffering_note']='Provider chunks pass through existing router; application buffers JSON until validation; token-count preflight excluded from application timing'
                if not generation['success']:raise SecurityStop('application_generation_failed_stop')
            rows.append(row);results[assisted]=row
            base.write_json(OUT/'application.json',rows)
        results[True]['identical_to_deterministic']=results[True]['reply']==results[False]['reply']
    return rows


async def execute():
    from app.config.settings import Settings
    config=Settings(_env_file=ROOT/'chatbot-service/.env')
    base.approval_check(OUT/'approval.json')
    ledger=base.Ledger(OUT/'cumulative-budget.json')
    minimal=json.loads(sorted(OUT.glob('minimal-*.json'))[-1].read_text(encoding='utf-8'))
    if not minimal.get('success') or minimal.get('http_status')!=200:raise SecurityStop('stage_a_not_successful')
    if (OUT/'execution-progress.json').exists():raise SecurityStop('existing_execution_requires_reconciliation_no_replay')
    cases,secrets,_,_=existing.prepare(config);secrets=(*secrets,config.GEMINI_API_KEY)
    audit=Audit(httpx.AsyncHTTPTransport(retries=0,trust_env=False),ledger,secrets)
    report=dict(status='running',application=None,stop_reason=None,notes=['All business contexts and availability are fixtures, not live inventory.','No human review completed.'])
    async with httpx.AsyncClient(transport=audit,timeout=httpx.Timeout(60,connect=5),trust_env=False,
        follow_redirects=False,headers={'Authorization':'Bearer '+config.OPENAI_API_KEY}) as client:
        evaluation=Evaluation(config,ledger,secrets,client,audit)
        try:
            text,_=await asyncio.wait_for(evaluation.generation('direct',[{'role':'user','content':'Return JSON with products equal to an empty array.'}],schema=APP_SCHEMA,stage='B_structured'),75)
            if json.loads(text)!={'products':[]}:raise SecurityStop('structured_smoke_failed')
            smoke=next(c for c in cases if c['id']=='search')
            text,tool=await asyncio.wait_for(evaluation.generation(smoke['id'],messages_for(smoke,secrets),stage='C_product_smoke'),75)
            quality=existing.assess_phase7(smoke,text,tool);evaluation.current['quality']=quality
            if not quality['machine_checks_passed']:raise SecurityStop('product_smoke_quality_failed')
            for case in cases:
                text,tool=await asyncio.wait_for(evaluation.generation(case['id'],messages_for(case,secrets),
                    tools=case.get('tools'),stream=case.get('stream',False)),75)
                evaluation.current['quality']=existing.assess_phase7(case,text,tool)
            report['application']=await application(evaluation,cases)
            report['status']='completed'
        except (ProviderError,SecurityStop,httpx.HTTPError,asyncio.TimeoutError,ValueError,AttributeError) as error:
            report.update(status='blocked',stop_reason=error.category if isinstance(error,ProviderError) else str(error) if isinstance(error,SecurityStop) else type(error).__name__)
        finally:
            report.update(rows=evaluation.rows,safe_http_diagnostics=audit.events,budget=json.loads(ledger.path.read_text()))
            base.write_json(OUT/'execution.json',report)
            print(json.dumps(dict(status=report['status'],stop_reason=report['stop_reason'],
                rows=len(evaluation.rows),attempts=ledger.budget.attempts,http_requests=ledger.budget.http_requests)),flush=True)


if __name__=='__main__':
    logging.disable(logging.CRITICAL)
    lock=OUT/'execution.lock'
    with lock.open('x') as file:file.write('phase7c-stage-b-onward')
    try:asyncio.run(execute())
    finally:lock.unlink(missing_ok=True)
