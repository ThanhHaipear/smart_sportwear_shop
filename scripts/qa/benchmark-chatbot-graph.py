"""Profile the existing LangGraph against local Search/Catalog; cloud disabled by default."""
import argparse, asyncio, json, logging, math, os, sys, time, uuid
import psutil
from collections import Counter, defaultdict
from pathlib import Path

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'chatbot-service'))
parser=argparse.ArgumentParser()
parser.add_argument('--repeats',type=int,default=2)
parser.add_argument('--concurrency',type=int,default=2)
parser.add_argument('--output',default='tmp/hybrid-graph-benchmark.json')
parser.add_argument('--cloud',action='store_true')
parser.add_argument('--warmup-repeats',type=int,default=0)
args=parser.parse_args()
if not 1<=args.concurrency<=16 or not 1<=args.repeats<=100:parser.error('invalid benchmark size')
os.environ['LLM_EXTERNAL_ENABLED']='true' if args.cloud else 'false'
os.environ['OTEL_ENABLED']='false'
os.environ['LOG_LEVEL']='WARNING'
from app.graph.chat_graph import run_chat_graph,get_graph
from app.tools.registry import setup_registry
from app.memory.store_factory import init_store
from app.graph.nodes.save_result import drain_pending_saves
from app.services.llm_client import is_available

if args.cloud and not is_available():
    target=root/args.output;target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps({'status':'not_run','reason':'No configured LLM API provider/key','cloud_enabled':False}),encoding='utf-8')
    raise SystemExit('Cloud benchmark not run: configure an approved provider/key first')

QUESTIONS=[('greeting','Xin chào'),('faq','Phí ship bao nhiêu và đổi trả trong mấy ngày?'),
    ('product','Tìm áo Argentina'),('filter','Tôi muốn mua giày size 42'),('brand','Shop có áo Nike không?'),
    ('size','Tôi cao 1m70 nặng 65kg mặc size nào?'),('private','Đơn hàng ORD-12AB34CD đâu rồi?'),('advice','Gợi ý áo bóng đá phù hợp')]

def summary(values):
    values=sorted(values)
    return {'count':len(values),'mean_ms':round(sum(values)/len(values),3),'p50_ms':values[math.ceil(.5*len(values))-1],
            'p95_ms':values[math.ceil(.95*len(values))-1],'p99_ms':values[math.ceil(.99*len(values))-1]}

async def main():
    setup_registry();await init_store(redis_url='',ttl=3600)
    logging.getLogger().setLevel(logging.WARNING)
    semaphore=asyncio.Semaphore(args.concurrency)
    async def one(label,message):
        async with semaphore:
            start=time.perf_counter()
            state=await run_chat_graph('benchmark-'+uuid.uuid4().hex,None,'benchmark',message,is_new_session=True)
            return {'case':label,'elapsed_ms':round((time.perf_counter()-start)*1000,3),'intent':state['intent'],
                'tier':state.get('model_tier'),'llm_attempts':state['llm_attempts'],'nodes':state['node_timings'],'errors':state.get('errors',[])}
    for _ in range(args.warmup_repeats):
        await asyncio.gather(*(one(*question) for question in QUESTIONS))
    process=psutil.Process();cpu_start=process.cpu_times();started=time.perf_counter()
    rows=await asyncio.gather(*(one(*question) for _ in range(args.repeats) for question in QUESTIONS))
    wall=time.perf_counter()-started;cpu_end=process.cpu_times()
    await drain_pending_saves()
    per_node=defaultdict(list)
    for row in rows:
        for node in row['nodes']:per_node[node['node']].append(node['latency_ms'])
    result={'cloud_enabled':args.cloud,'database_writes':False,'warmup_repeats':args.warmup_repeats,'note':'Development benchmark, not a production SLA. TTFT requires SSE measurement.',
            'concurrency':args.concurrency,'requests':len(rows),'end_to_end':summary([r['elapsed_ms'] for r in rows]),
            'wall_seconds':round(wall,3),'throughput_requests_per_second':round(len(rows)/wall,3),
            'error_rate':sum(bool(row['errors']) for row in rows)/len(rows),
            'benchmark_process_cpu_seconds':cpu_end.user+cpu_end.system-cpu_start.user-cpu_start.system,
            'benchmark_process_final_rss_mb':round(process.memory_info().rss/2**20,2),
            'resource_scope':'benchmark process only; excludes remote DB and running Java/Search services',
            'llm_attempts':sum(r['llm_attempts'] for r in rows),'nodes':{node:summary(values) for node,values in per_node.items()},'runs':rows}
    path=root/args.output;path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    path.with_suffix('.mmd').write_text(get_graph().get_graph().draw_mermaid(),encoding='utf-8')
    from app.clients.retrieval_http import close_clients
    await close_clients()
    print(json.dumps({k:v for k,v in result.items() if k not in {'runs','nodes'}},ensure_ascii=True))
    print('slowest_nodes='+json.dumps(sorted(result['nodes'].items(),key=lambda item:item[1]['mean_ms'],reverse=True)[:4]))
    if any(row['errors'] for row in rows):raise SystemExit('Benchmark contains tool errors; inspect results')
asyncio.run(main())
