"""Bounded, non-persistent LangGraph benchmark against live read-only services.

No transport mocks, external models, index writes, or changes to port 8002.
Labels remain developer proposals until an independent reviewer signs them.
"""
import asyncio,contextvars,datetime,hashlib,json,logging,os,sys,time
from pathlib import Path
from unittest.mock import AsyncMock,patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'chatbot-service'))
for key,value in {'LLM_EXTERNAL_ENABLED':'false','CHATBOT_DATABASE_URL':'','DB_WRITE_URL':'','REDIS_URL':'','OTEL_ENABLED':'false'}.items():os.environ[key]=value
import httpx,psutil
from httpcore._async.connection_pool import AsyncPoolRequest
from app.evaluation.phase4 import percentiles
from app.evaluation.phase6 import task_judgment
OUT=ROOT/'tmp/phase6b';OUT.mkdir(parents=True,exist_ok=True)
LIMIT=1500
trace=contextvars.ContextVar('phase6b_http',default=None)


def allowed(request):
    port,path,method=request.url.port,request.url.path,request.method
    if request.url.host not in {'127.0.0.1','localhost'}:return False
    return (port==8090 and (method=='POST' and path=='/internal/v1/search' or method=='GET' and path=='/health/ready')
        or port==8092 and (method=='POST' and path=='/internal/v1/products/index-documents'
        or method=='GET' and (path=='/actuator/health' or path.startswith('/api/v1/products/') or path.startswith('/internal/v1/products/') and path.endswith('/index-document'))))


def reserve_turn():
    file=OUT/'request-budget.json'
    budget=json.loads(file.read_text()) if file.exists() else {'max_chat_turns':LIMIT,'used_chat_turns':0}
    if budget['used_chat_turns']>=LIMIT:raise RuntimeError('Authorized request budget exhausted')
    budget['used_chat_turns']+=1
    file.write_text(json.dumps(budget),encoding='utf-8')


async def run():
    from app.config.settings import settings
    from app.graph.chat_graph import run_chat_graph
    from app.graph.nodes import save_result
    from app.db import chat_history_repository
    from app.tools.registry import setup_registry,registry
    from app.memory.store_factory import init_store
    from app.memory import session_store
    from app.api.chat import apply_turn_session_updates
    from app.clients.retrieval_http import close_clients
    from app.clients import catalog_api_client,search_api_client
    settings.LLM_EXTERNAL_ENABLED=False
    settings.CHATBOT_DATABASE_URL=''
    await init_store(redis_url='',ttl=3600);setup_registry()
    registry._tools={k:v for k,v in registry._tools.items() if k in {'search_products','recommend_products','compare_products','get_product_detail','size_advisor','lookup_product_by_sku'}}
    cases=[]
    for name in ('development.json','held-out.json'):
        cases+=json.loads((ROOT/'services/search-service/evaluation/phase6'/name).read_text(encoding='utf-8'))['cases']
    frozen=json.loads((ROOT/'services/search-service/evaluation/phase3/corpus.json').read_text(encoding='utf-8'))
    workload=[]
    for group in ('identity','constraints','natural','recommendation','comparison','no_result','direct','multi_turn'):
        workload += [c for c in cases if c['split']=='development' and c['group']==group][:3]
    rows=[];stages=[];snapshots=[];resource=[];violations=[]
    original_send=httpx.AsyncClient.send;original_wait=AsyncPoolRequest.wait_for_connection
    async def pool_wait(self,*a,**kw):
        start=time.perf_counter()
        try:return await original_wait(self,*a,**kw)
        finally:
            if trace.get() is not None:trace.get()['pool_wait_ms'].append((time.perf_counter()-start)*1000)
    async def send(client,request,**kw):
        if not allowed(request):
            violations.append({'method':request.method,'host':request.url.host,'port':request.url.port})
            raise RuntimeError('Benchmark rejected outbound destination/operation')
        start=time.perf_counter();entry={'service':'search' if request.url.port==8090 else 'catalog','path':request.url.path,'method':request.method}
        if request.method=='POST' and request.url.port==8090:entry['search_request']=json.loads(request.content)
        try:
            response=await original_send(client,request,**kw)
            entry['status']=response.status_code;entry['server_timing']=response.headers.get('server-timing')
            if request.url.port==8090 and response.status_code==200:
                body=response.json();entry['candidate_ids']=[x['productId'] for x in body.get('items',[])];entry['total']=body.get('total')
            return response
        except Exception as exc:entry['error_class']=type(exc).__name__;raise
        finally:
            entry['ms']=(time.perf_counter()-start)*1000
            if trace.get() is not None:trace.get()['http'].append(entry)
    def checkpoint(status):
        report={'status':status,'time_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'backend':'live LangGraph -> HTTP Search/Catalog -> existing PostgreSQL',
            'rounds':5,'workload_episodes':len(workload),'runs':rows,'stages':stages,'snapshots':snapshots,'resources':resource,
            'outbound_guard_violations':violations,'external_llm_calls':sum(r.get('llm_calls',0) for r in rows),
            'label_status':'unchanged developer proposals; independent review pending','cold_start_note':'first observations share one benchmark process; no controlled cold DB/OS/process claim',
            'scope':'in-process Graph timings; isolated canary reports real client HTTP/SSE separately',
            'writes':'in-memory sessions only; history and retrieval-trace saves disabled; outbound allowlist permits read handlers only; migrations/events/workers disabled. DB startup read-only option is not effective through the existing pooler.',
            'request_budget':json.loads((OUT/'request-budget.json').read_text()) if (OUT/'request-budget.json').exists() else {}}
        (OUT/'live-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    async def snapshot(label):
        docs=await catalog_api_client.get_index_documents([d['productId'] for d in frozen])
        canonical=sorted(docs,key=lambda x:x['productId'])
        digest=hashlib.sha256(json.dumps(canonical,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        snapshots.append({'label':label,'catalog_products':len(docs),'sha256':digest})
        return {d['productId']:d for d in docs}
    async def one(case,mode,c,rep,phase):
        log={'http':[],'pool_wait_ms':[]};token=trace.set(log);sid='phase6b-synthetic-'+os.urandom(8).hex()
        started=time.perf_counter();profiles=[];llm=0;states=[]
        try:
            for message in case.get('turns') or [case['question']]:
                reserve_turn()
                context=await session_store.get_context(sid)
                state=await asyncio.wait_for(run_chat_graph(sid,None,'benchmark',message,is_new_session=True,session_context=context),timeout=30)
                await apply_turn_session_updates(sid,state['intent'],state,context)
                profiles.append(state.get('retrieval_profile',{}));llm+=state.get('llm_attempts',0)
                states.append({'intent':state.get('intent'),'selected_tool':state.get('selected_tool'),'errors':state.get('errors',[]),'node_timings':state.get('node_timings',[])})
            return {'id':case['id'],'split':case['split'],'group':case['group'],'mode':mode,'concurrency':c,'round':rep,'phase':phase,
                'elapsed_ms':(time.perf_counter()-started)*1000,'llm_calls':llm,'errors':len(state.get('errors',[])),
                **log,'profiles':profiles,'turns':states,'relevant':case['eligible_relevance'],**task_judgment(case,state,documents)}
        except Exception as exc:
            return {'id':case['id'],'split':case['split'],'group':case['group'],'mode':mode,'concurrency':c,'round':rep,'phase':phase,
                'elapsed_ms':(time.perf_counter()-started)*1000,'error_class':type(exc).__name__,'errors':1,'llm_calls':llm,
                **log,'profiles':profiles,'turns':states,'task_success':False,'ranked':[],'filter_violations':[]}
        finally:trace.reset(token)
    def guard():
        resource.append({'available_gib':psutil.virtual_memory().available/2**30,'rss_mib':psutil.Process().memory_info().rss/2**20,'system_cpu_percent':psutil.cpu_percent()})
        if resource[-1]['available_gib']<.75 or resource[-1]['rss_mib']>512:raise RuntimeError('Resource safety threshold reached')
    logging.disable(logging.CRITICAL)
    status='failed'
    try:
        with patch.object(httpx.AsyncClient,'send',send),patch.object(AsyncPoolRequest,'wait_for_connection',pool_wait),patch.object(save_result,'_db_save',new=AsyncMock()),patch.object(chat_history_repository,'save_retrieval_trace',new=AsyncMock()):
            if not await search_api_client.ready() or not await catalog_api_client.ready():raise RuntimeError('Dependency not ready')
            guard();documents=await snapshot('before')
            if len(documents)!=len(frozen):raise RuntimeError('Incomplete frozen Catalog snapshot')
            for mode in ('baseline','enhanced'):
                settings.RETRIEVAL_INTELLIGENCE_ENABLED=mode=='enhanced'
                rows.append(await one(workload[0],mode,1,-1,'first_graph_process_observation'))
                for case in workload:rows.append(await one(case,mode,1,-1,'warmup'))
            checkpoint('running')
            for c in (1,5,10):
                for rep in range(5):
                    for mode in (('baseline','enhanced') if rep%2==0 else ('enhanced','baseline')):
                        guard();settings.RETRIEVAL_INTELLIGENCE_ENABLED=mode=='enhanced';sem=asyncio.Semaphore(c)
                        async def bounded(case):
                            async with sem:return await one(case,mode,c,rep,'warm')
                        cpu=sum(psutil.Process().cpu_times()[:2]);start=time.perf_counter()
                        part=await asyncio.gather(*(bounded(case) for case in workload));wall=time.perf_counter()-start;rows.extend(part)
                        stages.append({'mode':mode,'concurrency':c,'round':rep,'episodes':len(part),'wall_seconds':wall,
                            'throughput_episodes_s':len(part)/wall,'cpu_core_percent':100*(sum(psutil.Process().cpu_times()[:2])-cpu)/wall})
                        checkpoint('running')
                        print(json.dumps({'stage':stages[-1],'available_gib':resource[-1]['available_gib']}),flush=True)
                # Recheck genuine readiness between load levels.
                if not await search_api_client.ready() or not await catalog_api_client.ready():raise RuntimeError('Dependency lost readiness')
            for mode in ('baseline','enhanced'):
                settings.RETRIEVAL_INTELLIGENCE_ENABLED=mode=='enhanced'
                for case in cases:
                    guard();rows.append(await one(case,mode,1,-1,'quality'));checkpoint('running_quality')
            after=await snapshot('after');status='completed' if snapshots[0]['sha256']==snapshots[-1]['sha256'] else 'invalidated_catalog_changed'
            await save_result.drain_pending_saves()
    except Exception as exc:
        status='blocked_'+type(exc).__name__;print(json.dumps({'status':status,'reason':str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__}),flush=True)
    finally:
        checkpoint(status);await close_clients()
    print(json.dumps({'status':status,'runs':len(rows),'stages':len(stages),'chat_budget':json.loads((OUT/'request-budget.json').read_text())}),flush=True)


if __name__=='__main__':asyncio.run(run())
