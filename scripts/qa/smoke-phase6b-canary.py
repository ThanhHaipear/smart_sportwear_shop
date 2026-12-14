"""Real HTTP/SSE smoke of the disposable loopback canary, using public fixtures."""
import asyncio,importlib.util,json,sys,time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase6b'
spec=importlib.util.spec_from_file_location('phase6b_budget',ROOT/'scripts/qa/benchmark-phase6b-live.py')
h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)


async def run():
    cases=[]
    for name in ('development.json','held-out.json'):
        cases+=json.loads((ROOT/'services/search-service/evaluation/phase6'/name).read_text(encoding='utf-8'))['cases']
    corpus=json.loads((ROOT/'services/search-service/evaluation/phase3/corpus.json').read_text(encoding='utf-8'))
    by_name={d['name']:d for d in corpus};rows=[];health={}
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8012',trust_env=False,timeout=35) as client:
        for path in ('/health/live','/canary/ready','/canary/config','/health/ready'):
            response=await client.get(path);health[path]={'status':response.status_code,'body':response.json()}
        if health['/canary/ready']['status']!=200:raise RuntimeError('Canary dependencies not ready')
        async def one(label,message,*,sid=None,stream=False,fault=None,extra=None):
            h.reserve_turn();sid=sid or 'phase6b-smoke-'+label
            body={'sessionId':sid,'message':message,'isNewSession':True,**(extra or {})}
            headers={'X-Canary-Fault':fault} if fault else {}
            start=time.perf_counter();ttft=None;events=[]
            if stream:
                async with client.stream('POST','/chat/stream',json=body,headers=headers) as response:
                    status=response.status_code
                    async for line in response.aiter_lines():
                        if line.startswith('data: '):
                            event=json.loads(line[6:]);events.append(event)
                            if event.get('delta') and ttft is None:ttft=(time.perf_counter()-start)*1000
                done=next((e for e in events if e.get('done')),{});data=done
                cards=done.get('products',[]);elapsed=(time.perf_counter()-start)*1000
                card_checks=[]
                for product in cards:
                    # Index documents omit slug; the existing contract uses the
                    # product UUID as a routable fallback. Verify the real route.
                    route=await client.get('http://127.0.0.1:8092/api/v1/products/'+product['slug'])
                    detail=route.json().get('data',{}) if route.status_code==200 else {}
                    expected=by_name.get(product.get('name'),{})
                    card_checks.append({'name':product.get('name'),'slug':product.get('slug'),
                        'slug_valid':route.status_code==200 and str(detail.get('id'))==expected.get('productId') and detail.get('name')==product.get('name'),
                        'price_valid':product.get('price') in [v['price'] for v in expected.get('variants',[])]})
            else:
                response=await client.post('/chat',json=body,headers=headers);status=response.status_code;data=response.json();card_checks=[];elapsed=(time.perf_counter()-start)*1000
            row={'label':label,'injected_fault':fault,'stream':stream,'status':status,'end_to_end_ms':elapsed,
                 'client_ttft_ms':ttft,'reply_present':bool(data.get('reply')),'session_state':data.get('sessionState'),
                 'tool_calls':[{'tool':t.get('tool'),'error':(t.get('result') or {}).get('error'),'found':(t.get('result') or {}).get('found')} for t in data.get('toolCalls',[])],
                 'stream_done':bool(data.get('done')) if stream else None,'stream_errors':sum('error' in e for e in events),
                 'cards':card_checks,'reply':data.get('reply')}
            rows.append(row)
        for group in ('identity','recommendation','comparison','no_result'):
            case=next(c for c in cases if c['group']==group and c['split']=='development')
            await one(group,case['question'],stream=True)
        case=next(c for c in cases if c['group']=='multi_turn' and c['split']=='development')
        for n,message in enumerate(case['turns']):await one('multi-turn-'+str(n),message,sid='phase6b-smoke-multiturn',stream=True)
        identity=next(c for c in cases if c['group']=='identity')
        await one('detail-select',identity['question'],sid='phase6b-smoke-detail')
        await one('detail-followup','Chi tiết sản phẩm này',sid='phase6b-smoke-detail',stream=True)
        for fault in ('timeout','unavailable'):
            await one('injected-'+fault,identity['question'],stream=True,fault=fault)
        await one('auth-guest-cart','Thêm sản phẩm này vào giỏ hàng',extra={'userId':'synthetic-admin','userRole':'ADMIN'})
        await one('auth-invalid-token','Đơn hàng của tôi đâu rồi?',extra={'accessToken':'synthetic.invalid.signature','userRole':'ADMIN'})
        await one('auth-cancel','Hủy đơn hàng SYNTHETIC-ONLY-000')
        audit=(await client.get('/canary/audit')).json()
        metrics=(await client.get('/metrics')).text
        (OUT/'canary-metrics.txt').write_text(metrics,encoding='utf-8')
    attempts=sum(float(line.split()[-1]) for line in metrics.splitlines() if line.startswith('chatbot_llm_attempts_total{'))
    report={'health':health,'runs':rows,'audit':audit,'real_http':True,'external_ai_calls':attempts,
            'fault_scope':'Timeout/unavailability injected in isolated canary outbound Search client; not measured live dependency outages.',
            'ttft_scope':'Client time to first nonempty SSE delta; deterministic template chunk, not LLM token generation.',
            'limitations':['No original instance on port 8002 was running before the test.','Card oracle uses unchanged frozen public corpus; live Catalog fingerprint stability reported by benchmark.']}
    (OUT/'canary-smoke.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'runs':len(rows),'http_success':sum(r['status']==200 for r in rows),'stream_done':sum(r.get('stream_done') is True for r in rows),'audit':audit}),flush=True)


if __name__=='__main__':asyncio.run(run())
