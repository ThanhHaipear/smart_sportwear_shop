"""Real LangGraph/read-only tools, cloud disabled, synthetic fresh sessions only."""
import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
import sys
import time
from unittest.mock import AsyncMock, patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'chatbot-service'))
os.environ['LLM_EXTERNAL_ENABLED']='false'
from app.evaluation.phase4 import percentiles, scan_public

CASES=[
 {'id':'direct','turns':['Xin chào'],'expected_tools':['none']},
 {'id':'search','turns':['Tìm áo Argentina'],'expected_tools':['search_products']},
 {'id':'recommend','turns':['Gợi ý áo chạy bộ thoáng khí'],'expected_tools':['recommend_products','search_products']},
 {'id':'compare','turns':['So sánh áo Aero Navy và Uni Cloud'],'expected_tools':['recommend_products','search_products']},
 {'id':'size','turns':['Tôi cao 1m75 nặng 70kg nên mặc size gì?'],'expected_tools':['size_advisor']},
 {'id':'facets','turns':['Quần Swift Black size L dưới 400k'],'expected_tools':['search_products']},
 {'id':'multi_turn','turns':['Tìm giày Cobalt Ride','Mẫu vừa xem có size 42 không?'],'expected_tools':['get_product_detail','size_advisor','search_products']},
 {'id':'no_result','turns':['Tìm giày size 99'],'expected_tools':['search_products']},
]


async def run(output):
    from app.config.settings import settings
    from app.graph.chat_graph import run_chat_graph
    from app.graph.nodes import save_result
    from app.tools.registry import setup_registry,registry
    from app.memory.store_factory import init_store
    from app.memory import session_store
    from app.api.chat import apply_turn_session_updates
    from app.clients.retrieval_http import close_clients
    if settings.LLM_EXTERNAL_ENABLED:
        raise RuntimeError('offline_cloud_guard')
    await init_store(redis_url='',ttl=3600)
    setup_registry()
    read_only={'search_products','get_product_detail','recommend_products','size_advisor','lookup_product_by_sku','answer_knowledge'}
    registry._tools={k:v for k,v in registry._tools.items() if k in read_only}
    rows=[]
    logging.disable(logging.CRITICAL)
    # No pool is initialized. Block DB persistence explicitly as an additional guard.
    with patch.object(save_result,'_db_save',new=AsyncMock()):
        try:
            for case in CASES:
                session_id='phase4-synthetic-'+case['id']
                for index,message in enumerate(case['turns']):
                    context=await session_store.get_context(session_id)
                    started=time.perf_counter()
                    state=await run_chat_graph(session_id,None,'benchmark',message,is_new_session=True,session_context=context)
                    await apply_turn_session_updates(session_id,state['intent'],state,context)
                    result=state.get('tool_result') or {}
                    # Only public facts and aggregate checks are retained, never full state/tokens.
                    items=result.get('items') or []
                    parsed=state.get('parsed_query') or {}
                    facets=[]
                    for item in items:
                        if parsed.get('size') and parsed['size'] not in (item.get('availableSizes') or []):facets.append('size')
                        if parsed.get('price_max') is not None and item.get('priceMax',0)>parsed['price_max']:facets.append('price')
                    row={'case':case['id'],'turn':index+1,'question':message,'reply':state['reply'],
                         'intent':state['intent'],'selected_tool':state['selected_tool'],
                         'tool_selection_matches_expected_set':state['selected_tool'] in case['expected_tools'],
                         'public_products':[{'name':i.get('name'),'priceMin':i.get('priceMin'),'priceMax':i.get('priceMax')} for i in items],
                         'retrieval_empty':not items if 'items' in result else None,
                         'filter_findings':sorted(set(facets)),'error_count':len(state.get('errors',[])),
                         'llm_calls':state.get('llm_attempts',0),'latency_ms':(time.perf_counter()-started)*1000,
                         'manual_answer_review_required':True}
                    scan_public(row,(settings.ANTHROPIC_API_KEY,settings.OPENAI_API_KEY,settings.JWT_ACCESS_SECRET))
                    rows.append(row)
            await save_result.drain_pending_saves()
        finally:
            await close_clients()
    report={'status':'evaluated_offline_graph','cloud_inference_requests':0,'database_writes':False,
            'live_tools':'Read-only Search/Catalog/recommendation; all customer/order/write tools removed in this benchmark process',
            'turns':len(rows),'llm_calls':sum(r['llm_calls'] for r in rows),'errors':sum(r['error_count'] for r in rows),
            'offline_end_to_end':percentiles([r['latency_ms'] for r in rows]),
            'tool_selection_matches':sum(r['tool_selection_matches_expected_set'] for r in rows),
            'runs':rows,'limitations':['Template-only results are not cloud generation performance/quality.',
            'Expected tool sets are developer labels and need independent review.',
            'Search can return no results before generation; do not classify that as hallucination.',
            'Live stock validation occurs in existing Catalog tools but is not independently audited here.',
            'SSE and frontend TTFT are not measured by this in-process graph run.']}
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('runs','limitations')},ensure_ascii=True))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'tmp/phase4/offline-graph.json')
    args=parser.parse_args()
    if sys.platform=='win32':asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run(args.output))
