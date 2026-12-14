"""Report targeted fixes and fixture verification; no live performance claims."""
import datetime,hashlib,json,os,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase6c'


def read(path):return json.loads((ROOT/path).read_text(encoding='utf-8-sig'))


def score(data,mode,split=None):
    rows=[r for r in data['runs'] if r['phase']=='quality' and r['mode']==mode and (split is None or r['split']==split)]
    return {'cases':len(rows),'passed':sum(r['task_success'] for r in rows),'task_success_rate':sum(r['task_success'] for r in rows)/len(rows),
        'failed_ids':[r['id'] for r in rows if not r['task_success']]}


def run():
    before=read('tmp/phase6/fixture-evaluation-final.json');after=read('tmp/phase6c/fixture-evaluation.json')
    tests={}
    for name in ('chatbot','search','gateway','recommendation'):
        suites=ET.parse(OUT/f'tests-{name}.xml').getroot().findall('testsuite')
        tests[name]={k:sum(int(s.get(k,0)) for s in suites) for k in ('tests','failures','errors','skipped')}
    preserved={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in read('tmp/phase6b/preserved.json').items()}
    fixed=['p6-020','p6-028','p6-060','p6-065','p6-066','p6-108']
    assert all(next(r for r in after['runs'] if r['phase']=='quality' and r['mode']=='enhanced' and r['id']==id)['task_success'] for id in fixed)
    report={'phase':'6C - Targeted retrieval correctness fixes','generated_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'implementation_status':'targeted_fixes_verified_in_regression_and_fixture','activation_readiness':'BLOCKED','production_activation_recommended':False,
        'changes':[
            {'area':'price/color parsing','behavior':'Remove complete numeric facets before deriving implicit color. đến in price ranges no longer becomes BLACK. Actual requested black and excluded black remain effective.','cases':['p6-060','p6-065']},
            {'area':'football validation','behavior':'Accept explicit đá bóng alongside bóng đá/futsal evidence; retain gender, model identity, surface, fresh Catalog and same-variant checks.','cases':['p6-020','p6-028']},
            {'area':'intent routing','behavior':'Match mẫu reference tokens in accented/plain spellings without folding màu đỏ into mẫu đó; preserve action/order priorities and existing product references.','cases':['p6-066']},
            {'area':'greetings','behavior':'Standalone Chào shop/xin chào shop/hello shop is deterministic and bypasses tool-selection LLM. A greeting followed by a shopping request is not swallowed.','cases':['p6-108']},
            {'area':'Search failure diagnostics','behavior':'Preserve 503 response; log only fixed stage, bounded exception class and validated SQLSTATE. No exception message, traceback, query, filters, credentials or token.',
             'live_root_cause_identified':False,'new_runtime_telemetry_live_verified':False}],
        'fixture_validation':{'scope':'Real LangGraph with frozen Catalog/lexical HTTP MockTransport, not live PostgreSQL or performance evidence.',
            'before':{m:score(before,m) for m in ('baseline','enhanced')},'after':{m:score(after,m) for m in ('baseline','enhanced')},
            'enhanced_by_split':{s:score(after,'enhanced',s) for s in ('development','held_out')},
            'runs':len(after['runs']),'rounds':after['rounds'],'same_variant_filter_oracle_violations':sum(len(r['filter_violations']) for r in after['runs']),
            'external_llm_calls':after['cloud_calls'],'fixed_cases_verified':fixed,'labels':'Unchanged frozen version 1; developer proposals, no independent reviewer decisions.',
            'comparability':'Before/after fixture results use the same frozen data, oracle, interleaved workload and three repetitions. No new live latency/throughput claim.'},
        'regression_tests':{'suites':tests,'total':sum(v['tests'] for v in tests.values()),'new_tests':24,
            'tested':['Chatbot','Search','Gateway','Recommendation'],'not_claimed':['Java Catalog/Identity/Sales suites','Frontend end-to-end','Production traffic'],
            'notes':'Four-service count was 433 in Phase6 and is now 457. Phase6B 442 additionally included 9 harness tests, which are not counted as rerun here.',
            'warnings':'Existing Starlette/AnyIO and Recommendation Pydantic alias warnings.'},
        'live_validation':{'status':'blocked_resources_and_dependencies_stopped','chat_requests_after_fixes':0,
            'preflight':read('tmp/phase6c/preflight-initial.json'),
            'reason':'Only about2.05GiB RAM available before Docker and Java; all dependency ports closed and Docker engine off. Did not start the full dependency stack with this headroom.',
            'services_started_or_restarted':False,'original8002_changed':False,'canary_started':False,
            'previous_evidence':'docs/retrieval-phase6b-report.json remains historical; its live results do not measure these changes.'},
        'security_and_architecture':{'external_ai_calls':0,'local_models_loaded_or_downloaded':False,'embedding_or_index_migration':False,
            'business_database_writes':0,'frozen_labels_modified':False,'production_flag_activated':False,
            'preserved':['Spring Boot','LangGraph','Search API contracts','Provider abstraction','Timeout/retry/fallback','Streaming','OpenTelemetry'],
            'diagnostic_privacy_tests':'Both embedding/retrieval failures tested with valid, invalid and missing SQLSTATE; synthetic sensitive exception payloads absent from captured logs.'},
        'preserved_artifacts':preserved,
        'remaining_cases':[
            {'id':'p6-046','status':'unresolved_typo','reason':'Coblta Ride is not the exact Cobalt Ride model. No fuzzy identity guessing or invented product substitution added.'},
            {'id':'p6-056','status':'pending_independent_label_review','reason':'Black Drive public description explicitly says co giãn; current frozen expected set lists only Navy Flex. Existing v2 review proposal retained; no label silently corrected.'}],
        'acceptance_gates':{'regressions_pass':all(not t['errors'] and not t['failures'] for t in tests.values()),'frozen_artifacts_preserved':all(preserved.values()),
            'six_targeted_fixture_cases_pass':True,'independent_review':'pending','post_fix_live_quality':'pending','post_fix_live_performance':'pending',
            'search503_cause':'unconfirmed','original_instance_health_and_runtime_rollback_flag':'pending_original_already_stopped'},
        'next_steps':['When sufficient RAM is available, start only authorized stopped dependencies and re-run bounded live quality validation with external LLM disabled.',
            'Collect the safe Search error metadata if503 recurs before changing retry/pool behavior.',
            'Obtain independent versioned relevance review, especially p6-056.',
            'Evaluate a bounded typo/clarification design separately without substituting guessed product identities.']}
    destination=ROOT/'docs/retrieval-phase6c-report.json'
    destination.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    secret_values=[value for key,value in os.environ.items() if len(value)>=12 and any(
        word in key.upper() for word in ('PASSWORD','SECRET','TOKEN','API_KEY','DATABASE_URL','DB_WRITE_URL'))]
    artifacts=[destination,*OUT.glob('*.json'),*OUT.glob('*.xml')]
    matches=[str(path.relative_to(ROOT)) for path in artifacts if any(value in path.read_text(encoding='utf-8-sig') for value in secret_values)]
    report['security_and_architecture']['exported_artifact_secret_scan']={
        'status':'failed' if matches else 'passed' if secret_values else 'not_run_no_configured_values',
        'files_checked':len(artifacts),'configured_values_checked':len(secret_values),'matched_files':matches,
        'scope':'New Phase6C exported JSON/XML and final report; not a certification of historical logs.'}
    destination.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if matches:raise RuntimeError('Exported artifact secret scan failed; inspect matched filenames without exposing values')
    print(json.dumps({'tests':report['regression_tests']['total'],'fixture_before':score(before,'enhanced'),'fixture_after':score(after,'enhanced'),
        'frozen_preserved':all(preserved.values()),'readiness':report['activation_readiness']}))


if __name__=='__main__':run()
