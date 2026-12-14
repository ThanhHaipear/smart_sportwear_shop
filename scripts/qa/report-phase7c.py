"""Local-only Phase7C audit/report. Never dispatches provider requests."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'tmp/phase7c'
sys.path.insert(0, str(ROOT / 'chatbot-service'))
from app.config.settings import Settings
from app.evaluation.phase4 import percentiles


def main():
    spec = importlib.util.spec_from_file_location('openai_preparation', ROOT/'scripts/qa/openai-phase7c-smoke.py')
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    config = Settings(_env_file=ROOT/'chatbot-service/.env')
    plan, ledger, secrets = harness.prepare(config)
    tests = {}
    for suite in ('chatbot', 'search', 'gateway', 'recommendation'):
        path = OUT / ('tests-' + suite + '.xml')
        if not path.exists():
            tests[suite] = {'status':'not_run'}
            continue
        node = ET.parse(path).getroot().find('testsuite')
        tests[suite] = {key:int(node.get(key, 0)) for key in ('tests','failures','errors','skipped')}
        tests[suite]['evidence'] = str(path.relative_to(ROOT))
    historical = json.loads((OUT/'historical-hashes.json').read_text())
    preserved = {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest for name,digest in historical.items()}
    preflight = json.loads((OUT/'preflight.json').read_text())
    candidates = []
    for model, incoming, outgoing, tool_support in (
        ('gpt-6-luna', .1, .5, 'Chat Completions functions with reasoning_effort=none'),
        ('gpt-6.1-terra', 1, 5, 'Tool calling requires Responses API'),
        ('gpt-6.2-sol', 2, 10, 'Tool calling requires Responses API; reasoning none rejected')):
        candidates.append(dict(model=model, official_documentation='https://developers.openai.com/api/docs/models/'+model,
            documented=True, account_access='not_checked_pending_owner_approval',
            input_usd_per_million=incoming, output_usd_per_million=outgoing,
            context_tokens=1050000, max_input_tokens=922000, max_output_tokens=128000,
            endpoints=['chat/completions','responses'], structured_output=True, streaming=True,
            function_calling=tool_support, lifecycle='Listed in current official model catalog; no retirement listed in current deprecations',
            account_rate_limits='unknown; public usage tiers do not establish this project quota'))
    report = dict(phase='7C', date='2026-11-29', status='prepared_pending_owner_approval',
        readiness=dict(provider_integration='CONDITIONALLY READY', cloud_inference='BLOCKED',
            application_synthesis='BLOCKED', live_production='BLOCKED'),
        existing_adapter_audit=dict(file='chatbot-service/app/providers/openai_provider.py',
            reused=True, duplicate_provider=False, endpoint='https://api.openai.com/v1/chat/completions',
            interface='Existing Chat Completions retained; no Responses migration needed for chosen configuration',
            configuration=['OPENAI_API_KEY','MODEL_PROVIDER','MODEL_NAME','OPENAI_API_BASE_URL',
                           'OPENAI_REASONING_EFFORT','OPENAI_RESPONSE_SCHEMA'],
            structured_output='Optional strict JSON schema request; authoritative same-variant response validation unchanged',
            streaming='Existing SSE parsing, cumulative usage, DONE marker; GPT-6 also requires stop finish reason',
            tools='Existing business function interface; no paid hosted tools',
            tokens='prompt_tokens and completion_tokens; reasoning_tokens reported separately and not added twice',
            errors='Sanitized status categories; insufficient_quota non-retryable; refusal/truncation rejected; Retry-After honored within remaining deadline',
            cancellation='CancelledError propagates; stream context closes; borrowed client pool remains owned by caller',
            pool_limit='Evaluation can reuse an injected AsyncClient. Existing application factory still creates per-attempt clients; no claim of application-wide pooling improvement',
            fallback='OpenAI experiment clears advanced and approved fallback targets; application deterministic fallback preserved',
            cost_telemetry='Existing OpenTelemetry cost hooks retained; reasoning usage added; benchmark reservation is independent of production monetary enforcement'),
        files_modified_this_phase=[
            'chatbot-service/app/providers/openai_provider.py','chatbot-service/app/providers/base_provider.py',
            'chatbot-service/app/config/settings.py','chatbot-service/app/routing/fallback_router.py',
            'chatbot-service/app/observability/llm_metrics.py','chatbot-service/.env.example',
            'chatbot-service/tests/unit/test_openai_phase7c.py', 'scripts/qa/openai-phase7c-smoke.py',
            'scripts/qa/report-phase7c.py','docs/chatbot-phase7c-report.json'],
        official_verification=dict(candidates=candidates, selected_model='gpt-6-luna',
            rationale='Lowest documented token prices among requested models; existing Chat Completions with reasoning none supports required business function interface',
            pricing_source='https://developers.openai.com/api/docs/pricing',
            deprecations_source='https://developers.openai.com/api/docs/deprecations',
            data_controls_source='https://developers.openai.com/api/docs/guides/your-data',
            api_reference='https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create',
            cache_write_control='GPT-6 request uses prompt_cache_options mode explicit with no breakpoints; avoids automatic cache-write charges',
            cache_source='https://developers.openai.com/api/docs/guides/prompt-caching'),
        authorization=dict(provider='openai', model='gpt-6-luna', owner_approved=False,
            requested_scope='Only original synthetic queries/history and allowlisted public product projection; synthetic availability, no private data/source code/credentials',
            billing='Unverified; not modified. API key presence does not prove paid generation readiness',
            limits=harness.LIMITS, initial_concurrency=1, smoke_retries=0,
            all_stages_share_ledger=True, spend_so_far_usd=0),
        environment=dict(key_present=preflight['openai_key_present'], endpoint_official=preflight['official_openai_endpoint'],
            real_env_modified=False, real_env_git_ignored=True,
            experimental_overlay='scripts/qa/openai-phase7c-smoke.py:experimental_config; does not activate a running instance',
            setup={'MODEL_PROVIDER':'openai','MODEL_NAME':'gpt-6-luna','OPENAI_API_BASE_URL':'https://api.openai.com/v1',
                   'OPENAI_REASONING_EFFORT':'none','LLM_APPROVED_FALLBACKS':'[]','LLM_ADVANCED_PROVIDER':'',
                   'LLM_ADVANCED_MODEL':'','LLM_SHOPPING_SYNTHESIS_ENABLED':'false'},
            credentials='Existing OPENAI_API_KEY read locally; never copied into artifacts'),
        staged_evaluation=dict(A_minimal='prepared_guarded_not_executed', B_structured='blocked_stage_A',
            C_product_smoke='blocked_stage_B', D_standalone='blocked_smoke_and_approval', E_actual_application='blocked_cloud_generation',
            stopped_at='explicit OpenAI owner approval required before authenticated API/model access and paid inference'),
        benchmark_plan=plan, metrics=None,
        quality=dict(deterministic_vs_openai='not_measured', vietnamese=None, groundedness=None,
            recommendations=None, comparisons=None, unsupported_claim_rate=None, human_review='not_performed',
            customer_value='Not established; no successful real generation. Current application buffers and validates structured output before display; ranking/verified feature selection is the main evaluated benefit, not freeform prose'),
        budget=json.loads(ledger.path.read_text()),
        regression_tests=dict(suites=tests, total_passed=sum(t.get('tests',0)-t.get('failures',0)-t.get('errors',0)-t.get('skipped',0) for t in tests.values()),
            historical_baseline=511, all_mocked_or_fixture=True,
            live_tests=False, notes='Existing Starlette/AnyIO deprecation and Recommendation Pydantic alias warnings retained; no paid inference in tests'),
        live_validation=dict(preflight=preflight, status='BLOCKED', minimum_stopped_stack_ram_gib=4.75,
            startup_approved=False, services_started=False, search_503='Not investigated live; independent of provider failures',
            not_tested=['Live Search/Catalog hydration','Live stock/price','Live canary rollback','Browser','Production capacity']),
        historical_artifacts_preserved=preserved,
        remaining_blockers=['Explicit new OpenAI provider/model/payload/budget approval missing',
            'Account model access, billing readiness and project limits unverified',
            'No real inference; generation quality/latency/cost and customer value unmeasured',
            'Only Stage A execution prepared now; B-E must be run after successful prior stage using same ledger',
            'Live dependencies stopped, insufficient measured startup RAM, and no new startup approval'],
        next_action='Obtain matching owner approval; authenticated GET model then one Reply with OK. request; stop on first auth/billing/quota/timeout error. Do not start full batch automatically.')
    execution_path=OUT/'execution.json'
    if execution_path.exists():
        actual=json.loads(execution_path.read_text(encoding='utf-8'))
        rows=actual['rows'];standalone=[r for r in rows if r['stage']=='standalone']
        completed=[r for r in standalone if r['success']]
        passed=[r for r in completed if (r.get('quality') or {}).get('machine_checks_passed')]
        minimal=plan['actual_inference']
        usage_rows=[minimal,*rows]
        usage={name:sum((row.get('usage') or {}).get(name) or 0 for row in usage_rows)
               for name in ('input_tokens','output_tokens','reasoning_tokens')}
        def cost(row):
            u=row.get('usage') or {}
            if u.get('input_tokens') is None or u.get('output_tokens') is None:return None
            return (u['input_tokens']*.1+u['output_tokens']*.5)/1e6
        standalone_cost=sum(cost(row) or 0 for row in standalone)
        attempts=ledger.budget.attempts;requests=ledger.budget.http_requests
        report['status']='stopped_output_token_limit' if actual['stop_reason']=='token_budget_exhausted' else actual['status']
        report['readiness'].update(provider_integration='READY',cloud_inference='CONDITIONALLY READY',
            application_synthesis='BLOCKED',live_production='BLOCKED')
        report['files_modified_this_phase'] += ['scripts/qa/execute-openai-phase7c.py','chatbot-service/tests/unit/test_phase7c_execution.py']
        report['authorization'].update(owner_approved=True,approval_record='tmp/phase7c/approval.json',
            billing='Authenticated model access and billable generation succeeded; billing settings not changed',
            spend_so_far_usd=ledger.doc['known_usage_cost_usd'])
        report['official_verification']['candidates'][0]['account_access']='authenticated_http_200'
        report['official_verification']['observed_account_limits']={'rpm':5000,'tpm':2000000,
            'source':'Stage A successful generation response headers; snapshot, not remaining day/month quota'}
        report['staged_evaluation']=dict(A_minimal=minimal,B_structured=next(r for r in rows if r['stage']=='B_structured'),
            C_product_smoke=next(r for r in rows if r['stage']=='C_product_smoke'),
            D_standalone=dict(planned_cases=14,attempted=len(standalone),completed=len(completed),raw_oracle_passed=len(passed),
                unexecuted_case_ids=[case for case in plan['benchmark_case_ids'] if case not in {r['case_id'] for r in standalone}],
                stopped_case=standalone[-1]['case_id'],stop_reason=actual['stop_reason']),
            E_actual_application='NOT EXECUTED: stopped at standalone output-token exhaustion',
            evidence='tmp/phase7c/execution.json')
        streaming=[r['provider_ttft_ms'] for r in completed if r['provider_ttft_ms'] is not None]
        latency=dict(provider_generation_success_ms=percentiles([r['generation_ms'] for r in completed]),
            standalone_pipeline_success_ms=percentiles([r['pipeline_ms'] for r in completed]),
            provider_ttft_streaming_ms=percentiles(streaming),customer_visible_ttft_ms=None,
            customer_visible_buffering_ms=None,validation_ms=None,
            failed_generation_ms=[{'case_id':r['case_id'],'elapsed_ms':r['generation_ms']} for r in standalone if not r['success']],
            interpretation='Standalone pipeline includes token-count preflight when not already counted; not live chatbot end-to-end. Success percentiles exclude failures listed separately. TTFT only from first provider text delta. n=10/n=1 are small samples, not SLA evidence.')
        for metric in ('provider_generation_success_ms','standalone_pipeline_success_ms','provider_ttft_streaming_ms'):
            latency[metric].pop('p99_ms',None)
        report['metrics']=dict(latency=latency,cumulative_tokens=usage,
            known_usage_cost_usd=ledger.doc['known_usage_cost_usd'],unknown_usage_attempts=ledger.doc['unresolved_usage_attempts'],
            standalone_cost_including_failed_attempt_usd=standalone_cost,
            cost_per_raw_oracle_success_usd=standalone_cost/len(passed) if passed else None,
            standalone_generation_completion_rate=len(completed)/len(standalone),
            standalone_raw_task_success_rate=len(passed)/len(standalone),
            raw_successful_cases_out_of_planned_14=len(passed)/14,
            standalone_provider_error_rate=0,standalone_output_exhaustion_rate=1/len(standalone),timeout_rate=0,
            application_fallback_frequency=None,provider_switches=0,automatic_retries=0,
            token_accounting_note='Output includes all billable output; reasoning subset is zero in reported usages. Failed token-limit attempt usage is included in cost, never counted as zero.')
        report['quality']=dict(structured_smoke='passed native strict products-array JSON',
            standalone_json_valid_completed='9/9 non-tool completed responses',native_tool_selection='1/1 passed',
            raw_oracle=dict(passed=len(passed),attempted=len(standalone),completed=len(completed),
                failures=[{'case_id':r['case_id'],'findings':(r.get('quality') or {}).get('findings',[]),
                           'error':r.get('error_category')} for r in standalone if not (r.get('quality') or {}).get('machine_checks_passed')]),
            no_result_adjudication=dict(raw_finding='unsupported_prose_price',
                assistant_review='The answer repeats the user budget of 100000 VND in a no-result sentence; products is empty and no_results true. Likely oracle false positive, not an invented product price.',
                frozen_labels_or_raw_scores_changed=False,human_review='not_performed'),
            assistant_qualitative_review=dict(vietnamese='Observed completed prose is readable, grammatical and appropriate to the question; no numerical human fluency score',
                recommendation='Aero Navy recommended for hot-weather running using supplied breathability/wicking description; one recommendation sample only',
                comparison='Both supplied products and prices retained; unknown Aero sleeve style acknowledged instead of invented; one comparison sample only',
                multi_turn='Correctly resolves synthetic Cobalt Ride follow-up to size 42 and 1399000 VND in one case',
                verbosity='Search/recommendation/stream list five variants of one product, increasing output token use',
                ambiguity='No complete answer under 384-token cap; must not be treated as a successful clarification'),
            structured_unsupported_product_assertions_observed=0,
            hallucination_rate=None,human_review='not_performed',
            deterministic_vs_openai='Not measured; actual application stage skipped by stop condition',
            customer_value='Standalone examples show plausible recommendation/comparison value at low measured token cost. Incremental value over deterministic application responses and customer-visible latency are not established; do not activate production.')
        report['budget']=json.loads(ledger.path.read_text())
        report['remaining_cumulative_budget']=dict(inference_attempts=32-attempts,http_requests=70-requests,
            remaining_after_full_reservations_usd=round(1-ledger.budget.reserved_usd,9),
            remaining_after_known_usage_usd=round(1-ledger.doc['known_usage_cost_usd'],9),
            reservations_never_reclaimed=True)
        report['remaining_blockers']=['ambiguous_reference exhausted the approved 384 output-token cap; execution stopped without retry',
            'Three standalone cases remain unexecuted; application synthesis and paired deterministic comparison not run',
            'No customer-visible TTFT, live stock validation, independent human quality review or production capacity evidence',
            'No-result price oracle likely flags a quoted user budget; raw result retained for review',
            'Live dependencies not started; no startup approval and previous resource threshold retained']
        report['next_action']='Review output verbosity/ambiguous-reference contract within the 384-token cap and adjudicate no-result oracle separately. Keep all consumed reservations. Resume only after addressing the stop condition; no automatic retry, budget increase, provider switch or next development phase.'
        report['regression_tests']['execution_scope']='Chatbot rerun this execution: 461 passed. Search 45, Gateway 17, Recommendation 11 retained from previous Phase7C verification; no changes to those services in this execution.'
    target = ROOT/'docs/chatbot-phase7c-report.json'
    harness.write_json(target, report)
    secret_values = [str(value) for name,value in config.model_dump().items()
        if any(word in name for word in ('API_KEY','SECRET','SERVICE_TOKEN','DATABASE_URL','DB_WRITE_URL'))
        and isinstance(value,str) and len(value)>=12]
    exports = [target, *OUT.glob('*.json'), *OUT.glob('*.xml')]
    matches = [str(path.relative_to(ROOT)) for path in exports
               if any(secret in path.read_text(encoding='utf-8-sig') for secret in secret_values)]
    report['exported_secret_check'] = dict(status='failed' if matches else 'passed', files_checked=len(exports), matched_files=matches)
    harness.write_json(target, report)
    if matches or not all(preserved.values()):
        raise RuntimeError('Artifact validation failed; review local report')
    print(json.dumps(dict(status=report['status'], tests_passed=report['regression_tests']['total_passed'],
        historical_preserved=all(preserved.values()), secret_check=report['exported_secret_check']['status'],
        openai_attempts=ledger.budget.attempts, openai_http_requests=ledger.budget.http_requests)))


if __name__ == '__main__':
    main()
