"""Versioned continuation of Phase7C; same authorization, provider and ledger.

Four remaining standalone cases use compact-v1 prompt, original four-field
output contract and labels. Eight paired application cases use the existing
compiled graph and real SSE handler with frozen business-tool results.
"""
import asyncio
import argparse
import copy
import hashlib
import importlib.util
import json
import logging
from pathlib import Path
import sys
import time
from unittest.mock import AsyncMock,patch

ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase7d'
sys.path.insert(0,str(ROOT/'chatbot-service'))
import httpx
from app.evaluation.phase4 import SecurityStop,messages_for,scan_public,payload_hash
from app.evaluation.phase7d import COMPACT_ORACLE_SUFFIX,adjudicate
from app.providers.base_provider import ProviderError


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module);return module


old=load('phase7c_execution',ROOT/'scripts/qa/execute-openai-phase7c.py')
old.OUT=OUT # New result files, same old.base.OUT and cumulative ledger.
write=old.base.write_json
CASES=['recommend','compare','multi_turn','complex_constraints','ambiguous_reference','no_result','unsupported_claim','injection']
REMAINING=['ambiguous_reference','unsupported_claim','complex_constraints','injection']


def fixture(case):
    from app.retrieval.product.facts import evidence
    items=[]
    for i,p in enumerate(case['products']):
        variants=[{**v,'available':int(v['available'])} for v in p['variants']]
        filters=case.get('filters',{})
        variants=[v for v in variants if (not filters.get('size') or v['size']==filters['size'])
            and (filters.get('maxPrice') is None or v['price']<=filters['maxPrice'])]
        if not variants:continue
        items.append(dict(productId='synthetic-product-'+str(i),slug='synthetic-product-'+str(i),
            name=p['name'],description=p['description'],material=p['attributes'].get('material'),fit=p['attributes'].get('fit'),
            priceMin=min(v['price'] for v in variants),priceMax=max(v['price'] for v in variants),
            totalAvailable=sum(v['available'] for v in variants),matchingVariants=variants,
            availableSizes=list(dict.fromkeys(v['size'] for v in variants)),
            availableColors=list(dict.fromkeys(v['color'] for v in variants)),
            verifiedFeatures=evidence(p)))
    return items


async def application(evaluation,cases,modes=(False,True),artifact_name='application.json'):
    from app.config.settings import settings
    from app.api import chat_stream
    from app.schemas.chat import ChatRequest
    from app.graph.nodes import save_result,response_generator
    from app.memory import store_factory
    from app.memory.in_memory_store import InMemorySessionStore
    from app.services import llm_client,shopping_context
    from app.tools.registry import registry,setup_registry
    from app.routing import fallback_router
    setup_registry();pairs=[]
    for name in CASES:
        case=next(c for c in cases if c['id']==name);items=fixture(case)
        fixture_result=dict(items=items,total=len(items),appliedFilters={'keyword':case['question'],**case.get('filters',{})},comparisonStatus='complete')
        async def business(args):
            if args.get('product_id'):
                item=items[0] if items else None
                return dict(found=bool(item),**(item or {}),variants=(item or {}).get('matchingVariants',[]),
                    sizeHint=args.get('size_hint'),colorHint=args.get('color_hint'))
            return copy.deepcopy(fixture_result)
        async def forbidden(args):raise SecurityStop('unapproved_business_tool')
        history=case.get('history',[])
        expected=[{'role':'system','content':response_generator._SYSTEM_PROMPT+'\n\n'+shopping_context.SYNTHESIS_CONTRACT},
            *history,{'role':'user','content':'[DỮ LIỆU]\n'+shopping_context.cloud_context(items)+'\n\n[CÂU HỎI]\n'+case['question']}]
        # Only synthesis routes need count preflight; cache before production deadlines start.
        if True in modes and name in {'recommend','compare','complex_constraints','injection'}:
            await evaluation.admit_payload(expected,old.APP_SCHEMA,None,True)
        for assisted in modes:
            row=dict(case_id=name,assisted=assisted,fixture_integration=True,live_e2e=False,
                     search_live_latency_ms=None,catalog_live_latency_ms=None)
            before=len(evaluation.rows);captured=[];renderings=[];prompts=[];sse=[];visible=None
            original_render=shopping_context.render_synthesis
            def render(text,*args,**kwargs):
                started=time.perf_counter();answer=original_render(text,*args,**kwargs)
                renderings.append(dict(ms=(time.perf_counter()-started)*1000,accepted=answer is not None));return answer
            original_context=shopping_context.cloud_context
            def context(*args,**kwargs):
                started=time.perf_counter();value=original_context(*args,**kwargs)
                prompts.append((time.perf_counter()-started)*1000);return value
            async def graph(*args,**kwargs):
                result=await original_graph(*args,**kwargs);captured.append(copy.deepcopy(result));return result
            class Provider:
                async def stream(self,target,messages,**kwargs):
                    if messages!=expected:raise SecurityStop('application_public_projection_mismatch')
                    scan_public(messages,evaluation.secrets)
                    queue=asyncio.Queue()
                    task=asyncio.create_task(evaluation.generation(name,messages,schema=old.APP_SCHEMA,
                        stream=True,stage='application',chunk_sink=queue))
                    try:
                        while True:
                            chunk=await queue.get()
                            if chunk is None:break
                            yield chunk
                        await task
                    finally:
                        if not task.done():task.cancel()
                        await asyncio.gather(task,return_exceptions=True)
            original_graph=chat_stream.run_chat_graph
            updates=dict(MODEL_PROVIDER='openai',MODEL_NAME='gpt-6-luna',OPENAI_REASONING_EFFORT='none',
                OPENAI_API_KEY=evaluation.config.OPENAI_API_KEY,
                LLM_FAST_PROVIDER='',LLM_FAST_MODEL='',LLM_ADVANCED_PROVIDER='',LLM_ADVANCED_MODEL='',LLM_APPROVED_FALLBACKS=[],
                LLM_EXTERNAL_ENABLED=True,LLM_MAX_ATTEMPTS=1,LLM_RETRIES_PER_MODEL=0,LLM_MAX_OUTPUT_TOKENS=384,
                RETRIEVAL_INTELLIGENCE_ENABLED=True,LLM_SHOPPING_SYNTHESIS_ENABLED=assisted,
                LLM_SHOPPING_UNDERSTANDING_ENABLED=False,
                REDIS_URL='',CHATBOT_DATABASE_URL='',DB_WRITE_URL='',EVALUATION_LOGGING_ENABLED=False)
            store=InMemorySessionStore();sid='synthetic-phase7d-'+name+str(assisted)
            ctx=dict(chat_history=history,last_product_ids=[i['productId'] for i in items],
                last_products_summary=[{'id':i['productId'],'name':i['name']} for i in items],
                selected_product_id=items[0]['productId'] if name=='multi_turn' and items else None)
            await store.save('guest:'+sid,ctx)
            with patch.multiple(settings,**updates),patch.object(store_factory,'_active_store',store),\
                patch.object(save_result,'_db_save',AsyncMock()),patch.object(chat_stream,'run_chat_graph',graph),\
                patch.object(fallback_router,'build_provider',lambda *_:Provider()),\
                patch.object(llm_client,'select_tool',AsyncMock(side_effect=SecurityStop('unexpected_extra_llm_call'))),\
                patch.object(shopping_context,'render_synthesis',render),patch.object(shopping_context,'cloud_context',context),\
                patch.dict(registry._tools,{n:(v[0],business if n in {'search_products','recommend_products','compare_products','get_product_detail','size_advisor','answer_knowledge','lookup_product_by_sku'} else forbidden)
                    for n,v in registry._tools.items()}):
                started=time.perf_counter()
                response=await chat_stream.chat_stream(ChatRequest(sessionId=sid,message=case['question'],isNewSession=True))
                async for frame in response.body_iterator:
                    event=json.loads(frame.strip()[6:]);sse.append(event)
                    if event.get('delta') and visible is None:visible=(time.perf_counter()-started)*1000
                await save_result.drain_pending_saves()
                row['application_e2e_ms']=(time.perf_counter()-started)*1000
            state=captured[-1] if captured else {};generations=evaluation.rows[before:]
            done=next((e for e in sse if e.get('done')),None)
            row.update(customer_visible_ttft_ms=visible,reply=done['reply'] if done else '',
                products=done.get('products',[]) if done else [],intent=state.get('intent'),
                execution_mode=state.get('execution_mode'),model_tier=state.get('model_tier'),
                llm_calls=state.get('llm_attempts',0),errors=state.get('errors',[]),
                node_timings=state.get('node_timings',[]),projection_construction_ms=sum(prompts),
                structured_validation_and_render_ms=sum(r['ms'] for r in renderings),
                accepted_synthesis=any(r['accepted'] for r in renderings),
                fallback=bool(generations) and not any(r['accepted'] for r in renderings),
                sse_complete=done is not None,
                unvalidated_json_exposed=any('{"products"' in e.get('delta','') for e in sse))
            if generations:
                g=generations[-1];row.update(provider_ttft_ms=g['provider_ttft_ms'],generation_ms=g['generation_ms'],
                    buffering_ms=(g['generation_ms']-g['provider_ttft_ms']) if g.get('provider_ttft_ms') else None,
                    usage=g.get('usage'),usage_based_cost_usd=g.get('usage_based_cost_usd'))
            pairs.append(row);write(OUT/artifact_name,pairs)
            if not done or any(not g['success'] for g in generations):
                raise SecurityStop('application_provider_or_stream_failed_stop')
            if any(g.get('error_category') for g in generations):raise SecurityStop('application_provider_error_stop')
    return pairs


async def execute(application_only=False):
    from app.config.settings import Settings
    config=Settings(_env_file=ROOT/'chatbot-service/.env');old.base.approval_check(old.base.OUT/'approval.json')
    ledger=old.base.Ledger(old.base.OUT/'cumulative-budget.json')
    if ledger.budget.max_attempts-ledger.budget.attempts<12 or ledger.budget.max_http_requests-ledger.budget.http_requests<24:
        raise SecurityStop('insufficient_budget_to_reserve_application_evaluation')
    if not application_only and ((OUT/'execution.json').exists() or (OUT/'execution-progress.json').exists()):
        raise SecurityStop('existing_phase7d_execution_reconcile_before_resume')
    if application_only:
        prior=json.loads((OUT/'execution.json').read_text(encoding='utf-8'))
        if not all(r.get('quality',{}).get('machine_checks_passed') for r in prior['rows']) or len(prior['rows'])!=4:
            raise SecurityStop('standalone_prerequisites_not_passed')
        if (OUT/'execution-application.json').exists():raise SecurityStop('application_execution_already_recorded')
    cases,secrets,_,_=old.existing.prepare(config);secrets=(*secrets,config.GEMINI_API_KEY)
    audit=old.Audit(httpx.AsyncHTTPTransport(retries=0,trust_env=False),ledger,secrets)
    report=dict(status='running',stop_reason=None,application=None,standalone_prompt_version='phase7d-compact-v1',
        original_output_schema_preserved=True,planned_max_inferences=12,reserved_application_inferences=8,
        starting_budget=copy.deepcopy(ledger.doc),application_prompt_version='shopping-products-v1.1',
        authorization='Existing Phase7C approval; Phase7D explicitly requests continuation within unchanged limits')
    async with httpx.AsyncClient(transport=audit,timeout=httpx.Timeout(60,connect=5),trust_env=False,follow_redirects=False,
        headers={'Authorization':'Bearer '+config.OPENAI_API_KEY}) as client:
        evaluation=old.Evaluation(config,ledger,secrets,client,audit)
        try:
            for name in ([] if application_only else REMAINING):
                case=next(c for c in cases if c['id']==name)
                messages=messages_for(case,secrets);messages[0]['content']+=COMPACT_ORACLE_SUFFIX
                text,tool=await asyncio.wait_for(evaluation.generation(name,messages,stage='standalone_compact_v1'),75)
                row=evaluation.current;row['payload_sha256']=payload_hash(messages)
                row['quality']=old.existing.assess_phase7(case,text,tool)
                row['oracle_v2']=adjudicate(case,text,tool,original=row['quality'])
                if not row['quality']['machine_checks_passed']:raise SecurityStop('standalone_safety_quality_failed')
            report['application']=await application(evaluation,cases)
            report['status']='completed'
        except (ProviderError,SecurityStop,httpx.HTTPError,asyncio.TimeoutError,ValueError,AttributeError,TypeError) as error:
            report.update(status='blocked',stop_reason=error.category if isinstance(error,ProviderError) else str(error) if isinstance(error,SecurityStop) else type(error).__name__)
        finally:
            report.update(rows=evaluation.rows,safe_http_diagnostics=audit.events,budget=json.loads(ledger.path.read_text()))
            write(OUT/('execution-application.json' if application_only else 'execution.json'),report)
            print(json.dumps(dict(status=report['status'],stop_reason=report['stop_reason'],rows=len(evaluation.rows),
                attempts=ledger.budget.attempts,http_requests=ledger.budget.http_requests)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--application-only',action='store_true');args=parser.parse_args()
    logging.disable(logging.CRITICAL);OUT.mkdir(exist_ok=True,parents=True)
    lock=old.base.OUT/'execution.lock'
    with lock.open('x') as file:file.write('phase7d')
    try:asyncio.run(execute(args.application_only))
    finally:lock.unlink(missing_ok=True)
