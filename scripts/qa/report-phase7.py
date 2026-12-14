"""Assemble Phase7 evidence. Offline tests never stand in for live/cloud results."""
import datetime,hashlib,json,os,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase7'


def read(path):return json.loads((ROOT/path).read_text(encoding='utf-8-sig'))


def run():
    preflight=read('tmp/phase7/preflight.json');cloud=read('tmp/phase7/cloud-plan.json');fixture=read('tmp/phase7/fixture-replay.json')
    preserved={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==sha for name,sha in read('tmp/phase7/preserved.json').items()}
    tests={}
    for name in ('chatbot','search','gateway','recommendation'):
        suites=ET.parse(OUT/f'tests-{name}.xml').getroot().findall('testsuite')
        tests[name]={k:sum(int(s.get(k,0)) for s in suites) for k in ('tests','failures','errors','skipped')}
    scores={}
    for split in ('development','held_out'):
        rows=[r for r in fixture['runs'] if r['phase']=='quality' and r['mode']=='enhanced' and r['split']==split]
        scores[split]={'cases':len(rows),'passed':sum(r['task_success'] for r in rows),'failed_ids':[r['id'] for r in rows if not r['task_success']]}
    live_plan={'status':'BLOCKED','approved':False,'purpose':'Post-fix retrieval only, before any cloud calls.',
        'required_free_ram_gib':preflight['minimum_set']['minimum_available_ram_gib_before_start'],
        'dependencies':preflight['minimum_set']['required'],'excluded':preflight['minimum_set']['not_required'],
        'isolation':'New loopback canary8012, non-persistent sessions, read-only product tools, external LLM disabled. Do not alter8002, workers, embeddings, migrations or business data.',
        'proposed_max_synthetic_chat_turns':200,'proposed_concurrency':[1,2],
        'sequence':['Explicit approval and healthy dependencies/resource preflight.',
            'Small smoke of price range, color-bearing model name, explicit color, comparison, recommendation, no-result and multi-turn references.',
            'Identical baseline/enhanced workload and warmup; small alternating AB/BA repetitions at concurrency1, then2 only if stable.',
            'Record live Catalog snapshots, Graph/tool/HTTP and actual SSE/client timings, error rate, throughput, CPU/RAM, cards and same-variant checks.',
            'Stop only owned canary; verify original instance state and index/business fingerprints.'],
        'execution_note':'Proposal only; no approval record or live workload created. Existing harnesses require the approved Phase7 limits and fresh preflight before execution.'}
    (OUT/'live-plan.json').write_text(json.dumps(live_plan,indent=2),encoding='utf-8')
    stages={'resources':{'status':preflight['resource_stage'],'evidence':'tmp/phase7/preflight.json'},
        'search503_diagnosis':{'status':'BLOCKED','reason':'Search/Catalog/Docker stopped; current pool/DB/embedding readiness and SQLSTATE cannot be observed. Historical cause remains unresolved.'},
        'live_retrieval':{'status':'BLOCKED','reason':'Insufficient startup RAM; no Phase7 execution approval or healthy dependencies.'},
        'independent_review':{'status':'BLOCKED','reason':'No independent decisions, frozen labels retained.'},
        'provider_readiness':{'status':'BLOCKED','reason':'Neither provider key is present; remote key/model availability unverified and pricing unset.'},
        'cloud_benchmark':{'status':'BLOCKED','reason':'No valid key, Phase7 provider/payload/budget approval, or reviewed official pricing.'},
        'routing_integration':{'status':'CONDITIONALLY READY','reason':'Opt-in source and simulated full-Graph/SSE tests pass; real model quality and latency unmeasured.'},
        'failure_fallback':{'status':'CONDITIONALLY READY','reason':'Simulated provider/business failure coverage passes; no real fault/load experiment performed.'},
        'regressions':{'status':'READY','reason':'Relevant four-service regression suites pass; no production inference.'},
        'production_activation':{'status':'BLOCKED','reason':'Mandatory live/cloud/review/rollback and application spend-admission gates remain incomplete.'}}
    report={'phase':'7 - Live Validation & Cloud LLM Integration','generated_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'activation_readiness':'BLOCKED','production_activation_recommended':False,'stages':stages,
        'resource_preflight':preflight,
        'search503_diagnosis':{'root_cause':'unresolved','new_live_reproduction':False,'historical':'Phase6B full baseline quality pass observed11 Search503s; bounded direct read-only SQL did not reproduce.',
            'safe_diagnostics_present':'Fixed embedding/retrieval stage, bounded exception class and validated SQLSTATE, without exception message or customer query.',
            'pool_state':'Not observable while service is stopped. Existing Search pool defaults min1/max6, acquisition timeout3s; Chatbot HTTP pool max20/keepalive10.',
            'database_connectivity':'not_rechecked_service_off','embedding_provider_availability':'not_rechecked_no_model_load',
            'next_evidence':'Capture actual safe class/SQLSTATE on a reproduced failure before changing DB prepare/pooling/retry behavior.',
            'retries_or_timeouts_increased':False,'speculative_fix_applied':False},
        'live_retrieval_validation':{'status':'BLOCKED','executed':False,'synthetic_chat_turns':0,'client_ttft_ms':None,
            'p50_ms':None,'p95_ms':None,'throughput':None,'errors':None,'plan':'tmp/phase7/live-plan.json',
            'note':'Fixture regression values and historical Phase6B latency are not post-integration live measurements.'},
        'independent_review':{**preflight['independent_review'],'frozen_labels_changed':False,
            'p6_056':'Existing v2 proposal: Black Drive description explicitly co giãn, while frozen expected set lists Navy Flex only; independent decision pending.',
            'p6_046':'Coblta Ride typo remains unresolved; no unrestricted fuzzy product substitution.',
            'cloud_evaluation_blocked_by_review_alone':False},
        'provider_readiness':{'providers':preflight['providers'],'configured_fast_target':preflight['configured_fast_target'],
            'model_note':'This is the configured fast route, not a measured speed/small-model classification or a new model recommendation.',
            'remote_availability':'not_verified_no_api_call','supported_model_configuration':'Adapter accepts configured model strings; actual provider support not verified.',
            'adapters_preserved':['OpenAI','Anthropic'],'streaming':'Both existing adapters retained; simulated SSE/usage contracts tested.',
            'timeout_and_retry':'Existing shared12s request budget,5s attempt,3s TTFT/idle defaults, max3 attempts and1 retry/model remain unchanged.',
            'fallback':'Existing approved-target list retained; the proposed Anthropic benchmark locks to one model/provider, no cross-provider fallback.',
            'payload_policy':'Allowlisted public product projection and synthetic queries/history for benchmark. No customer/order data, credentials, raw quantities, source identifiers or internal attributes.',
            'runtime_privacy_scope':'Shopping projection plus existing public-payload and privacy guards fail closed on detected sensitive data. This is not a certification of arbitrary future customer input.'},
        'cloud_benchmark':{'status':cloud['status'],'prepared_cases':len(cloud['payloads']),'plan':'tmp/phase7/cloud-plan.json',
            'script':'scripts/qa/benchmark-phase7-cloud.py','executed':False,'network_requests':0,'inference_requests':0,
            'proposed_budget':cloud['proposed_budget'],'budget_approved':False,
            'coverage':['Vietnamese','search','recommendation','comparison','size','multi-condition','multi-turn','no-result','streaming',
                'tool-selection diagnostic','ambiguity','unsupported claims','complex requirements','synthetic prompt injection'],
            'sequence':'Model availability -> token-counted smoke -> concurrency1 -> concurrency2 only after technical and machine-quality stability.',
            'schema_difference':'Prepared oracle harness uses the existing Phase4 four-field JSON. Opt-in application synthesis uses products-only structured assertions; they are distinct evaluations.',
            'human_review':'Fluency, recommendation value and unsupported prose require independent answer review; exact structured checks alone are insufficient.'},
        'model_routing':{'experimental_flag':'LLM_SHOPPING_SYNTHESIS_ENABLED','default':False,'activated_on_running_service':False,
            'new_path':'After enhanced fresh-Catalog tools succeed, opt-in recommendation/comparison/complex shopping can use one configured fast model. Simple search, greetings, private actions, empty/errors/clarification remain templates.',
            'bounded_output':'Model selects/orders products, a same-variant price/size/color/availability tuple and verified feature codes. Malformed or unsupported assertions use existing verified templates.',
            'renderer':'Only validated assertions are rendered; arbitrary model prose is not shown. This enables bounded evidence selection, not unrestricted model-written conversation.',
            'tool_calls':'Full mocked LangGraph test observes one generation attempt and zero tool-selection calls for a known recommendation intent.',
            'streaming_tradeoff':'Provider SSE is consumed inside the existing adapter/router. New shopping branch buffers until the full structured response is checked, then emits validated text via existing SSE/cards.',
            'ttft':'Provider first-token time and customer first-visible-text time must be measured separately; buffering can increase client TTFT. No latency improvement claimed.',
            'local_llm_routing_added':False,'retrieval_rules_expanded':False},
        'token_and_cost_analysis':{'actual_input_tokens':None,'actual_output_tokens':None,'actual_cost_usd':None,
            'actual_external_ai_calls':0,'proposed_max_input_per_attempt':2500,'proposed_max_output_per_attempt':384,
            'proposed_max_attempts':32,'proposed_max_http_requests':70,'proposed_spend_ceiling_usd':1,
            'pricing':'Unset/unverified; no invented price or model availability. Execution requires reviewed official rates.',
            'accounting':'Existing provider usage + metrics preserved; guarded runner token-counts before dispatch and reserves the full token ceiling, retaining failed-attempt reservations.',
            'application_budget_gap':'Runtime retains time/attempt/output caps and optional usage-based cost telemetry. Per-request USD admission is not implemented in the general application path; benchmark spend reservation is not a production spend control.'},
        'failure_and_fallback':{'environment':'Offline pytest with mocked providers/business tools/HTTP transports; no live vendor outage claims.',
            'tested':['Provider timeout','Rate limiting','Provider unavailable','Authentication/invalid configuration','Malformed structured output',
                'Partial stream interrupted/closed','Search unavailable','Catalog unavailable','Private payload blocked',
                'Mixed-variant or invented price/product/stock/feature rejected','Missing provider returns template','Flag off rollback',
                'Actual Graph orchestration and ASGI SSE/cards with mock provider','Smoke and post-smoke quality failures prevent concurrency escalation'],
            'real_network_sse_test_this_phase':False,'partial_invalid_content_published_in_new_branch':False,
            'limits':'No claim of provider reliability, natural-language superiority, production groundedness or load stability from mocks.'},
        'regression_tests':{'suites':tests,'total':sum(t['tests'] for t in tests.values()),'new_phase7_tests':33,
            'tested':['Chatbot','Search','Gateway','Recommendation'],'not_tested':['Catalog/Identity/Sales Java suites','Frontend browser E2E','Real cloud providers','Live Search/Catalog'],
            'warnings':'Existing Starlette/AnyIO and Recommendation Pydantic alias warnings.'},
        'fixture_replay':{'runs':len(fixture['runs']),'external_llm_calls':fixture['cloud_calls'],'enhanced_by_split':scores,
            'filter_oracle_violations':sum(len(r['filter_violations']) for r in fixture['runs']),
            'scope':'Frozen lexical/HTTP mock fixtures, with new synthesis flag off. Not live retrieval or actual cloud output quality.'},
        'preserved_phase6c_and_frozen_artifacts':preserved,
        'deployment_readiness':{'status':'BLOCKED','original8002_changed':False,'canary_started':False,'services_started_or_restarted':False,
            'external_ai_requests':0,'production_flags_activated':False,'business_data_writes':0,'active_index_migrated':False,'local_models_loaded':False,
            'architecture':'Spring Boot, LangGraph, Search API, provider adapters, authentication, fresh Catalog/same-variant, metrics/OTel and streaming/card endpoints retained.'},
        'remaining_blockers':['Insufficient RAM to start the stopped dependency set safely.',
            'Phase7 stopped-dependency/live workload approval is not yet recorded; resource prerequisites currently fail.',
            'No OpenAI/Anthropic key; model availability and official pricing unverified.',
            'No explicit Phase7 provider/payload/token/cost budget approval.',
            'Search503 cause cannot be confirmed while service is stopped.',
            'Independent relevance/answer review and original-instance health/rollback gates pending.',
            'Real integration benchmark, buffered customer TTFT and synthesis value/cost remain unmeasured.',
            'Production application USD admission remains a separate safety gate.']}
    destination=ROOT/'docs/chatbot-phase7-report.json'
    destination.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    secret_values=[value for key,value in os.environ.items() if len(value)>=12 and any(
        word in key.upper() for word in ('PASSWORD','SECRET','TOKEN','API_KEY','DATABASE_URL','DB_WRITE_URL'))]
    artifacts=[destination,*OUT.glob('*.json'),*OUT.glob('*.xml')]
    matches=[str(path.relative_to(ROOT)) for path in artifacts if any(value in path.read_text(encoding='utf-8-sig') for value in secret_values)]
    report['exported_secret_check']={'status':'failed' if matches else 'passed' if secret_values else 'not_run_no_configured_values',
        'files_checked':len(artifacts),'configured_values_checked':len(secret_values),'matched_files':matches}
    destination.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if matches:raise RuntimeError('Artifact secret scan failed; do not print matched values')
    print(json.dumps({'readiness':report['activation_readiness'],'tests':report['regression_tests']['total'],
        'fixture':scores,'preserved':all(preserved.values()),'cloud_calls':0,'secret_scan':report['exported_secret_check']['status']}))


if __name__=='__main__':run()
