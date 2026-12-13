"""Eight authorized synthetic traces; no persistent history or external AI."""
import asyncio,importlib.util,json,logging,sys
from pathlib import Path
from unittest.mock import AsyncMock,patch
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('p6b',ROOT/'scripts/qa/benchmark-phase6b-live.py')
h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
import httpx


async def run():
    from app.config.settings import settings
    from app.graph.chat_graph import run_chat_graph
    from app.graph.nodes import save_result
    from app.db import chat_history_repository
    from app.memory.store_factory import init_store
    from app.tools.registry import setup_registry,registry
    from app.clients.retrieval_http import close_clients
    ids={'p6-020','p6-028','p6-046','p6-056','p6-060','p6-065','p6-066','p6-108'}
    cases=[]
    for name in ('development.json','held-out.json'):
        cases+=json.loads((ROOT/'services/search-service/evaluation/phase6'/name).read_text(encoding='utf-8'))['cases']
    settings.RETRIEVAL_INTELLIGENCE_ENABLED=True;settings.LLM_EXTERNAL_ENABLED=False
    await init_store(redis_url='');setup_registry()
    registry._tools={k:v for k,v in registry._tools.items() if k in {'search_products','recommend_products','compare_products','get_product_detail','size_advisor','lookup_product_by_sku'}}
    original=httpx.AsyncClient.send;calls=[]
    async def guarded(client,request,**kwargs):
        if not h.allowed(request):raise RuntimeError('Unapproved operation')
        if request.method=='POST' and request.url.port==8090:calls.append(json.loads(request.content))
        return await original(client,request,**kwargs)
    results=[];logging.disable(logging.CRITICAL)
    try:
        with patch.object(httpx.AsyncClient,'send',guarded),patch.object(save_result,'_db_save',new=AsyncMock()),patch.object(chat_history_repository,'save_retrieval_trace',new=AsyncMock()):
            for case in cases:
                if case['id'] not in ids:continue
                h.reserve_turn();calls.clear()
                state=await run_chat_graph('phase6b-diagnostic-'+case['id'],None,'benchmark',case['question'],is_new_session=True)
                result=state.get('tool_result') or {}
                results.append({'id':case['id'],'question':case['question'],'intent':state.get('intent'),
                    'normalized_query':state.get('normalized_query'),'parsed_query':state.get('parsed_query'),'tool_args':state.get('tool_args'),
                    'search_requests':list(calls),'ranked':[i['productId'] for i in result.get('items',[])],
                    'errors':state.get('errors'),'profile':state.get('retrieval_profile'),'reply':state.get('reply')})
            await save_result.drain_pending_saves()
    finally:await close_clients()
    (h.OUT/'failure-traces.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps([{'id':r['id'],'intent':r['intent'],'parsed_query':r['parsed_query'],'search_requests':r['search_requests']} for r in results],ensure_ascii=True))


if __name__=='__main__':asyncio.run(run())
