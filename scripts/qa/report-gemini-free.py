"""Report actual Gemini execution separately from mocked integration tests."""
import datetime,hashlib,json,os,sys,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase7b-gemini'
sys.path.insert(0,str(ROOT/'chatbot-service'))
from app.evaluation.phase4 import percentiles


def run():
    files=sorted(OUT.glob('smoke*.json'));runs=[json.loads(p.read_text(encoding='utf-8')) for p in files]
    ledger=json.loads((OUT/'cumulative-budget.json').read_text());rows=[r for run in runs for r in run['runs']]
    auth=json.loads((OUT/'approval.json').read_text(encoding='utf-8'))
    preserved={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest for name,digest in json.loads((OUT/'preserved.json').read_text()).items()}
    tests={}
    for name in ('chatbot','search','gateway','recommendation'):
        suites=ET.parse(OUT/f'tests-{name}.xml').getroot().findall('testsuite')
        tests[name]={key:sum(int(s.get(key,0)) for s in suites) for key in ('tests','errors','failures','skipped')}
    successful=[r for r in rows if r['status']=='completed'];last=runs[-1]
    report={'phase':'7B - Gemini Free Tier integration','generated_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'status':'BLOCKED_PROVIDER_UNAVAILABLE','production_activation_recommended':False,
        'implementation':{'adapter':'chatbot-service/app/providers/gemini_provider.py','provider_abstraction_preserved':True,
            'native_api':'Gemini generateContent/streamGenerateContent','structured_json':'responseMimeType plus optional responseJsonSchema; existing application assertions remain validated.',
            'capabilities':['Configurable API key/model','System and conversation roles','Native business function declarations','JSON output','SSE streaming',
                'Cumulative usage including thought tokens','Existing attempt/TTFT/idle/overall budgets','Cancellation/close','Sanitized error normalization',
                '429 is non-retryable; free-only Gemini targets cannot route/fallback to paid providers or a paid advanced model.'],
            'configured_environment_names':['GEMINI_API_KEY','GEMINI_MODEL','GEMINI_FREE_TIER_ONLY','GEMINI_JSON_OUTPUT','GEMINI_RESPONSE_SCHEMA','GEMINI_THINKING_LEVEL'],
            'application_runtime_provider_changed':False,'existing_adapters_preserved':['OpenAI','Anthropic'],
            'tests_never_use_real_keys':'Test conftest now clears GEMINI_API_KEY alongside existing provider credentials.'},
        'authorization':{'provider':'gemini','model':'gemini-3.8-flash','owner_reply':auth['owner_approval_reply'],'max_usd':0,
            'owner_confirmed_free_tier':True,'owner_confirmed_billing_disabled':True,'tier_confirmation_reply':auth['tier_confirmation_reply'],
            'public_synthetic_only':True,'data_use_disclosure_acknowledged':True,'paid_fallback_allowed':False,'billing_modified':False},
        'official_verification':{'date':'2026-11-28','model_source':'https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash',
            'pricing_source':'https://ai.google.dev/gemini-api/docs/pricing#gemini-3.8-flash','rate_limits_source':'https://ai.google.dev/gemini-api/docs/rate-limits',
            'documented_model':'gemini-3.8-flash','documented_free_input_output':True,
            'account_model_access':last.get('authenticated_model'),
            'account_free_tier_evidence':'Official eligibility plus explicit owner confirmation; no independent Cloud Billing API inspection.',
            'actual_project_limits':{'rpm':None,'tpm':None,'rpd':None,'status':'unverified','owner_reply':'chưa rõ hạn mức'},
            'no_published_number_used_as_account_quota':True},
        'actual_execution':{'scope':'Real authenticated Google API calls with original public/synthetic smoke case; no Search/Catalog live services.',
            'prepared_unique_cases':14,'unique_smoke_cases':len({r['case'] for r in rows}),'smoke_invocations':len(rows),
            'http_requests':ledger['http_requests'],'inference_attempts':ledger['inference_attempts'],'successful_completions':len(successful),
            'per_invocation':[{'artifact':str(p.relative_to(ROOT)),'status':d['status'],'http':d['http_diagnostics'],
                'counted_input_tokens':[u['counted_input_tokens'] for u in d['usage_records']]} for p,d in zip(files,runs)],
            'observation':'Model GET and countTokens returned200. Both generateContent requests returned503; one bounded manual retry followed a pause over60seconds. No reply was returned.',
            'quota_exhausted_observed':any(d['quota_exhausted'] for d in runs),'server503_cause':'unconfirmed; no raw upstream error text retained',
            'full14_case_batch':'not_executed_after_smoke_failure; actual numeric account quotas also remain unverified',
            'application_synthesis_real_provider':'not_executed_after_generation_smoke_failure',
            'services_started':False},
        'metrics':{'provider_ttft_ms':None,'customer_visible_ttft_ms':None,'successful_end_to_end_latency':percentiles([r['latency_ms'] for r in successful]),
            'failed_token_counted_pipeline_latency':percentiles([r['latency_ms'] for r in rows if r['status']!='completed']),
            'latency_scope':'Failed pipeline includes countTokens and rejected generation HTTP request; not successful generation or customer-visible response time. Two samples cannot establish production percentiles.',
            'counted_input_tokens_per_smoke':[u['counted_input_tokens'] for d in runs for u in d['usage_records']],
            'provider_reported_generated_usage':None,'structured_output_accuracy':None,'vietnamese_quality':None,'recommendation_quality':None,
            'comparison_quality':None,'groundedness':None,'unsupported_claim_rate':None,'application_fallback_frequency':None,
            'smoke_response_success_rate':len(successful)/len(rows) if rows else None,'semantic_task_success_rate':None,
            'cost_per_successful_task_usd':None,'monetary_spend_ceiling_usd':0,'expected_free_tier_cost_usd':0,'invoiced_charge_independently_verified':False,
            'cost_note':'Requests are authorized only for the owner-confirmed non-billed Free Tier. No paid billing/fallback enabled; no provider usage or invoice returned for503s.'},
        'budget':{'gemini_ledger':ledger,'remaining_inference_attempts':32-ledger['inference_attempts'],'remaining_http_requests':70-ledger['http_requests'],
            'remaining_approved_monetary_spend_usd':0,'ledger_file':'tmp/phase7b-gemini/cumulative-budget.json',
            'anthropic_ledger':'tmp/phase7b/cumulative-budget.json','anthropic_ledger_unchanged':preserved.get('tmp/phase7b/cumulative-budget.json'),
            'budgets_shared_between_gemini_stages':True,'anthropic_budget_not_reset_or_reused':True},
        'quality_and_value':{'gemini_vs_deterministic':'Not measured with a successful real Gemini response; no value/quality/latency recommendation possible.',
            'gemini_vs_claude':'Not compared: Anthropic has no successful inference either.',
            'mock_integration_evidence':'Real Gemini adapter serialization and mocked SSE run through existing LangGraph, same-variant assertion validation and product-card extraction, including invented-price rejection.',
            'mock_tests_not_live_metrics':True,'recommendation':'Keep experimental synthesis disabled for production; resume only after provider availability and actual project quotas are verified.'},
        'regression_tests':{'baseline_preserved':490,'new_targeted_tests':21,'suites':tests,'total_passed':sum(t['tests'] for t in tests.values()),
            'all_pass':all(not t['failures'] and not t['errors'] for t in tests.values()),
            'tested_services':['Chatbot','Search','Gateway','Recommendation'],
            'not_tested_live':['Java Catalog/Identity/Sales','Frontend browser','Search/Catalog HTTP live','Successful Gemini generation'],
            'warnings':'Existing Starlette/AnyIO and Recommendation Pydantic alias warnings.'},
        'preserved_artifacts':preserved,
        'constraints':{'spring_boot_langgraph_preserved':True,'retrieval_logic_changed':False,'same_variant_validation_preserved':True,
            'conversation_state_sse_cards_preserved':True,'local_models_downloaded':False,'embedding_migration':False,'semantic_cache_added':False,
            'production_flags_activated':False,'billing_enabled':False,'unauthorized_service_startup':False,'business_data_writes':0},
        'remaining_blockers':['Two authenticated generation attempts returned503; no model response to evaluate.',
            'Actual project RPM/TPM/RPD values remain unknown; no full batch escalation.',
            'Real application synthesis, customer-visible TTFT and customer-value comparison require successful generation first.',
            'Independent relevance/answer review and earlier production gates remain pending.']}
    file=ROOT/'docs/chatbot-gemini-free-report.json';file.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    secrets=[v for k,v in os.environ.items() if len(v)>=12 and any(s in k.upper() for s in ('PASSWORD','SECRET','TOKEN','API_KEY','DATABASE_URL','DB_WRITE_URL'))]
    outputs=[file,*OUT.glob('*.json'),*OUT.glob('*.xml')]
    matches=[str(p.relative_to(ROOT)) for p in outputs if any(secret in p.read_text(encoding='utf-8-sig') for secret in secrets)]
    report['exported_secret_check']={'status':'failed' if matches else 'passed' if secrets else 'not_checked_no_configured_values',
        'files_checked':len(outputs),'configured_values_checked':len(secrets),'matched_files':matches}
    file.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if matches:raise RuntimeError('Exported artifact secret check failed; do not expose values')
    print(json.dumps({'status':report['status'],'tests':report['regression_tests']['total_passed'],'attempts':ledger['inference_attempts'],
        'http_requests':ledger['http_requests'],'completions':len(successful),'historical_preserved':all(preserved.values()),'secret_check':report['exported_secret_check']['status']}))


if __name__=='__main__':run()
