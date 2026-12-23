"""Record actual Gate1 startup/rollback evidence without replaying operations."""
import datetime
import hashlib
import json
from pathlib import Path
import statistics
from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase8b/gate1'


def read(name):return json.loads((OUT/name).read_text(encoding='utf-8-sig'))


def main():
    target=ROOT/'docs/chatbot-phase8b-report.json'
    report=read('report-before-gate1.json');baseline=read('baseline.json');docker=read('after-docker.json')
    stable=read('docker-stabilization.json');rabbit=read('rabbit-prestart.json');rollback=read('rollback-verification.json')
    wsl=read('wsl-rollback-scope.json');rejection=read('startup-rejection.json')
    ledger_path=ROOT/'tmp/phase7c/cumulative-budget.json'
    ledger_unchanged=hashlib.sha256(ledger_path.read_bytes()).hexdigest()==read('ledger-before.json')['sha256']
    historical=json.loads((ROOT/'tmp/phase8b/historical-hashes.json').read_text(encoding='utf-8'))
    preserved={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==digest for path,digest in historical.items()}
    report['status']='GATE1_BLOCKED_RESOURCE_RESERVE_AUTO_REVIEW'
    report['readiness'].update(resource_preflight='INITIAL_RESERVE_PASSED_POST_DOCKER_BELOW_4_75_GIB',
        dependencies='NOT_STARTED_DOCKER_ROLLED_BACK',deterministic_canary='GATE2_NOT_REACHED',
        live_functional='NOT_RUN',live_cloud='NOT_RUN',browser='NOT_RUN',live_production='BLOCKED')
    report['owner_approval_status']['dependency_startup']='EXPLICITLY_APPROVED_BY_OWNER; stopped at resource/automatic-review gate'
    report['current_resource_preflight']=dict(time_utc=baseline['time_utc'],samples=baseline['samples'],
        available_ram_min_gib=min(x['available_ram_gib'] for x in baseline['samples']),
        cpu_mean_percent=statistics.mean(x['cpu_percent'] for x in baseline['samples']),
        cpu_max_percent=max(x['cpu_percent'] for x in baseline['samples']),disk_free_gib=baseline['disk_free_gib'],
        startup_reserve_gib=4.75,initial_reserve_passed=True,ports_before=baseline['ports'],
        process_baseline='tmp/phase8b/gate1/baseline.json',
        containers_baseline='tmp/phase8b/gate1/after-docker.json: all containers nonrunning before manual operations')
    report['gate1_execution']=dict(owner_authorization='Explicit Phase8B Dependency Startup Approval user message',
        started=[dict(service='Docker Desktop/Engine',launcher=read('docker-start.json'),engine_ready_verified=docker['engine_ready'])],
        not_started=['RabbitMQ','Catalog8092','Search8090','Canary8012','Chatbot8002','Gateway','Frontend','Redis','Identity','Sales','Recommendation','Search workers'],
        after_docker=docker,after_docker_stabilization=stable,rabbit_prestart_validation=rabbit,
        automatic_review=dict(status='REJECTED',action='docker start smart_sportwear_shop-rabbitmq-1',
            reason='Available RAM about2.63GiB below required4.75GiB reserve; further startup risks resource pressure and violates startup condition',
            command_executed=False,bypass_attempted=False),
        binding_checks=rabbit['checks'],runtime_api_bindings='No API processes started; all required API ports remain closed',
        source_code_fix_applied=False,production_configuration_changed=False,index_changes=False,
        resource_remedy='Free enough memory so available RAM remains at least4.75GiB after Docker starts; observed shortfall around2.12GiB. Alternatively prepare a separately reviewed Docker/WSL memory-limit proposal; do not apply global settings under current approval')
    report['service_health_results']=[dict(service=name,port=port,status='NOT_STARTED',listening=rollback['ports'][str(port)])
        for name,port in [('rabbitmq',5672),('catalog',8092),('search',8090),('canary',8012),('existing_chatbot',8002)]]
    report['rabbitmq_health']=dict(status='NOT_STARTED_START_ACTION_REJECTED',container=rabbit['container'],
        prestart_state=rabbit['state'],configuration_matches=True,healthcheck_executed=False)
    report['catalog_health']=dict(status='NOT_RUN_SERVICE_NOT_STARTED',application_pool_connectivity=None)
    report['search_health']=dict(liveness='NOT_RUN_SERVICE_NOT_STARTED',readiness='NOT_RUN_SERVICE_NOT_STARTED',application_pool_connectivity=None)
    report['database_connectivity_scope']='Earlier read-only preflight SELECT1 checks passed for Search and Catalog. No actual application pools started; this is not application connectivity proof.'
    report['search_503_investigation'].update(status='UNRESOLVED_STARTUP_BLOCKED',live_requests_executed=0,
        actual_root_cause=None,evidence=None,successful_search_requests=[],failed_search_requests=[],
        reason='Search service never started because the next dependency startup action was blocked; no503 reproduction or fix claim')
    report['live_functional_evaluation']['status']='NOT_RUN_RESOURCE_GATE'
    report['measured_search_latency_ms']=None;report['measured_catalog_latency_ms']=None
    report['resources_after_startup_and_rollback']=dict(after_docker_samples=docker['samples'],stabilized_samples=stable['samples'],
        vm_processes=stable['docker_vm_processes'],rollback=rollback,wsl_scope=wsl)
    report['rollback']=dict(status='ENGINE_STOPPED_VERIFIED_WITH_CLI_TIMEOUT',
        command='docker desktop stop --timeout30',cli_exit_code=1,
        cli_result='Command deadline expired while waiting for Desktop processes; subsequent inspection confirmed engine unavailable and no Docker Desktop/backend processes remained',
        engine_running=rollback['docker_engine_running'],ports=rollback['ports'],
        docker_desktop_distro_running=wsl['docker_desktop_distro_running'],other_running_wsl_distros=wsl['other_running_distros_count'],
        remaining_vm_processes=rollback['remaining_new_vm_processes'],
        note='WSL utility VM memory can remain after Docker exits. No global wsl shutdown, unrelated process termination, or forced resource-setting changes performed',
        preexisting_processes_stopped=False,production_config_modified=False)
    report['write_prevention_verification']=dict(status='NO_BUSINESS_OPERATIONS_EXECUTED',
        catalog_started=False,search_started=False,application_database_writes=0,database_mutation_requests=0,
        migrations_run=False,events_run=False,workers_started=False,
        runtime_role_or_session_write_restriction='NOT_VERIFIED because application never started; do not infer from historical preflight',
        postgres_startup_option_caveat='Historical pooler may ignore startup readonly options; application enforcement still needs verification after safe startup')
    report['new_ai_http_requests']=0;report['new_inference_attempts']=0;report['new_known_ai_cost_usd']=0
    report['cloud_budget_ledger_unchanged']=ledger_unchanged
    report['proposed_deterministic_canary_gate2']=dict(status='NOT_AUTHORIZED_NOT_REACHED',port=8012,
        prerequisites=['Resolve resource reserve gate','Safely start and verify Rabbit/Catalog/Search',
            'Complete bounded read-only Search diagnostics','Recheck resources and obtain separate Gate2 approval'],
        config=report['deterministic_canary']['config'],loopback_only=True,in_memory_only=True,
        external_ai=False,read_only_tool_allowlist=True,production_chatbot_untouched=True,
        rollback='Stop only the new canary PID; preserve pre-existing dependencies')
    report['preserved_historical_artifacts']=preserved
    report['modified_files']=['scripts/qa/report-phase8b-gate1.py','docs/chatbot-phase8b-report.json']
    report['blockers']=['Automatic review rejected Rabbit start because RAM after Docker was below4.75GiB; no alternate execution attempted',
        'Rabbit/Catalog/Search never started; application DB connectivity, health and historical503 reproduction unavailable',
        'Docker engine was rolled back; current resource snapshot is recorded, no global WSL shutdown used',
        'Gate2 canary remains separately approval-gated and was not reached',
        'Live AI/browser testing remain unapproved; independent human review pending']
    report['next_action']='Owner frees additional RAM, or reviews a separately prepared Docker/WSL resource-limit plan. Recheck4.75GiB reserve before retrying approved startup. No canary, external AI or Phase8C.'
    report['regression']=dict(new_tests_run=0,historical_combined_results=567,
        reason='No application source/configuration fixes were applied; startup evidence only',tooling_validation='report script syntax compiled')
    report['updated_at_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat()
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    values={**dotenv_values(ROOT/'.env.phase10.local'),**dotenv_values(ROOT/'chatbot-service/.env')}
    sensitive=[v for k,v in values.items() if isinstance(v,str) and len(v)>=12 and any(t in k for t in ('PASSWORD','SECRET','TOKEN','API_KEY','DATABASE_URL','DB_WRITE_URL'))]
    files=[target,*OUT.glob('*.json')]
    matches=[str(p.relative_to(ROOT)) for p in files if any(v in p.read_text(encoding='utf-8-sig') for v in sensitive)]
    report['exported_secret_check']=dict(status='failed' if matches else 'passed',files_checked=len(files),matched_files=matches)
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if matches or not ledger_unchanged or not all(preserved.values()):raise RuntimeError('Artifact validation failed')
    print(json.dumps(dict(status=report['status'],docker_engine_running=rollback['docker_engine_running'],
        services_started=['Docker_then_rolled_back'],cloud_ledger_unchanged=ledger_unchanged,history_preserved=all(preserved.values()),secret_check=report['exported_secret_check']['status'])))


if __name__=='__main__':main()
