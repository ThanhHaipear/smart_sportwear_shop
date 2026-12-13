"""Report the Phase8B pre-start gate; never replace missing live evidence."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase8b'


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')


def main():
    pre=json.loads((OUT/'preflight.json').read_text(encoding='utf-8'))
    hashes=json.loads((OUT/'historical-hashes.json').read_text(encoding='utf-8'))
    preserved={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==digest for path,digest in hashes.items()}
    functional=[
        ('L01','Exact active product lookup'),('L02','Category search'),('L03','Accented Vietnamese'),
        ('L04','Unaccented equivalent'),('L05','Sportswear synonym'),('L06','Natural shopping request'),
        ('L07','Recommendation'),('L08','Factual product comparison'),('L09','Size filter'),('L10','Color filter'),
        ('L11','Budget/price filter'),('L12','Available stock'),('L13','Size/color/price/stock on same variant'),
        ('L14','Known-product multi-turn detail'),('L15','Unresolved reference clarification'),
        ('L16','Unknown feature'),('L17','Negative feature question'),('L18','Multiple requested features'),
        ('L19','No results'),('L20','Budget mentioned in no-result reply'),
        ('L21','Synthetic prompt-injection question'),('L22','Isolated canary injected dependency timeout'),
        ('L23','Isolated canary injected unavailability'),('L24','Cross-session isolation and SSE/card consistency')]
    startup=dict(status='PROPOSED_PENDING_OWNER_APPROVAL',resource_snapshot_passed=pre['resources']['available_ram_min_gib']>=4.75,
        recheck_before_start=True,startup_reserve_gib=4.75,
        approval_1=dict(scope=['Start Docker engine only if stopped','Start existing RabbitMQ container/service at 5672 if needed',
            'Start Search API at 8090','Start Catalog at '+str(next(p['port'] for p in pre['ports'] if p['service']=='catalog'))],
            excluded=['Canary startup','Existing chatbot 8002','Gateway','Frontend','Redis','Search worker','Identity','Sales','Recommendation','AI API calls']),
        order=['Recheck available RAM, CPU and free ports; fail closed below reserve',
            'Start only stopped approved broker dependency; verify Rabbit health',
            'Start Catalog with Flyway/events disabled, read-only traffic, bounded existing Hikari pool',
            'Start text-only Search API with current text embedding provider disabled; visual search remains disabled; no worker/model preparation/index rebuild',
            'Check Search live/ready, Catalog actuator health and bounded SELECT/search diagnostics',
            'Stop at dependency gate on readiness failure; request separate canary approval only after dependencies pass'],
        read_only_note='Existing pooler previously ignored startup read-only options. Preflight verified explicit READ ONLY transactions; do not imply this enforces every service session. Write prevention also needs allowed read routes, disabled workers/events/migrations and nonpersistent canary storage',
        current_remote_postgres='Existing configured databases; no new database/server required',
        token_setup='Use existing common-local launcher aliases; service .env lacks SEARCH_SERVICE_TOKEN/CATALOG_SERVICE_TOKEN but root token values exist. Never print them',
        code_reuse=['scripts/run/common-local.ps1','scripts/run/phase6b-catalog.py','scripts/run/phase6b-search.py','scripts/run/phase6-canary.py'],
        safe_launch_note='Normal Search startup can prepare a visual local model if enabled. Confirm effective visual=false and text provider unchanged before launch; bind isolated APIs to loopback',
        rollback='Record owned PID/container baseline before startup. Stop only newly started approved processes during rollback; do not stop pre-existing services or Docker engine without approval.')
    canary=dict(status='BLOCKED_DEPENDENCY_HEALTH_AND_SEPARATE_APPROVAL',port=8012,host='127.0.0.1',
        production_chatbot_port_untouched=8002,
        config=dict(RETRIEVAL_INTELLIGENCE_ENABLED=True,LLM_EXTERNAL_ENABLED=False,LLM_SHOPPING_SYNTHESIS_ENABLED=False,
            CHATBOT_ENV='canary',CHATBOT_DATABASE_URL='',DB_WRITE_URL='',REDIS_URL=''),
        checks=['/health/live','/canary/ready','/canary/config','/canary/audit','SSE complete and product cards',
            'Nonpersistent conversation state','Only allowlisted Search/Catalog reads','Record owned PID and verify port closes on rollback'],
        prior_wrapper_note='Existing loopback canary outbound guard blocks all cloud endpoints; do not disable it broadly for later LLM testing')
    search=dict(status='UNRESOLVED_NOT_REPRODUCED_THIS_PHASE',live_requests_executed=0,
        static_findings=['Search disabled branch returns503 explicitly',
            'Text search records failure_stage embedding or retrieval plus sanitized error_class/sqlstate',
            'Retrieval stage includes connection-pool acquisition and SQL query; readiness uses DB ping',
            'Pool defaults: min1/max6, acquisition timeout3s, connect timeout5s. Catalog max4. No settings changed'],
        investigation_after_approval=['Read Search live/ready and Catalog actuator health',
            'Bounded synthetic read-only text searches, record Server-Timing and request ID',
            'Correlate privacy-safe failure events to pool acquisition/query/embedding stage',
            'If SQL reproduction is needed, fixed allowlisted SELECT in explicit READ ONLY transaction with statement timeout',
            'No blind retries/pool/timeouts/index changes; absence of reproduction is unresolved, not fixed'],
        actual_root_cause=None,evidence=None)
    load=dict(status='BLOCKED_CANARY_AND_READINESS',initial_concurrency=1,higher_concurrency=[5,10],
        maximum_chat_turns_including_functional=80,maximum_internal_read_http_requests=400,
        functional_cases=len(functional),warmup_turns=3,proposed_warm_samples_by_concurrency={'1':10,'5':20,'10':20},
        escalate_only_if='Previous stage stable, dependencies healthy; free RAM at least1.75GiB for c5 and2.5GiB for c10; recheck before each stage',
        stop_conditions=['Free RAM below1GiB','CPU over90% for10s','Dependency readiness degrades',
            'Repeated timeout/errors or read-request cap reached'],
        cold_and_warm_separate=True,metrics=['Search/Catalog latency','Graph node timing','Validation',
            'First nonempty validated SSE text','SSE completion/E2E','P50/P95 with n','Throughput','Errors/timeouts','CPU/RAM peak','Pool observations'],
        higher_load_not_yet_approved_or_run=True)
    cloud=dict(status='BLOCKED_SEPARATE_LIVE_OPENAI_APPROVAL',provider='openai',model='gpt-6-luna',
        endpoint='https://api.openai.com/v1',reasoning_effort='none',service_tier='default',
        prerequisites=['Deterministic live canary passes','Search/Catalog healthy','Resource preflight passes',
            'Explicit owner live cloud approval','Outgoing public/synthetic payload inspected and budget transport attached'],
        prioritized_tasks=['Personalized product recommendation','Complex shopping constraints',
            'Recommendation-oriented comparison','Synthetic multi-turn recommendation follow-up'],
        proposed_max_new_inferences=4,proposed_max_ai_http_requests=9,concurrency=1,retries=0,
        max_input_tokens=2500,max_output_tokens=384,full_new_reservations_usd=.001768,
        remaining_if_all_four_admitted=dict(attempts=6,http_requests=14,admission_usd=.988508),
        same_ledger='tmp/phase7c/cumulative-budget.json',provider_switching=False,
        payload_scope='Synthetic guest queries/history and allowlisted public product facts; availability boolean only, no IDs/internal quantities/private attributes',
        required_metrics=['Provider first text delta','Generation','Buffering','Validation/rendering','Customer-visible validated text',
            'SSE E2E','Raw usage/reasoning tokens','Known vs unresolved cost','Task success/fallback/unsupported claims'],
        implementation_gate='Current canary is cloud-denying by design. A narrowly scoped ledger-enforcing official-provider transport must be prepared and approved without weakening existing destination/write guards')
    browser=dict(status='BLOCKED_SEPARATE_PREFLIGHT_AND_APPROVAL',
        inspected_files=['frontend/storefront/src/modules/chat/ChatWidget.tsx','gateway/app/main.py'],
        source_findings=['Widget POST /chat/stream; supports SSE delta/done and final validated reply replacement; product cards link /sanpham/{slug}',
            'Gateway chat upstream defaults to chatbot-service:8002; isolated browser validation must explicitly point a separate gateway to8012',
            'Widget has no AbortController/signal in current chat fetch',
            'Widget sets loading=false at first delta; send() gates only on loading. Potential overlapping-send/last-bubble update risk requiring a targeted browser reproduction',
            'Widget close hides UI but does not explicitly cancel current fetch'],
        source_findings_are_browser_results=False,
        plan=['New resource preflight for isolated Gateway/Frontend',
            'Owner approval for additional process/port startup and synthetic browser workload',
            'Use guest session, canary upstream only; no production frontend env/config overwrite',
            'Desktop/mobile open-close, send, waiting, complete SSE and cards',
            'Detail navigation, multi-turn, repeated click/Enter while streaming',
            'Timeout/error UX and cancellation on close/unmount',
            'Capture actual browser evidence; fix only reproduced integration defects'])
    cost_requirements=['Atomic global daily spending cap','Concurrent cost reservations','Per-user rate limit',
        'Per-request monetary admission','Input/output/reasoning usage','Conservative failed/unknown-attempt accounting',
        'Shared enforcement across workers','Deterministic fallback on exhaustion','Safe admin settings',
        'Privacy-safe observability and alerts']
    report=dict(phase='8B',date='2026-11-29',status='BLOCKED_PENDING_DEPENDENCY_STARTUP_APPROVAL',
        readiness=dict(resource_preflight=pre['resources']['resource_gate'],postgres='READ_ONLY_CONNECTIVITY_PASSED' if all(r['status']=='passed' for r in pre['postgres']) else 'BLOCKED',
            dependencies='STOPPED',deterministic_canary='BLOCKED',live_functional='NOT_RUN',live_cloud='BLOCKED',
            browser='BLOCKED',independent_review=pre['human_review']['status'],live_production='BLOCKED'),
        current_resource_preflight=pre,minimum_dependency_startup_plan=startup,
        owner_approval_status=dict(preflight_readonly='Authorized by Phase8B request',dependency_startup='PENDING',
            deterministic_canary='NOT_REQUESTED_DEPENDENCIES_NOT_READY',live_openai='NOT_REQUESTED_CANARY_NOT_PASSED',
            browser='NOT_REQUESTED_NEW_PREFLIGHT_REQUIRED',old_cloud_approval='Preserved; does not alone approve live OpenAI stage'),
        service_health_results=pre['ports'],database_connectivity_scope='SELECT1 in explicit READ ONLY transactions; not application pool/search readiness',
        preflight_correction='Initial Catalog probe used wrong credential variable names. Corrected to CATALOG_DB_USERNAME/PASSWORD from application.yml; both final probes passed. Initial sanitized observation retained separately, not a diagnosed Catalog outage',
        search_503_investigation=search,deterministic_canary=canary,
        live_functional_evaluation=dict(status='NOT_RUN_APPROVAL_GATE',plan=[dict(id=i,topic=t,expected='Read-only authoritative facts, correct route, validated SSE and consistent cards',actual=None) for i,t in functional],
            labels='Engineering acceptance checks, not independent reviewer ground truth',
            capture_fields=['Expected/actual behavior','Retrieved public products','Authoritative variant facts','Route/tool counts',
                'Validation outcome','SSE completion','Card consistency','Failure category']),
        live_price_stock_correctness=dict(status='NOT_RUN',fresh_catalog=True,search_metadata_not_authority=True,
            same_variant='Size/color/price/availability must all match one active eligible Catalog variant',
            planned_reads='Compare fresh Catalog read with chatbot assertions; preserve timestamps; classify concurrent changes separately',
            writes_allowed=False,freshness_change_scenario='UNVERIFIED unless observable without manipulating production prices/stock'),
        vietnamese_coverage=dict(status='NOT_RUN_LIVE',topics=['Breathability','Sweat absorption','Quick drying','Water resistance vs waterproof',
            'Stretch','Sleeve length','Material','Fit','Medical/unsupported guarantees'],
            bounded_vocabulary='Phase8A handlers remain bounded; no blanket language-coverage claim',
            additional_12_cases='PENDING authoritative contexts and independent expected labels; must not score them as independent using agent-generated labels'),
        independent_review=pre['human_review'],review_worksheet='docs/review/phase8a/blinded-worksheet.csv',
        deterministic_performance_benchmark=load,live_openai_plan=cloud,browser_integration=browser,
        measured_live_chatbot_latency=None,measured_provider_ttft=None,measured_live_token_usage=None,
        new_ai_http_requests=0,new_inference_attempts=0,new_known_ai_cost_usd=0,
        remaining_cumulative_budget=pre['remaining_cloud_budget'],production_cost_protection_phase8c=dict(status='REQUIREMENTS_ONLY_NOT_ACTIVATED',requirements=cost_requirements),
        regression=dict(new_tests_run=0,reason='No application fixes or startup; only preflight/report tooling. Syntax checked, not substituted for live validation',
            historical_combined_results=567,historical_chatbot_fresh_in_phase8a=494,historical_other_service_results=73),
        modified_files=['scripts/qa/preflight-phase8b.py','scripts/qa/report-phase8b.py','docs/chatbot-phase8b-report.json'],
        rollback=dict(status='NOT_RUN_NO_SERVICES_STARTED',production_config_modified=False,preexisting_processes_stopped=False,procedure=startup['rollback']),
        preserved_historical_artifacts=preserved,
        blockers=['Explicit owner approval required before starting stopped dependencies',
            'Docker engine and RabbitMQ are stopped; Search/Catalog readiness unavailable until approved startup',
            'Canary requires separate approval after healthy dependencies',
            'Live OpenAI requires separate approval after deterministic canary passes',
            'Browser needs additional resource/approval gate',
            'Independent human review and additional-case ground truth pending',
            'Search503 not reproduced; freshness/capacity and runtime durable spend protection remain unverified'],
        next_action='Present startup plan; await owner approval to start minimum dependencies only. Stop at this gate; no Phase8C.')
    target=ROOT/'docs/chatbot-phase8b-report.json';write(target,report)
    from dotenv import dotenv_values
    values={**dotenv_values(ROOT/'.env.phase10.local'),**dotenv_values(ROOT/'chatbot-service/.env')}
    sensitive=[v for k,v in values.items() if isinstance(v,str) and len(v)>=12 and any(t in k for t in ('PASSWORD','SECRET','TOKEN','API_KEY','DATABASE_URL','DB_WRITE_URL'))]
    files=[target,*OUT.glob('*.json')]
    matches=[str(p.relative_to(ROOT)) for p in files if any(v in p.read_text(encoding='utf-8-sig') for v in sensitive)]
    report['exported_secret_check']=dict(status='failed' if matches else 'passed',files_checked=len(files),matched_files=matches)
    write(target,report)
    if matches or not all(preserved.values()):raise RuntimeError('Artifact validation failed')
    print(json.dumps(dict(status=report['status'],postgres=report['readiness']['postgres'],
        historical_preserved=all(preserved.values()),secret_check=report['exported_secret_check']['status'],services_started=False)))


if __name__=='__main__':main()
