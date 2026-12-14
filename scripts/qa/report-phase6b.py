"""Assemble Phase 6B evidence without changing frozen labels or Phase 6 reports."""
import collections,datetime,hashlib,json,re,statistics,sys,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase6b'
sys.path.insert(0,str(ROOT/'chatbot-service'))
from app.evaluation.phase4 import percentiles


def read(name):return json.loads((OUT/name).read_text(encoding='utf-8-sig'))


def quality(rows):
    positive=[r for r in rows if r.get('relevant')]
    return {'episodes':len(rows),'successes':sum(r['task_success'] for r in rows),
        'task_success_rate':sum(r['task_success'] for r in rows)/len(rows),
        'end_to_end_recall_at_10_macro':statistics.mean(len(set(r['ranked'][:10])&set(r['relevant']))/len(r['relevant']) for r in positive) if positive else None,
        'recall_positive_cases':len(positive),'failed_ids':[r['id'] for r in rows if not r['task_success']],
        'technical_error_episodes':sum(bool(r['errors']) for r in rows),'filter_violations':sum(len(r['filter_violations']) for r in rows)}


def timings(rows):
    http=[h for r in rows for h in r['http']]
    tool=[n['latency_ms'] for r in rows for t in r['turns'] for n in t.get('node_timings',[]) if n['node']=='tool_executor']
    server=collections.defaultdict(list)
    for h in http:
        for name,value in re.findall(r'([\w_]+);dur=([\d.]+)',h.get('server_timing') or ''):server[name].append(float(value))
    return {'episode_end_to_end':percentiles([r['elapsed_ms'] for r in rows]),
        'successful_episode_end_to_end':percentiles([r['elapsed_ms'] for r in rows if r['task_success']]),
        'read_tool_wall_time_per_turn':percentiles(tool),
        'search_http':percentiles([h['ms'] for h in http if h['service']=='search']),
        'catalog_http':percentiles([h['ms'] for h in http if h['service']=='catalog']),
        'http_pool_acquisition_wait':percentiles([w for r in rows for w in r['pool_wait_ms']]),
        'search_server_timing':{k:percentiles(v) for k,v in server.items()},
        'search_calls_per_episode':sum(h['service']=='search' for h in http)/len(rows),
        'catalog_calls_per_episode':sum(h['service']=='catalog' for h in http)/len(rows),
        'http_errors':sum(h.get('status',200)>=400 or bool(h.get('error_class')) for h in http),
        'technical_error_rate':sum(bool(r['errors']) for r in rows)/len(rows),
        'timeout_count':sum('Timeout' in h.get('error_class','') for h in http),
        'candidate_recovery_episodes':sum(any(p.get('counts',{}).get('recovery',0)>0 for p in r['profiles']) for r in rows),
        'recovery_measurement_note':'Enhanced counters only; baseline has no request facts context, so its counter absence is uninstrumented, not evidence of no retries.'}


def run():
    data=read('live-results.json');smoke=read('canary-smoke.json');rollback=read('rollback.json')
    before=read('freshness-before-canary.json');after=read('freshness-after-canary.json')
    # Correct an instrumentation annotation, never measured values. Verification
    # showed that the remote pooler ignores the connection startup option.
    data['writes']='In-memory sessions only; history/trace saves disabled. Outbound allowlist permits read handlers only; migrations/events/workers disabled. Startup read-only option is ignored by the existing DB pooler.'
    data['metadata_correction']='Read-only DB startup option was requested but SHOW returned off. It is not claimed as DB-enforced protection. Diagnostics explicitly SET TRANSACTION READ ONLY and verified on.'
    (OUT/'live-results.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    metrics=(OUT/'canary-metrics.txt').read_text(encoding='utf-8')
    attempts=sum(float(line.split()[-1]) for line in metrics.splitlines() if line.startswith('chatbot_llm_attempts_total{'))
    smoke['external_ai_calls']=attempts;smoke['external_ai_call_evidence']='Canary llm_attempts counters plus loopback read-only outbound guard; no external destinations allowed.'
    smoke['card_oracle_correction']='Initial oracle assumed index-document had slug. Final oracle checks the real public product route; UUID fallback is valid. First smoke retained separately; no business-code change.'
    (OUT/'canary-smoke.json').write_text(json.dumps(smoke,ensure_ascii=False,indent=2),encoding='utf-8')
    warm=[r for r in data['runs'] if r['phase']=='warm'];performance={};paired={}
    for mode in ('baseline','enhanced'):
        performance[mode]={}
        for c in (1,5,10):
            rows=[r for r in warm if r['mode']==mode and r['concurrency']==c]
            stages=[s for s in data['stages'] if s['mode']==mode and s['concurrency']==c]
            # Ratio of total completed episodes / total measured wall time.
            throughput=sum(s['episodes'] for s in stages)/sum(s['wall_seconds'] for s in stages)
            performance[mode][str(c)]={**timings(rows),**quality(rows),'throughput_episodes_s':throughput,
                'throughput_chat_turns_s':sum(len(r['turns']) for r in rows)/sum(s['wall_seconds'] for s in stages),
                'throughput_five_round_range':[min(s['throughput_episodes_s'] for s in stages),max(s['throughput_episodes_s'] for s in stages)],
                'benchmark_process_cpu_core_percent_mean':statistics.mean(s['cpu_core_percent'] for s in stages)}
    for c in (1,5,10):
        groups={m:{(r['id'],r['round']):r for r in warm if r['mode']==m and r['concurrency']==c} for m in ('baseline','enhanced')}
        common=[key for key,a in groups['baseline'].items() if a['task_success'] and groups['enhanced'][key]['task_success']]
        paired[str(c)]={'paired_episodes':len(common),'case_ids':sorted({k[0] for k in common}),
            **{m:percentiles([groups[m][k]['elapsed_ms'] for k in common]) for m in groups},
            'throughput_change_percent':100*(performance['enhanced'][str(c)]['throughput_episodes_s']/performance['baseline'][str(c)]['throughput_episodes_s']-1)}
    scores={m:{split:quality([r for r in data['runs'] if r['phase']=='quality' and r['mode']==m and (split=='all' or r['split']==split)]) for split in ('development','held_out','all')} for m in ('baseline','enhanced')}
    cases={}
    for name in ('development.json','held-out.json'):
        cases.update({c['id']:c for c in json.loads((ROOT/'services/search-service/evaluation/phase6'/name).read_text(encoding='utf-8'))['cases']})
    explanations={
        'p6-020':('fact_validation','Expected product is a live candidate and hydrated; sport validation rejects wording đá bóng vs bóng đá. No generation failure.'),
        'p6-028':('fact_validation','Expected live candidate is rejected by the same football vocabulary ordering mismatch.'),
        'p6-046':('candidate_retrieval','Exact typo Coblta is retained; keyword search returns no Cobalt candidate. Fuzzy identity correction is not implemented.'),
        'p6-056':('label_review_pending','Both Navy Flex and Black Drive are returned. Black Drive description explicitly says co giãn and is active/in stock; frozen proposal labels only Navy Flex. Proposed additional relevant product must be independently reviewed; score remains unchanged.'),
        'p6-060':('parser_variant_validation','Actual graph parsed_query incorrectly contains BLACK from range connector đến (folded den). Cobalt blue variants are rejected despite valid size/price.'),
        'p6-065':('parser_variant_validation','Actual graph parsed_query incorrectly contains BLACK from đến in price range. Aero Navy candidate is found, hydrated and rejected by the false color constraint.'),
        'p6-066':('intent_routing','PRODUCT_DETAIL selected on the first message with no selected product; no Search HTTP call. Named-product search never executes.'),
        'p6-108':('intent_response','Chào shop routed UNKNOWN rather than greeting; deterministic fallback does not satisfy greeting oracle.')}
    failures=[]
    traces={r['id']:r for r in read('failure-traces.json')}
    for id,(stage,reason) in explanations.items():
        row=next(r for r in data['runs'] if r['id']==id and r['phase']=='quality' and r['mode']=='enhanced')
        candidates={pid for h in row['http'] for pid in h.get('candidate_ids',[])}
        failures.append({'id':id,'stage':stage,'reason':reason,'expected_candidate_present':bool(candidates&set(row['relevant'])),
            'returned':row['ranked'],'original_labels_unchanged':True,'independent_review':'pending',
            'trace_intent':traces[id]['intent'],'trace_color':traces[id]['parsed_query'].get('color')})
    reviewed=read('review-proposals-v1.json');reviewed.update(version='6B-review-proposals-v2',live_failure_analysis=failures,
        proposed_label_additions={'p6-056':{'cab1d97c-88c8-4f4e-8de7-2b7d575197b7':{'grade':2,'status':'pending_independent_review','evidence':'Black Drive public description explicitly co giãn; active in-stock variants.'}}})
    (OUT/'review-proposals-v2.json').write_text(json.dumps(reviewed,ensure_ascii=False,indent=2),encoding='utf-8')
    tests={}
    for name in ('chatbot','search','gateway','recommendation','harness'):
        suites=ET.parse(OUT/f'tests-{name}.xml').getroot().findall('testsuite')
        tests[name]={k:sum(int(s.get(k,0)) for s in suites) for k in ('tests','failures','errors','skipped')}
    preserved={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in read('preserved.json').items()}
    c10=performance['enhanced']['10'];cards=[card for row in smoke['runs'] for card in row['cards']]
    gates={'dependencies_ready':True,'frozen_artifacts_preserved':all(preserved.values()),'regressions_pass':all(not t['errors'] and not t['failures'] for t in tests.values()),
        'independent_review':'pending_0_of_108','reviewed_recall_at_10':'pending','reviewed_task_success':'pending',
        'development_c10_episode_p50_le_500_ms':c10['episode_end_to_end']['p50_ms']<=500,
        'development_c10_episode_p95_le_1000_ms':c10['episode_end_to_end']['p95_ms']<=1000,
        'development_c10_read_tool_p50_le_500_ms':c10['read_tool_wall_time_per_turn']['p50_ms']<=500,
        'development_c10_read_tool_p95_le_1000_ms':c10['read_tool_wall_time_per_turn']['p95_ms']<=1000,
        'development_c10_throughput_ge_15_episodes_s':c10['throughput_episodes_s']>=15,
        'development_throughput_regression_le_15_percent':all(v['throughput_change_percent']>=-15 for v in paired.values()),
        'warm_load_errors_below_1_percent':all(performance[m][str(c)]['technical_error_rate']<.01 for m in performance for c in (1,5,10)),
        'baseline_full_quality_errors_below_1_percent':scores['baseline']['all']['technical_error_episodes']/108<.01,
        'same_variant_oracle_violations_zero':sum(len(r['filter_violations']) for r in data['runs'])==0,
        'external_ai_calls_zero':data['external_llm_calls']==0 and attempts==0 and not data['outbound_guard_violations'],
        'real_sse_done':all(r['stream_done'] and r['stream_errors']==0 for r in smoke['runs'] if r['stream']),
        'product_card_links_and_prices':bool(cards) and all(c['slug_valid'] and c['price_valid'] for c in cards),
        'isolated_canary_stopped':rollback['canaryListeningBefore'] and not rollback['canaryListeningAfter'],
        'original_instance_health_and_runtime_flag':'pending_original_8002_already_stopped',
        'production_sla_approved':False}
    report={'phase':'6B - Live Validation & Canary Acceptance','generated_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'activation_readiness':'BLOCKED','production_activation_recommended':False,
        'decision_reason':['Independent labels and reviewed quality gates are pending.',
            'Original 8002 instance was absent before testing; its health/runtime flag rollback gate cannot be claimed.',
            'Eight enhanced quality cases remain unsatisfied under unchanged labels; one has a concrete proposed label omission.',
            'Baseline full-quality evaluation produced 11 Search 503s; cause remains unconfirmed after bounded read-only reproduction.',
            'Concurrency-10 episode P50 exceeds the optional 500ms development target; read-tool and full episode measurements are distinguished.'],
        'authorization':{'explicit_user_reply':'Cho phép live và canary theo phạm vi trên','max_synthetic_chat_turns':1500,
            'used_chat_turns':read('request-budget.json')['used_chat_turns'],'concurrency':[1,5,10],'repetitions':5,
            'production_sla':False,'external_ai_allowed':False},
        'preflight':{'initial':read('preflight-initial.json'),'ready':read('preflight-ready.json'),'final':read('preflight-final.json'),
            'note':'Preflight scripts only observe state; workload_started/canary_started false fields refer to that script, not the full phase.'},
        'catalog_health_diagnosis':{'before':'DB UP, Rabbit DOWN with AmqpConnectException; Docker engine/broker not running.',
            'action':'Started installed Docker Desktop; existing dungquyenhai RabbitMQ/Redis containers auto-started. No health checks disabled.',
            'after':'Catalog /actuator/health 200 with db/rabbit UP; Search readiness 200.',
            'evidence':'tmp/phase6b/preflight-catalog-before-broker.json'},
        'independent_evaluation':{'completed':0,'required':108,'status':'pending','frozen_labels_changed':False,'new_review_proposal':'tmp/phase6b/review-proposals-v2.json',
            'rescore':'Both baseline and enhanced scored against the same unchanged frozen version 1. No proposed correction silently applied.'},
        'live_benchmark':{'status':data['status'],'graph_runs':len(data['runs']),'warm_episodes':len(warm),'episodes_per_configuration_concurrency':110,
            'workload':'22 predeclared development episodes, 25 chat turns; identical timeout/warmup, AB/BA five repetitions; no HTTP transport mocks.',
            'scope':'Real LangGraph and network Search/Catalog; in-process Graph latency excludes client HTTP ingress. Canary separately measures actual HTTP/SSE.',
            'performance':performance,'paired_common_success':paired,'provisional_quality':scores,
            'catalog_snapshots':data['snapshots'],'raw':'tmp/phase6b/live-results.json',
            'cold_starts':'First observations share one process; controlled cold process/DB starts remain unmeasured.',
            'uncertainty':'110 repeated episodes per configuration/concurrency on one development machine. P99 has sparse tail support; repeated queries are not independent representative customer traffic. No production SLA inference.',
            'resources':{'minimum_free_ram_gib':min(r['available_gib'] for r in data['resources']),'peak_benchmark_rss_mib':max(r['rss_mib'] for r in data['resources']),
                'system_cpu_percent_sample_range':[min(r['system_cpu_percent'] for r in data['resources']),max(r['system_cpu_percent'] for r in data['resources'])],
                'limitations':'CPU/RAM sampled at stage/case boundaries, not continuous system/dependency peaks; CPU core-percent refers to benchmark process only.'}},
        'performance_analysis':{'facts':['At concurrency 1 enhanced completes many more successful tasks, including fresh Catalog hydration, than baseline. Mixed-cohort throughput is not equal-work proof.',
            'Report paired common-success cases separately; low baseline latency on empty/failed answers is not a customer success.',
            'Search Server-Timing separates DB pool acquisition from search function time; HTTP pool acquisition measured inside httpcore.',
            'Search DB timing includes remote pooler/network roundtrip and SQL; residual HTTP time is not a pure network measurement.',
            'Catalog has HTTP wall timings only; Catalog DB pool wait and SQL breakdown are unmeasured.',
            'Full-quality baseline had 11 Search HTTP503 failures while repeated warm load had zero HTTP errors. No generation model was called.'],
            'quality_http_error_reproduction':{'sql_select_calls':48,'errors':0,'conclusion':'Transient API/pooler failure cause not confirmed. Read-only direct SQL did not reproduce; do not present a guessed prepared-statement cause as fact.'}},
        'retrieval_vs_generation_failures':failures,
        'freshness':{'before_canary':before,'after_canary':after,'catalog_product_and_variant_fingerprints_equal':before['catalog']==after['catalog'],
            'search_fingerprints_equal':before['search']==after['search'],'measurement_window':'DB/index fingerprints cover after load/before canary through after rollback; full Catalog API fingerprints also cover before/after benchmark.',
            'no_index_writes':'No Search worker, model embedding/index jobs or migrations started; allowlisted search handlers issue SELECTs. No claim of a before-load raw index fingerprint.',
            'known_limits':'This 36-product index has no current missing/inactive/version mismatches. Existing fixture proofs for missing/inactive/>80 remain relevant; live sync lag unmeasured.'},
        'canary':{'smoke':'tmp/phase6b/canary-smoke.json','metrics':'tmp/phase6b/canary-metrics.txt','chat_requests':26,'latest_smoke_requests':len(smoke['runs']),
            'stream_requests_latest':sum(r['stream'] for r in smoke['runs']),'product_cards_checked':len(cards),
            'client_ttft':percentiles([r['client_ttft_ms'] for r in smoke['runs'] if r['client_ttft_ms'] is not None and not r['injected_fault']]),
            'client_end_to_end':percentiles([r['end_to_end_ms'] for r in smoke['runs'] if r['stream'] and not r['injected_fault']]),
            'ttft_note':'First nonempty deterministic SSE chunk over network, not LLM token TTFT; no Cloud LLM benchmark performed.',
            'config':smoke['health']['/canary/config'],'health':smoke['health'],'audit':smoke['audit'],
            'faults':'Timeout/connect errors injected in isolated canary only; handled without fabricated products. Not genuine provider outages.',
            'authorization':'Synthetic spoofed roles/invalid JWT and cancel/cart/order requests invoked no restricted tools. This verifies the read-only canary boundary, not full sales-service authorization.',
            'history':'No DB/Redis configured; save/trace persistence replaced with no-op in the isolated helper. No business-write tools exposed.',
            'rollback':rollback},
        'security':{'external_ai_calls':data['external_llm_calls']+attempts,'outbound_guard_violations':len(data['outbound_guard_violations']),
            'models_loaded_or_downloaded':False,'active_embedding_provider_or_index_migrated':False,'migrations_or_business_data_updates':False,
            'database_readonly_caveat':data['metadata_correction'],'write_prevention':'Read-only HTTP allowlist + write/order tools removed + history disabled + no outbox/index workers/migrations. Pooler startup parameter alone is insufficient.',
            'diagnostics':'Product/index diagnostics explicitly SET TRANSACTION READ ONLY and verify transaction_read_only=on; bounded SELECT reproduction also explicitly SET TRANSACTION READ ONLY.',
            'exported_artifact_secret_check':read('security-output-check.json') if (OUT/'security-output-check.json').exists() else {'status':'pending'}},
        'regression_tests':{'suites':tests,'total':sum(t['tests'] for t in tests.values()),'not_claimed':['Java Catalog/Identity/Sales suites','Frontend end-to-end','Full production traffic'],
            'warnings':'Existing Starlette/AnyIO and Recommendation Pydantic alias warnings.'},
        'preserved_artifacts':preserved,'acceptance_gates':gates,
        'remaining_risks':['Independent reviewer absent; developer label evidence is not gold.',
            'Price-range connector đến can be mistaken for BLACK; named-first-turn detail routing and greeting handling need a separately scoped fix.',
            'Football wording validation false negatives and typo support remain incomplete.',
            'Catalog colorFamily absent in all 178 indexed variants; verified read-time compatibility retained.',
            'Read-only startup URL option is ignored by pooler; use verified transaction enforcement for future stronger DB isolation.',
            '11 baseline Search503s require diagnostics that capture safe SQLSTATE/class at the live failure point in a separately approved change.',
            'Controlled cold starts, live event delay, larger candidate windows and original-instance health remain unverified.'],
        'recommended_next_phase':['Independent reviewer approves versioned labels, especially p6-056, before final quality acceptance.',
            'Separately scope targeted parser/intent/fact-validation fixes and safe Search failure telemetry; do not weaken same-variant/fresh-Catalog checks.',
            'Re-run affected regression/quality cases and approved development gates, then verify rollback against an actually running original instance.'],
        'execution_stopped_at_phase6b':True,'production_flag_activated':False}
    (ROOT/'docs/retrieval-phase6b-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'readiness':report['activation_readiness'],'tests':report['regression_tests']['total'],'used_turns':report['authorization']['used_chat_turns'],
        'c10_enhanced':{k:c10[k] for k in ('episode_end_to_end','read_tool_wall_time_per_turn','throughput_episodes_s')},'paired':paired,'gates':gates}))


if __name__=='__main__':run()
