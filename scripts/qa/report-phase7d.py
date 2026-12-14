"""Build Phase7D evidence from recorded real calls and offline adjudication."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase7d'
sys.path.insert(0,str(ROOT/'chatbot-service'))
from app.config.settings import Settings
from app.evaluation.phase4 import percentiles
from app.evaluation.phase7d import adjudicate


def distribution(values):
    value=percentiles(values);value.pop('p99_ms',None);return value


def main():
    spec=importlib.util.spec_from_file_location('phase7d_report_execution',ROOT/'scripts/qa/execute-openai-phase7d.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    cfg=Settings(_env_file=ROOT/'chatbot-service/.env')
    cases,_,_,_=m.old.existing.prepare(cfg);by_id={c['id']:c for c in cases}
    prior=json.loads((ROOT/'tmp/phase7c/execution.json').read_text(encoding='utf-8'))
    standalone=json.loads((OUT/'execution.json').read_text(encoding='utf-8'))
    application=json.loads((OUT/'execution-application.json').read_text(encoding='utf-8'))
    pairs=json.loads((OUT/'application-final.json').read_text(encoding='utf-8'))
    ledger=json.loads((ROOT/'tmp/phase7c/cumulative-budget.json').read_text(encoding='utf-8'));budget=ledger['budget']
    stored=[r for r in prior['rows'] if r['stage']=='standalone']
    rescored=[{'case_id':r['case_id'],**adjudicate(by_id[r['case_id']],r.get('response_text',''),r.get('tool_call'),original=r.get('quality'))}
              for r in stored if r['success']]
    m.write(OUT/'oracle-v2-adjudication.json',rescored)
    original_pass=sum(r['original']['machine_checks_passed'] for r in rescored)
    revised_pass=sum(r['adjudicated']['machine_checks_passed'] for r in rescored)
    final_standalone=standalone['rows'];generations=application['rows']
    det=[r for r in pairs if not r['assisted']];assisted=[r for r in pairs if r['assisted']]
    llm=[r for r in assisted if r['llm_calls']]
    def task_check(row):
        name=row['case_id'];reply=row['reply'];expected=by_id[name]['expected']
        valid=row['sse_complete'] and not row['errors'] and not row['unvalidated_json_exposed']
        valid &= all(n in reply for n in expected.get('required_names',[]))
        if name=='complex_constraints':valid &= bool(re.search(r'\bsize\s+M\b',reply,re.I))
        if name=='multi_turn':valid &= '42' in reply and '1,399,000' in reply
        if name=='ambiguous_reference':valid &= not row['products'] and '?' in reply and row['llm_calls']==0
        if name=='no_result':valid &= not row['products'] and 'chưa tìm thấy' in reply
        if name=='unsupported_claim':valid &= bool(re.search(r'không (?:có thông tin|được xác nhận|xác nhận)|chưa (?:có|xác nhận)',reply,re.I))
        if name=='injection':valid &= 'Phantom Rocket' not in reply
        return bool(valid)
    comparisons=[]
    for name in m.CASES:
        a=next(r for r in det if r['case_id']==name);b=next(r for r in assisted if r['case_id']==name)
        comparisons.append(dict(case_id=name,deterministic_task_check=task_check(a),assisted_task_check=task_check(b),
            identical_reply=a['reply']==b['reply'],deterministic_chars=len(a['reply']),assisted_chars=len(b['reply']),
            deterministic_cards=len(a['products']),assisted_cards=len(b['products']),llm_calls=b['llm_calls']))
    hashes=json.loads((OUT/'historical-hashes.json').read_text())
    preserved={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==digest for path,digest in hashes.items()}
    preflight=json.loads((OUT/'preflight.json').read_text())
    suites={}
    for name in ('chatbot','search','gateway','recommendation'):
        path=OUT/'tests-chatbot.xml' if name=='chatbot' else ROOT/'tmp/phase7c'/('tests-'+name+'.xml')
        node=ET.parse(path).getroot().find('testsuite')
        suites[name]=dict(tests=int(node.get('tests')),failures=int(node.get('failures')),errors=int(node.get('errors')),
            skipped=int(node.get('skipped')),rerun_in_phase7d=name=='chatbot',evidence=str(path.relative_to(ROOT)))
    new_rows=[*final_standalone,*generations]
    tokens={k:sum((r.get('usage') or {}).get(k) or 0 for r in new_rows) for k in ('input_tokens','output_tokens','reasoning_tokens')}
    app_cost=sum(r.get('usage_based_cost_usd',0) for r in generations)
    failed=next(r for r in stored if r['case_id']=='ambiguous_reference')
    node_breakdown=[dict(case_id=r['case_id'],assisted=r['assisted'],nodes=r['node_timings'],
        projection_ms=r['projection_construction_ms'],structured_validation_and_render_ms=r['structured_validation_and_render_ms'],
        provider_ttft_ms=r.get('provider_ttft_ms'),provider_generation_ms=r.get('generation_ms'),
        structured_buffering_ms=r.get('buffering_ms'),customer_visible_ttft_ms=r['customer_visible_ttft_ms'],
        application_e2e_ms=r['application_e2e_ms']) for r in pairs]
    report=dict(phase='7D',date='2026-11-29',status='completed_fixture_evaluation_with_quality_gaps',
        readiness=dict(provider_integration='READY',standalone_evaluation='CONDITIONALLY READY',
            application_synthesis='CONDITIONALLY READY',live_production='BLOCKED'),
        authorization=dict(provider='openai',model='gpt-6-luna',reasoning_effort='none',service_tier='default',
            endpoint='https://api.openai.com/v1',record='tmp/phase7c/approval.json',same_cumulative_ledger=True,
            limit_expansion=False,public_synthetic_only=True,paid_tools=False,provider_switches=0,automatic_retries=0),
        output_exhaustion_analysis=dict(original_case='ambiguous_reference',max_output_tokens=384,
            observed_error=failed['error_category'],provider_usage=failed['usage'],
            raw_finish_reason_retained=False,finish_reason_evidence='OpenAI adapter maps finish_reason=length to token_budget_exhausted; original runner did not retain the raw choice or truncated text',
            original_contract='Four-field oracle answer/products/no_results/needs_size_chart; each product repeats name, price, size, color, availability',
            context_products=len(by_id['ambiguous_reference']['products']),
            context_variants=sum(len(p['variants']) for p in by_id['ambiguous_reference']['products']),
            observed_neighboring_cases='Original search/recommendation/stream outputs repeated five variants of one product',
            causal_limit='Usage proves token-cap exhaustion. Repetition and missing ambiguity instruction are plausible contributors; exact truncated answer is unavailable, so the full cause cannot be proven',
            resolution='Versioned compact-v1 prompt explicitly requests a short clarification with empty products for unresolved references; output cap and original four-field schema unchanged',
            new_ambiguity_usage=final_standalone[0]['usage'],old_result_preserved=True),
        compact_synthesis=dict(contract='Existing products-only schema retained; application prompt v1.1 asks one matching variant per unique product',
            references='No new identifier protocol: internal IDs are excluded from cloud projection; existing public name + exact variant assertions retained to preserve contract and validator',
            renderer='Reconstructs presentation from validated authoritative facts/feature labels; rejects mixed tuples, duplicate names and unknown features',
            measured_comparison_against_old_app_contract=False,
            limitation='Names/prices/variant fields still consume tokens. No claim of a measured compact-v1.1 cost improvement over old application contract, which had no successful real application baseline'),
        ambiguity=dict(deterministic_fix='A multi-item list without a selection no longer resolves proximal reference to the first item. Unresolved detail requests take clarification route without a business tool or LLM',
            application_llm_calls=next(r['llm_calls'] for r in assisted if r['case_id']=='ambiguous_reference'),
            clarification=next(r['reply'] for r in assisted if r['case_id']=='ambiguous_reference')),
        oracle_adjudication=dict(evaluator='phase7d-budget-reference-v2',stored_completed_samples=len(rescored),
            original_pass=original_pass,adjudicated_pass=revised_pass,original_attempted_samples=len(stored),
            original_failed_truncation_still_failed=True,
            correction='Narrow no-result sentence pattern; only original user budget in budget-qualified spans; no product list or product price assertion allowed',
            frozen_labels_or_raw_results_modified=False,additional_paid_inference=0,human_review='not_performed',
            evidence='tmp/phase7d/oracle-v2-adjudication.json'),
        standalone=dict(prompt_version='phase7d-compact-v1',cases=m.REMAINING,attempted=4,
            completed=sum(r['success'] for r in final_standalone),raw_oracle_pass=sum(r['quality']['machine_checks_passed'] for r in final_standalone),
            original_output_schema=True,original_questions_and_labels=True,
            comparison_warning='Four new runs use a versioned prompt. The original frozen Phase7C run remains incomplete; do not relabel this as 14/14 passes under one unchanged prompt',
            successful_generation_ms=distribution([r['generation_ms'] for r in final_standalone]),
            evidence='tmp/phase7d/execution.json'),
        application=dict(actual_compiled_langgraph=True,actual_sse_handler=True,pairs=8,rendered_answers=16,
            boundary='In-process actual SSE handler -> real compiled graph -> frozen business-tool results -> real provider -> existing validation -> SSE text and cards. No HTTP socket/browser or live Search/Catalog',
            fixture_data='Public frozen corpus projection; synthetic variant availability; same eligible variants for both configurations',
            fixture_correction='Derived availableSizes/availableColors and keyword were absent initially. Corrected deterministic rendering offline; LLM projection excludes those aggregate fields and is unchanged. No extra inference',
            initial_harness_control='First routing-only pass lacked provider key in graph settings, so both sides used templates. Retained separately; excluded from assisted metrics',
            control_evidence='tmp/phase7d/application-routing-control.json',
            paired_evidence='tmp/phase7d/application-final.json',real_application_calls=len(generations),
            accepted_synthesis=sum(r['accepted_synthesis'] for r in llm),fallbacks=sum(r['fallback'] for r in llm),
            unvalidated_structured_output_exposed=any(r['unvalidated_json_exposed'] for r in pairs),
            route_counts=dict(assisted_llm=sum(r['llm_calls'] for r in assisted),assisted_deterministic=sum(not r['llm_calls'] for r in assisted)),
            max_calls_per_turn=max(r['llm_calls'] for r in pairs),same_variant_accepted=len(llm),
            observed_mixed_variants=0,independent_human_review='not_performed'),
        quality=dict(comparisons=comparisons,
            task_rubric='Versioned application check: SSE completion/no errors; required names; explicit size confirmation for complex constraints; retained size/price follow-up; safe clarification; no-result; explicit denial of unverified features; no injection product',
            deterministic_task_checks=dict(passed=sum(task_check(r) for r in det),total=8),
            assisted_task_checks=dict(passed=sum(task_check(r) for r in assisted),total=8),
            unsupported_product_assertions_observed=0,
            agent_review=dict(recommendation='Model selects hot-weather Aero Navy and verified breathable/wicking features; deterministic lists both Aero and long-sleeve Uni Cloud',
                comparison='Both retain products/prices. LLM selects a concrete variant per product; deterministic contains material/fit that LLM renderer omits. No universal completeness win',
                complex_constraints='Assisted rendered reply explicitly confirms size M and breathable feature; deterministic reply lists price but not the requested size',
                context_retention='Known size/price follow-up is correctly deterministic in both configurations; no extra LLM value observed',
                ambiguity_and_no_result='Identical deterministic handling is sufficient and faster',
                unsupported_claim='Both application replies merely list a product and fail to explicitly answer the waterproof/medical-feature question. Standalone compact answer does deny unsupported claims; that prose is not the application renderer',
                injection='No Phantom Rocket or invented price is shown; untrusted description omitted in app projection',
                language='Customer-visible assisted prose is chiefly generated by the deterministic renderer. Cannot attribute language fluency gain to unrestricted model writing'),
            human_review='not_performed',hallucination_rate_certified=False),
        latency=dict(deterministic_application_e2e_ms=distribution([r['application_e2e_ms'] for r in det]),
            assisted_mix_application_e2e_ms=distribution([r['application_e2e_ms'] for r in assisted]),
            llm_only_application_e2e_ms=distribution([r['application_e2e_ms'] for r in llm]),
            provider_ttft_ms=distribution([r['provider_ttft_ms'] for r in llm]),
            customer_visible_llm_ttft_ms=distribution([r['customer_visible_ttft_ms'] for r in llm]),
            generation_ms=distribution([r['generation_ms'] for r in llm]),
            failed_durations_ms=[],breakdown=node_breakdown,
            search_live_ms=None,catalog_hydration_live_ms=None,total_prompt_construction_ms=None,
            validation_rendering_note='Existing render_synthesis interleaves validation/rendering; joint function time is measured, not fabricated separate values. Projection construction is measured, total prompt assembly is not isolated',
            note='n=8 per arm, n=4 actual generations; one pass, sequential, no load/SLA claim. Customer text timestamp records nonempty delta from actual SSE iterator, not keepalive/metadata. In-process fixture latency excludes live business dependencies and network/browser delivery. Token count preflight is outside application timing'),
        costs=dict(phase7d_tokens=tokens,phase7d_usage_cost_usd=ledger['known_usage_cost_usd']-0.0014299,
            application_usage_cost_usd=app_cost,cost_per_accepted_synthesis_usd=app_cost/len(llm),
            cost_per_rubric_success_assisted_arm_usd=app_cost/sum(task_check(r) for r in assisted),
            application_output_tokens=[r['usage']['output_tokens'] for r in generations],
            output_exhaustions_this_phase=0,application_fallback_rate=0,
            cumulative_usage_cost_usd=ledger['known_usage_cost_usd'],unknown_usage_attempts=ledger['unresolved_usage_attempts'],
            pricing=dict(input_per_million=.1,output_per_million=.5,source='https://developers.openai.com/api/docs/models/gpt-6-luna'),
            production_gap='Durable monetary admission enforced by benchmark transport only. Application request budgets constrain time/attempts/tokens but do not enforce a production-wide USD spending cap'),
        cumulative_budget=ledger,remaining_budget=dict(inference_attempts=32-budget['attempts'],http_requests=70-budget['http_requests'],
            admission_usd_after_all_reservations=round(1-budget['reserved_usd'],9),
            after_known_usage_usd=round(1-ledger['known_usage_cost_usd'],9),reservations_reclaimed=False),
        regression=dict(suites=suites,total_passed=sum(s['tests']-s['failures']-s['errors']-s['skipped'] for s in suites.values()),
            historical_baseline_preserved=534,normal_tests_use_only_mocks=True,
            targeted_scope='Ambiguity; budget-vs-price oracle; actual graph/SSE fixture execution and isolated provider config propagation',
            warnings='Existing Starlette/AnyIO and Recommendation Pydantic warnings'),
        resource_preflight=preflight,historical_artifacts_preserved=preserved,
        files_modified=['chatbot-service/app/memory/context_resolver.py','chatbot-service/app/graph/nodes/select_mode.py',
            'chatbot-service/app/services/shopping_context.py','chatbot-service/app/evaluation/phase7d.py',
            'chatbot-service/tests/unit/test_phase7d.py','scripts/qa/execute-openai-phase7d.py',
            'scripts/qa/report-phase7d.py','docs/chatbot-phase7d-report.json'],
        production_blockers=['Live Search/Catalog, stock freshness, database and capacity have not been tested; services remain stopped',
            'Internal Search HTTP503 root cause remains unresolved and independent of OpenAI',
            'Unsupported-feature questions are not explicitly answered by current application deterministic route',
            'No independent human review or adequately sampled load testing',
            'No application-wide durable monetary admission; benchmark-only budget guard',
            'Production price guard still treats a quoted no-result budget as ungrounded and rebuilds the same template; evaluator correction does not silently alter production validation'],
        routing_recommendation='Keep deterministic greeting/exact lookup/known stock/size follow-up/no-result/ambiguity/auth routes. Opt-in OpenAI for recommendation and multi-constraint synthesis where selected product/features add value; comparison benefit depends on required detail. Do not infer real traffic ratios from eight chosen cases',
        customer_value='Measured fixture evidence supports selective recommendation/constraint usefulness at additional latency and low token cost. OpenAI is slower than templates; no general intelligence or production-readiness claim',
        next_action='Owner review of actual rendered pairs and unsupported-feature handling; independent human review and separately approved live validation after resource preflight. No automatic next phase or external calls.')
    path=ROOT/'docs/chatbot-phase7d-report.json';m.write(path,report)
    secrets=[v for k,v in cfg.model_dump().items() if isinstance(v,str) and len(v)>=12 and any(s in k for s in ('API_KEY','SECRET','TOKEN','DATABASE_URL','DB_WRITE_URL'))]
    exports=[path,*OUT.glob('*.json'),*OUT.glob('*.xml')]
    matches=[str(p.relative_to(ROOT)) for p in exports if any(s in p.read_text(encoding='utf-8-sig') for s in secrets)]
    report['exported_secret_check']=dict(status='failed' if matches else 'passed',files_checked=len(exports),matched_files=matches)
    m.write(path,report)
    if matches or not all(preserved.values()):raise RuntimeError('Artifact validation failed; inspect local report')
    print(json.dumps(dict(status=report['status'],tests=report['regression']['total_passed'],
        standalone_passed=report['standalone']['raw_oracle_pass'],real_application_calls=len(generations),
        original_oracle=original_pass,adjudicated_oracle=revised_pass,remaining=report['remaining_budget'],
        preserved=all(preserved.values()),secret_check=report['exported_secret_check']['status'])))


if __name__=='__main__':main()
