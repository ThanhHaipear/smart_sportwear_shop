"""Read-only Graph before/after benchmark, no external LLM or model loading."""
import argparse,asyncio,contextvars,importlib.util,json,logging,os,sys,time
from pathlib import Path
from unittest.mock import AsyncMock,patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'chatbot-service'))
os.environ['LLM_EXTERNAL_ENABLED']='false'
import httpx,psutil
from app.evaluation.phase4 import percentiles

async def main(args):
    from app.config.settings import settings
    settings.LLM_EXTERNAL_ENABLED=False
    if hasattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED'):settings.RETRIEVAL_INTELLIGENCE_ENABLED=args.enhanced
    from app.graph.chat_graph import run_chat_graph
    from app.graph.nodes import save_result
    from app.memory.store_factory import init_store
    from app.tools.registry import setup_registry,registry
    from app.clients.retrieval_http import close_clients
    await init_store(redis_url='',ttl=3600);setup_registry()
    allowed={'search_products','recommend_products','get_product_detail','size_advisor','lookup_product_by_sku','compare_products'}
    registry._tools={k:v for k,v in registry._tools.items() if k in allowed}
    cases=json.loads((ROOT/'services/search-service/evaluation/phase5/dataset.json').read_text(encoding='utf-8'))['cases']
    request_log=contextvars.ContextVar('phase5_http',default=None)
    original=httpx.AsyncClient.send
    async def send(client,request,**kwargs):
        if request.url.host not in {'localhost','127.0.0.1'} or request.url.port not in {8090,8092,8091}:
            raise RuntimeError('benchmark_egress_blocked')
        started=time.perf_counter()
        try:return await original(client,request,**kwargs)
        finally:
            if request_log.get() is not None:request_log.get().append({'service':'search' if request.url.port==8090 else 'catalog', 'ms':(time.perf_counter()-started)*1000})
    rows=[];logging.disable(logging.CRITICAL)
    async def one(case,concurrency,cold=False):
        http=[];token=request_log.set(http);started=time.perf_counter()
        try:
            state=await run_chat_graph('p5-'+os.urandom(8).hex(),None,'benchmark',case['question'],is_new_session=True)
            result=state.get('tool_result') or {};items=result.get('items') or []
            return {'id':case['id'],'split':case['split'],'kind':case['kind'],'concurrency':concurrency,'cold_process_first':cold,
              'elapsed_ms':(time.perf_counter()-started)*1000,'ranked':list(dict.fromkeys(i['productId'] for i in items)),
              'relevant':case['eligible_relevance'],'semantic_relevance':case['semantic_relevance'],
              'intent':state['intent'],'tool':state['selected_tool'],'reply':state['reply'],'errors':len(state.get('errors',[])),
              'llm_calls':state.get('llm_attempts',0),'http':http,'nodes':state.get('node_timings',[]),
              'comparison_status':result.get('comparisonStatus'),'missing_references':result.get('missingReferences',[]),
              'clarification':result.get('clarification'),'item_facts':[{'name':i.get('name'),'priceMin':i.get('priceMin'),'sizes':i.get('availableSizes',[]),'colors':i.get('availableColors',[])} for i in items]}
        finally:request_log.reset(token)
    process=psutil.Process();peak=process.memory_info().rss
    async def sample():
        nonlocal peak
        while True:peak=max(peak,process.memory_info().rss);await asyncio.sleep(.05)
    sampler=asyncio.create_task(sample());stages=[]
    try:
        with patch.object(httpx.AsyncClient,'send',send),patch.object(save_result,'_db_save',new=AsyncMock()):
            rows.append(await one(cases[0],1,True))
            for concurrency in (1,5,10):
                semaphore=asyncio.Semaphore(concurrency)
                async def bounded(case):
                    async with semaphore:return await one(case,concurrency)
                cpu=sum(process.cpu_times()[:2]);started=time.perf_counter()
                part=await asyncio.gather(*(bounded(c) for _ in range(args.repeats) for c in cases))
                elapsed=time.perf_counter()-started;rows.extend(part)
                stages.append({'concurrency':concurrency,**percentiles([r['elapsed_ms'] for r in part]),
                   'throughput_requests_s':len(part)/elapsed,'cpu_core_percent':100*(sum(process.cpu_times()[:2])-cpu)/elapsed,
                   'http_requests':sum(len(r['http']) for r in part),'errors':sum(r['errors'] for r in part)})
            await save_result.drain_pending_saves()
    finally:
        sampler.cancel();await asyncio.gather(sampler,return_exceptions=True);await close_clients()
    spec=importlib.util.spec_from_file_location('evaluation',ROOT/'services/search-service/scripts/evaluate_text_embeddings.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    quality={}
    for split in ('development','held_out'):
        part=[r for r in rows if r['split']==split and r['concurrency']==1 and not r['cold_process_first']]
        negatives=[r for r in part if not r['relevant']]
        quality[split]={**m.quality(part,10),'recall@5':m.quality(part,5)['recall@5'],
          'negative_cases':len(negatives),'no_result_correct':sum(not r['ranked'] for r in negatives),
          'comparison_complete':sum(r['comparison_status']=='complete' for r in part if r['kind']=='comparison'),
          'comparison_cases':sum(r['kind']=='comparison' for r in part),
          'recommendation_hits':sum(bool(set(r['ranked'])&set(r['relevant'])) for r in part if r['kind']=='recommendation'),
          'recommendation_cases':sum(r['kind']=='recommendation' for r in part)}
    report={'enhanced':args.enhanced,'status':'measured_local_graph','cloud_llm_calls':sum(r['llm_calls'] for r in rows),
      'requests':len(rows),'stages':stages,'quality':quality,'peak_process_rss_mib':peak/2**20,
      'limitations':['First request is fresh benchmark/graph process, not cold Search/Catalog/DB or cold operating-system cache.',
       'Current tools cap results at 4/5; Recall@10 is of returned Graph items, not an uncapped Search ranking.',
       'CPU/RAM are benchmark process only, not Java/Search/DB resources.',
       'Developer-reviewed same-corpus held-out questions are not independent human gold.'], 'runs':rows}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in {'runs','limitations'}},ensure_ascii=True))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--enhanced',action='store_true');p.add_argument('--repeats',type=int,default=1)
    if sys.platform=='win32':asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main(p.parse_args()))
