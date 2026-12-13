"""Interleaved repeated fixture verification; live execution deliberately gated."""
import argparse,asyncio,collections,contextvars,hashlib,importlib.util,json,logging,os,sys,time
from pathlib import Path
from unittest.mock import AsyncMock,patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'chatbot-service'))
os.environ['LLM_EXTERNAL_ENABLED']='false'
import httpx,psutil
from app.evaluation.phase4 import percentiles
from app.evaluation.phase6 import FixtureBackend,task_judgment


async def run(args):
    from app.config.settings import settings
    settings.LLM_EXTERNAL_ENABLED=False
    out=args.output;out.parent.mkdir(parents=True,exist_ok=True)
    if args.mode=='live':
        result={'status':'blocked_user_deferred_resource_constrained','reason':'User selected fixture completion, no live load or canary activation.',
                'live_requests':0,'available_ram_gib':psutil.virtual_memory().available/2**30}
        out.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result));return
    if psutil.virtual_memory().available<.25*2**30:
        result={'status':'blocked_fixture_resources','required_free_gib':.25,'available_gib':psutil.virtual_memory().available/2**30}
        out.write_text(json.dumps(result),encoding='utf-8');print(json.dumps(result));return
    docs=json.loads((ROOT/'services/search-service/evaluation/phase3/corpus.json').read_text(encoding='utf-8'))
    cases=[]
    for name in ('development.json','held-out.json'):
        cases.extend(json.loads((ROOT/'services/search-service/evaluation/phase6'/name).read_text(encoding='utf-8'))['cases'])
    spec=importlib.util.spec_from_file_location('search_words',ROOT/'services/search-service/app/services/query_terms.py')
    words=importlib.util.module_from_spec(spec);spec.loader.exec_module(words)
    backend=FixtureBackend(docs,words.keyword_query)
    from app.graph.chat_graph import run_chat_graph
    from app.graph.nodes import save_result
    from app.tools.registry import setup_registry,registry
    from app.memory.store_factory import init_store
    from app.memory import session_store
    from app.api.chat import apply_turn_session_updates
    from app.clients.retrieval_http import close_clients
    from app.clients import retrieval_http
    await init_store(redis_url='',ttl=3600);setup_registry()
    registry._tools={k:v for k,v in registry._tools.items() if k in {'search_products','recommend_products','compare_products','get_product_detail','size_advisor','lookup_product_by_sku'}}
    clients={};requests=contextvars.ContextVar('phase6_fixture_requests',default=None)
    original_send=httpx.AsyncClient.send
    async def send(client,request,**kw):
        started=time.perf_counter()
        try:return await original_send(client,request,**kw)
        finally:
            if requests.get() is not None:requests.get().append({'service':'search' if request.url.port==8090 else 'catalog','ms':(time.perf_counter()-started)*1000})
    def get_client(service):
        if service not in clients:clients[service]=httpx.AsyncClient(transport=backend.transport(),trust_env=False)
        return clients[service]
    import app.clients.catalog_api_client as catalog
    import app.clients.search_api_client as search
    rows=[];stages=[];process=psutil.Process();peak=process.memory_info().rss
    async def one(case,mode,concurrency,round_index,phase):
        nonlocal peak
        log=[];token=requests.set(log);sid='phase6-synthetic-'+os.urandom(8).hex();started=time.perf_counter();profiles=[]
        try:
            turns=case.get('turns') or [case['question']]
            for message in turns:
                context=await session_store.get_context(sid)
                state=await run_chat_graph(sid,None,'benchmark',message,is_new_session=True,session_context=context)
                await apply_turn_session_updates(sid,state['intent'],state,context)
                profiles.append(state.get('retrieval_profile',{}))
            peak=max(peak,process.memory_info().rss)
            return {'id':case['id'],'split':case['split'],'group':case['group'],'mode':mode,'concurrency':concurrency,
                    'round':round_index,'phase':phase,'elapsed_ms':(time.perf_counter()-started)*1000,
                    'llm_calls':state.get('llm_attempts',0),'errors':len(state.get('errors',[])),
                    'http':log,'profiles':profiles,'relevant':case['eligible_relevance'],
                    **task_judgment(case,state,backend.documents)}
        finally:
            requests.reset(token)
            await session_store.save_context(sid,{})
    # Predeclared representative mixed workload, derived from development only.
    workload=[]
    for group in ('identity','constraints','natural','recommendation','comparison','no_result','direct','multi_turn'):
        workload.extend([c for c in cases if c['split']=='development' and c['group']==group][:3])
    logging.disable(logging.CRITICAL)
    try:
        with patch.object(catalog,'get_client',get_client),patch.object(search,'get_client',get_client),patch.object(httpx.AsyncClient,'send',send),patch.object(save_result,'_db_save',new=AsyncMock()):
            for mode in ('baseline','enhanced'):
                settings.RETRIEVAL_INTELLIGENCE_ENABLED=mode=='enhanced'
                rows.append(await one(workload[0],mode,1,-1,'first_graph_process_observation'))
                for case in workload:await one(case,mode,1,-1,'warmup')
            for concurrency in (1,5,10):
                for round_index in range(args.rounds):
                    modes=('baseline','enhanced') if round_index%2==0 else ('enhanced','baseline')
                    for mode in modes:
                        settings.RETRIEVAL_INTELLIGENCE_ENABLED=mode=='enhanced'
                        semaphore=asyncio.Semaphore(concurrency)
                        async def bounded(case):
                            async with semaphore:return await one(case,mode,concurrency,round_index,'warm')
                        cpu=sum(process.cpu_times()[:2]);started=time.perf_counter()
                        part=await asyncio.gather(*(bounded(case) for case in workload))
                        elapsed=time.perf_counter()-started;rows.extend(part)
                        stages.append({'mode':mode,'concurrency':concurrency,'round':round_index,
                          'requests':len(part),'wall_seconds':elapsed,'throughput_requests_s':len(part)/elapsed,
                          'cpu_core_percent':100*(sum(process.cpu_times()[:2])-cpu)/elapsed})
            # Final held-out is read only after the implementation is fixed;
            # all 108 cases are reported, including failures/uncertain labels.
            for mode in ('baseline','enhanced'):
                settings.RETRIEVAL_INTELLIGENCE_ENABLED=mode=='enhanced'
                for case in cases:rows.append(await one(case,mode,1,-1,'quality'))
            await save_result.drain_pending_saves()
    finally:
        for client in clients.values():await client.aclose()
        await close_clients()
    summaries={}
    for mode in ('baseline','enhanced'):
        part=[r for r in rows if r['phase']=='warm' and r['mode']==mode]
        summaries[mode]={str(c):{**percentiles([r['elapsed_ms'] for r in part if r['concurrency']==c]),
          'task_success_rate':sum(r['task_success'] for r in part if r['concurrency']==c)/len([r for r in part if r['concurrency']==c]),
          'successful_task_latency':percentiles([r['elapsed_ms'] for r in part if r['concurrency']==c and r['task_success']])}
          for c in (1,5,10)}
    result={'status':'fixture_only_verified','backend':'Python lexical surrogate and frozen Catalog, not live PostgreSQL/network',
      'live_requests':0,'cloud_calls':sum(r['llm_calls'] for r in rows),'rounds':args.rounds,'workload_cases':len(workload),
      'peak_process_rss_mib':peak/2**20,'summaries':summaries,'stages':stages,'runs':rows,
      'limitations':['Fixture timings measure local Python/Graph/test transport only; no live performance, network wait, DB pool wait or production SLA claim.',
                    'Both configurations share fixed snapshot, timeout settings and identical warmup. AB/BA alternates per repetition.',
                    'First observations share one Python process and do not represent two controlled cold process starts.',
                    'Labels are developer proposals; independent human review and deployment thresholds remain pending.']}
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'status':result['status'],'runs':len(rows),'cloud_calls':result['cloud_calls'],'peak_rss_mib':result['peak_process_rss_mib']}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--mode',choices=['fixture','live'],default='fixture');p.add_argument('--rounds',type=int,default=3)
    args=p.parse_args()
    if not 2<=args.rounds<=5:p.error('--rounds must be 2..5')
    asyncio.run(run(args))
