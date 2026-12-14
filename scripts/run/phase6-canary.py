"""Prepare an isolated product-only canary; never changes an existing service.

Current Phase 6 execution is fixture-only by user choice. --serve is for a later
explicitly resumed local canary session, after checking the printed plan.
"""
import argparse,contextvars,json,os,socket,sys,threading,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'chatbot-service'))


def plan(available_gib,port=8012):
    if port not in range(8010,8020):raise ValueError('Use an isolated port 8010..8019')
    return {'status':'prepared' if available_gib>=1.25 else 'blocked_resources',
            'address':f'http://127.0.0.1:{port}','available_ram_gib':available_gib,'required_free_ram_gib':1.25,
            'config':{'RETRIEVAL_INTELLIGENCE_ENABLED':True,'LLM_EXTERNAL_ENABLED':False,
                      'CHATBOT_ENV':'canary','CHATBOT_DATABASE_URL':'','DB_WRITE_URL':'','REDIS_URL':''},
            'persistent_writes':False,'existing_services_restarted':False,
            'read_only_tools':['search_products','get_product_detail','compare_products','recommend_products','size_advisor','lookup_product_by_sku'],
            'health':['/health/live','/canary/ready','/canary/config'],
            'original_health_ready_note':'/health/ready includes durable DB readiness and remains unsuitable for an intentionally non-persistent canary.',
            'rollback':'Stop only this new isolated process; existing Chatbot on 8002 remains unchanged with the default false flag.'}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--serve',action='store_true');p.add_argument('--port',type=int,default=8012)
    p.add_argument('--include-knowledge',action='store_true',help='Allow the local Markdown FAQ in the read-only canary.')
    p.add_argument('--output',type=Path,default=ROOT/'tmp/phase6/canary-plan.json');args=p.parse_args()
    import psutil
    result=plan(psutil.virtual_memory().available/2**30,args.port)
    if args.include_knowledge:result['read_only_tools'].append('answer_knowledge')
    result['execution_policy']='Isolated local execution only after explicit approval; Phase 6B approval recorded separately.'
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))
    if not args.serve:return
    if result['status']!='prepared':raise SystemExit('Unsafe free RAM; canary not started')
    # Environment changes are confined to this brand-new process.
    for name,value in result['config'].items():os.environ[name]=str(value).lower() if isinstance(value,bool) else value
    os.environ['LOG_LEVEL']='WARNING';os.environ['OTEL_EXPORTER_OTLP_ENDPOINT']=''
    os.environ['OTEL_ENABLED']='false'
    with socket.socket() as probe:probe.bind(('127.0.0.1',args.port))
    import httpx
    original=httpx.AsyncClient.send
    fault=contextvars.ContextVar('isolated_canary_fault',default=None)
    audit={'outbound_reads':0,'blocked_outbound':0,'injected_timeouts':0,'injected_failures':0,'history_writes':0}
    async def guarded(client,request,**kwargs):
        read_post=request.method=='POST' and (request.url.port==8090 and request.url.path=='/internal/v1/search'
            or request.url.port==8092 and request.url.path=='/internal/v1/products/index-documents')
        read_get=request.method=='GET' and (request.url.path in {'/health/ready','/actuator/health'}
            or request.url.path.startswith('/api/v1/products/') or request.url.path.endswith('/index-document'))
        if request.url.host not in {'localhost','127.0.0.1'} or request.url.port not in {8090,8092} or not (read_post or read_get):
            audit['blocked_outbound']+=1
            raise RuntimeError('Canary outbound guard rejected destination or operation')
        if request.url.port==8090 and request.method=='POST' and fault.get():
            if fault.get()=='timeout':
                audit['injected_timeouts']+=1
                raise httpx.ReadTimeout('Isolated canary injected timeout',request=request)
            audit['injected_failures']+=1
            raise httpx.ConnectError('Isolated canary injected unavailability',request=request)
        audit['outbound_reads']+=1
        return await original(client,request,**kwargs)
    httpx.AsyncClient.send=guarded
    from app.main import app
    from app.config.settings import settings
    from app.tools.registry import registry
    from app.graph.nodes import save_result
    from app.db import chat_history_repository
    async def discard(*args,**kwargs):return None
    save_result._db_save=discard
    chat_history_repository.save_retrieval_trace=discard
    from contextlib import asynccontextmanager
    original_lifespan=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(application):
        async with original_lifespan(application):
            registry._tools={k:v for k,v in registry._tools.items() if k in set(result['read_only_tools'])}
            yield
    app.router.lifespan_context=lifespan
    @app.middleware('http')
    async def isolated_fault(request,call_next):
        # This middleware exists only in this loopback, disposable process.
        value=request.headers.get('x-canary-fault') if request.url.path in {'/chat','/chat/stream'} else None
        if value not in {None,'timeout','unavailable'}:
            from fastapi.responses import JSONResponse
            return JSONResponse({'error':'invalid isolated fault'},status_code=400)
        token=fault.set(value)
        try:return await call_next(request)
        finally:fault.reset(token)
    @app.get('/canary/config')
    async def config():
        from app.routing.model_router import configured_target
        target=configured_target(settings)
        return {'isolated':True,'retrieval_intelligence_enabled':settings.RETRIEVAL_INTELLIGENCE_ENABLED,
                'llm_external_enabled':settings.LLM_EXTERNAL_ENABLED,'persistent_history':False,
                'model_provider':target.provider,'model_name':target.model,
                'allowed_providers':settings.LLM_ALLOWED_PROVIDERS}
    @app.get('/canary/audit')
    async def get_audit():return {**audit,'tools':sorted(registry._tools)}
    @app.get('/canary/ready')
    async def ready():
        from fastapi.responses import JSONResponse
        from app.clients import catalog_api_client,search_api_client
        checks={'search':await search_api_client.ready(),'catalog':await catalog_api_client.ready()}
        return JSONResponse({'status':'isolated_ready' if all(checks.values()) else 'not_ready','checks':checks,
                             'durable_history':'intentionally_disabled'},status_code=200 if all(checks.values()) else 503)
    def memory_watch():
        while True:
            if psutil.virtual_memory().available<.5*2**30:os._exit(78)  # this owned process only
            time.sleep(1)
    threading.Thread(target=memory_watch,daemon=True).start()
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=args.port,log_level='warning')


if __name__=='__main__':main()
