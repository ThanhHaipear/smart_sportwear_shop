"""Assemble measured fixture evidence without substituting it for live results."""
import collections,datetime,hashlib,importlib.util,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];folder=ROOT/'tmp/phase6'
def read(name):return json.loads((folder/name).read_text(encoding='utf-8-sig'))
data=read('fixture-evaluation-final.json');freshness=read('freshness.json');preflight=read('preflight.json');metadata=read('metadata.json')
manifest=json.loads((ROOT/'services/search-service/evaluation/phase6/manifest.json').read_text())
cases={}
for file in ('development.json','held-out.json'):
    cases.update({c['id']:c for c in json.loads((ROOT/'services/search-service/evaluation/phase6'/file).read_text(encoding='utf-8'))['cases']})
spec=importlib.util.spec_from_file_location('evaluation',ROOT/'services/search-service/scripts/evaluate_text_embeddings.py')
evaluation=importlib.util.module_from_spec(spec);spec.loader.exec_module(evaluation)
def stats(values):
    import math
    values=sorted(values)
    if not values:return {'count':0,'p50_ms':None,'p95_ms':None,'p99_ms':None}
    return {'count':len(values),**{f'p{p}_ms':values[math.ceil(p/100*len(values))-1] for p in (50,95,99)}}
quality={};cohorts={};paired={};profiles={}
warm=[r for r in data['runs'] if r['phase']=='warm']
for mode in ('baseline','enhanced'):
    quality[mode]={}
    for split in ('development','held_out'):
        rows=[r for r in data['runs'] if r['phase']=='quality' and r['mode']==mode and r['split']==split]
        scored=[{'ranked':r['ranked'],'relevant':cases[r['id']]['eligible_relevance']} for r in rows]
        quality[mode][split]={**evaluation.quality(scored,10),'recall@5':evaluation.quality(scored,5)['recall@5'],
           'task_successes':sum(r['task_success'] for r in rows),'cases':len(rows),
           'filter_violations':sum(len(r['filter_violations']) for r in rows),
           'negative_cases':sum(not r['relevant'] for r in rows),
           'correct_empty':sum(not r['ranked'] for r in rows if not r['relevant'])}
    part=[r for r in warm if r['mode']==mode]
    cohorts[mode]={}
    for group in sorted({r['group'] for r in part}):
        group_rows=[r for r in part if r['group']==group]
        cohorts[mode][group]={'all':stats([r['elapsed_ms'] for r in group_rows]),
          'successful':stats([r['elapsed_ms'] for r in group_rows if r['task_success']]),
          'task_success_rate':sum(r['task_success'] for r in group_rows)/len(group_rows)}
    values=collections.defaultdict(list)
    for row in part:
        for profile in row['profiles']:
            for name,value in profile.get('timings_ms',{}).items():values[name].append(value)
    profiles[mode]={key:stats(v) for key,v in values.items()}
    profiles[mode]['scope']='Enhanced request stages only; baseline Graph/profile stages not instrumented with a request-facts context.'
for concurrency in (1,5,10):
    part=[r for r in warm if r['concurrency']==concurrency]
    base={r['id'] for r in part if r['mode']=='baseline' and r['task_success']}
    enhanced={r['id'] for r in part if r['mode']=='enhanced' and r['task_success']}
    ids=base&enhanced
    paired[str(concurrency)]={'common_success_case_ids':sorted(ids),
      **{mode:stats([r['elapsed_ms'] for r in part if r['mode']==mode and r['id'] in ids]) for mode in ('baseline','enhanced')}}
aggregate={}
for mode in ('baseline','enhanced'):
    aggregate[mode]={}
    for c in (1,5,10):
        rows=[r for r in warm if r['mode']==mode and r['concurrency']==c]
        stages=[s for s in data['stages'] if s['mode']==mode and s['concurrency']==c]
        aggregate[mode][str(c)]={**data['summaries'][mode][str(c)],
          'throughput_requests_s':len(rows)/sum(s['wall_seconds'] for s in stages),
          'mean_cpu_core_percent':sum(s['cpu_core_percent'] for s in stages)/len(stages),
          'error_rate':sum(r['errors']>0 for r in rows)/len(rows),
          'search_calls_per_request':sum(sum(h['service']=='search' for h in r['http']) for r in rows)/len(rows),
          'catalog_calls_per_request':sum(sum(h['service']=='catalog' for h in r['http']) for r in rows)/len(rows)}
phase5=json.loads((ROOT/'docs/retrieval-phase5-report.json').read_text(encoding='utf-8'))
preserved=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==value for p,value in read('phase5-preserved.json').items())
corpus_unchanged=hashlib.sha256((ROOT/'services/search-service/evaluation/phase3/corpus.json').read_bytes()).hexdigest()==manifest['corpus_sha256']
schema=preflight.get('catalog_schema',[])
variants=[r['column'] for r in schema if r['table']=='product_variants']
reviewed_failures=[{'id':r['id'],'group':r['group'],'uncertain':bool(cases[r['id']].get('uncertainty'))}
    for r in data['runs'] if r['phase']=='quality' and r['mode']=='enhanced' and not r['task_success']]
report={
 'phase':'6 - Retrieval Validation, Performance Stabilization & Controlled Rollout',
 'generated_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
 'status':'preparation_completed_activation_blocked_live_validation',
 'activation_readiness':'blocked','activation_recommended':False,
 'summary':{'external_api_calls':0,'external_llm_calls':0,'local_models_downloaded_or_loaded':False,
    'active_index_migrated':False,'production_flags_activated':False,'existing_services_restarted':False,
    'real_database_writes':0,'phase5_artifacts_preserved':preserved,'automated_tests_passed':433,
    'frozen_evaluation_cases':108,'fixture_graph_runs':len(data['runs']),'live_load_requests':0,'canary_started':False},
 'execution_scope':{'user_authorized_stopped_dependencies':True,
    'dependency_startup':'Only previously stopped Search/Catalog were started, with Catalog migrations/events disabled and read-only datasource.',
    'resource_observation':preflight['available_ram_gib'],
    'latest_user_decision':'Finish fixtures; mark live load/canary deferred due to resource constraints.',
    'later_ram_recovery':'Canary preparation later observed more RAM, but elapsed time/resources were not treated as renewed execution approval.',
    'cleanup':read('cleanup.json'),'preexisting_processes_stopped':False},
 'phase5_validation':{'method':'Verified retained artifacts/hashes and included all original tests in the current suites; no new live Phase 5 load run.',
    'archived_test_count':phase5['tests']['total'],
    'archived_original_recall':phase5['reviewed_original_retrieval']['claim'],
    'archived_graph_quality':phase5['graph_quality'],
    'archived_latency_throughput_changes':phase5['performance']['relative_changes'],
    'http_calls_per_warm_stage_before_after':[[d['concurrency'],d['http_requests_before'],d['http_requests_after']] for d in phase5['performance']['relative_changes']],
    'incompatible_scores_not_compared':'Phase 5 live reviewed-original results are not compared numerically with the Phase 6 surrogate fixture dataset.'},
 'dataset':{'cases':108,'development':72,'held_out':36,'independent_human_gold':False,
    'review_status':'All labels are developer proposals, including uncertain typo/suitability judgments; worksheet review fields remain empty.',
    'frozen_before_tuning':True,'same_corpus':True,'corpus_unchanged':corpus_unchanged,
    'manifest':'services/search-service/evaluation/phase6/manifest.json',
    'development':'services/search-service/evaluation/phase6/development.json',
    'held_out':'services/search-service/evaluation/phase6/held-out.json',
    'worksheet':'services/search-service/evaluation/phase6/independent-review.csv',
    'groups':manifest['groups'],'evidence':'Public descriptions, explicit material/fit and variant tuples per judgment; semantic relevance separated from final eligibility.'},
 'confirmed_fixes':['Futsal/indoor-football terminology follows the existing football taxonomy and verified product text.',
    'Warmth aliases require explicit giữ nhiệt/giữ ấm text, not material-only performance inference.',
    'Accentless bottle/category words use reviewed aliases while preserving exact model names; no index folding or fuzzy model guessing.',
    'Bounded recovery can find stale price/size candidates; current stock and every mandatory constraint remain checked on the same Catalog variant.',
    'Request-scoped fresh facts/parses reduce redundant work without cross-request price/stock reuse.',
    'Template-only replies skip unused LLM context/prompt/history construction.',
    'Negative source feature statements are not treated as positive evidence in covered patterns.'],
 'catalog_metadata_root_cause':{'actual_schema_inspection':preflight['schema_inspection'],
    'variant_columns':variants,'has_color_label_column':'color_label' in variants,'has_color_family_column':'color_family' in variants,
    'database_value_diagnosis':'No color_family column exists; this is not a report of a present column containing missing DB values.',
    'repository_projection':'Both single/batch readers explicitly assign null colorFamily.',
    'dto_mapping':'Search CatalogVariant maps colorFamily to optional color_family; the null is preserved, not dropped by a missing alias.',
    'current_search_metadata':metadata,'read_time_mapping_retained':True,
    'source_fix_proposal':['Derive only confirmed exact canonical labels in a separately tested Catalog projection change.',
       'Test both batch/single contracts; leave ambiguous or conflicting labels unresolved.',
       'Retain read-time compatibility; do not backfill derived Search metadata or write schema without approval.'],
    'changes_performed':'None to Java/schema/rows/index metadata.'},
 'freshness_evaluation':freshness,
 'fixture_quality_only':{'scores':quality,'enhanced_unsatisfied_cases':reviewed_failures,
    'scope':'Python lexical surrogate and frozen Catalog only; not live SQL ranking, independent gold or production task accuracy.',
    'filter_violations_all_runs':sum(len(r['filter_violations']) for r in data['runs']),
    'groundedness_limit':'Exact fixture facts/regressions checked; independent answer and unsupported-claim review remains pending.'},
 'performance_stabilization':{'optimizations':['Per-request parse reuse with flag-sensitive keys and defensive copies.',
       'Per-request deduplicated Catalog hydration with concurrency-safe reuse and no cache across requests/turns.',
       'Skip prompt construction on template routes; preserve generation, budgets, streaming and fallback.'],
    'live_performance_result':None,'live_blocker':read('live-benchmark.json'),
    'fixture_interleaved_only':{'rounds':data['rounds'],'concurrency':[1,5,10],'samples_per_configuration_concurrency':66,
       'ordering':'AB/BA alternated across three repetitions','identical_fixture_snapshot':True,'equal_warmup':True,
       'aggregates':aggregate,'task_cohorts':cohorts,'equivalent_successful_cases':paired,
       'stage_profiles':profiles,'peak_process_rss_mib':data['peak_process_rss_mib'],
       'first_observations':[{'mode':r['mode'],'elapsed_ms':r['elapsed_ms']} for r in data['runs'] if r['phase']=='first_graph_process_observation']},
    'limitations':data['limitations']+['Fixture regressions/improvements are reported as local harness behavior; they do not resolve the Phase 5 live P50/throughput concern.',
       'Successful-task cohorts differ; paired common-success cases are reported separately.',
       'Connection-pool/network/real synchronization waits are unmeasured, not zero. Hydration lock time is not HTTP/DB pool time.'],
    'deployment_thresholds':{'successful_task_p95_ms':None,'minimum_throughput':None,'owner_decision_required':True}},
 'index_normalization_proposal':{'executed':False,'currently_required_for_confirmed_alias_fixes':False,
    'future_steps':['Keep original FTS/index and snapshot definitions.',
       'With separate approval, add a versioned normalized keyword representation; normalize query/document consistently.',
       'Backfill only with approved write access; evaluate identity, negation and business eligibility on reviewed held-out cases.',
       'Shadow/canary route with a rollback flag; retain old representation. Embedding dimensions/provider remain unchanged.']},
 'regression_tests':{'chatbot':366,'search':39,'gateway':17,'recommendation':11,'total':433,'new_phase6_tests':25,
    'tested':['Chatbot','Search Service','Gateway','Recommendation Service'],
    'not_claimed_tested':['Catalog Java test suite','Identity','Sales','Frontend'],
    'coverage':['Accent/thermal/futsal aliases','Stale price/size/stock and bounded truncation','Same-variant correctness',
       'Request reuse/isolation/flag rollback','Existing ambiguous/partial comparison and multi-turn cases',
       'Actual SSE handler/product cards with fixture backend in both flag states','Prompt-like descriptions and negative evidence',
       'Metadata-only logging with nested secret/customer-text checks'],
    'live_rollback_executed':False,'unit_flag_rollback_verified':True,
    'warnings':['Existing Starlette/AnyIO deprecation','Existing Recommendation Pydantic alias warnings']},
 'canary_preparation':{**read('canary-plan.json'),'started':False,'health_and_smoke_live_verified':False,
    'instructions':'chatbot-service/README.md — Phase 6','actual_configuration_names_verified_by_tests':True},
 'monitoring':{'existing_infrastructure':'Prometheus /metrics and existing OpenTelemetry/node spans retained.',
    'new_signals':['chatbot_retrieval_intelligence_enabled','chatbot_retrieval_events_total','chatbot_retrieval_stage_seconds_count/sum'],
    'event_definitions':{'recommendation_success':'Nonempty verified result proxy, not a human relevance score.',
       'validation_reject':'A candidate rejected by current Catalog/user constraints.',
       'hydration_wait':'Request-local reuse mutex wait, not network/connection pool latency.'},
    'privacy':'Central request/tool/evaluation logs now omit raw queries, user IDs, nested arguments and pending displays; bounded counters contain no customer labels.',
    'privacy_scope':'This is not a certification of every legacy domain log producer.',
    'checklist':['Track latency and tool spans per deployment flag','Track empty/recovery/validation rejects',
       'Track comparison resolution and recommendation result presence','Track errors/timeouts and external LLM calls; expected zero in canary',
       'Confirm live Search/Catalog readiness and define owner-approved latency/throughput limits before rollout']},
 'acceptance_gates':{'regressions_pass':True,'no_known_auth_or_same_variant_regressions_in_tested_scope':True,
    'external_calls_zero':True,'index_unchanged':True,'production_flag_default_false':True,
    'independent_review_complete':False,'live_performance_validated':False,'live_canary_streaming_validated':False,
    'deployment_thresholds_decided':False,'live_rollback_validated':False},
 'remaining_risks':['Live load and canary were explicitly deferred by the user; do not infer approval from recovered RAM.',
    'Catalog overall health was DOWN/503 during inspection; component details were not exposed, so the specific cause is not asserted.',
    'Independent human review and deployment thresholds are unresolved.',
    'Missing/inactive Search documents and candidate-window truncation remain false negatives.',
    'Vocabulary/identity matching is conservative; arbitrary typos and broader language remain incomplete.',
    'Fresh facts are reused only within a request, so updates inside that short request use its first read snapshot; transactional validation remains separate.',
    'Fixture lexical/ranking behavior and timing do not establish live Search or network performance.'],
 'recommended_next_phase':['Complete the independent review worksheet without overwriting frozen held-out data.',
    'When explicitly resumed, resolve dependency health and provision safe RAM, then run repeated live interleaved benchmarks on stable snapshots.',
    'Set successful-task latency and throughput gates with the deployment owner.',
    'Validate the isolated local canary, real SSE/product cards and live rollback before requesting production activation.']}
(ROOT/'docs/retrieval-phase6-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'readiness':report['activation_readiness'],'tests':433,'phase5_preserved':preserved,
                  'fixture_scores':quality,'live_benchmark_executed':False,'canary_started':False}))
