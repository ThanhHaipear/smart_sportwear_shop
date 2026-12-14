import importlib.util
from pathlib import Path
from app.config.settings import Settings
from app.evaluation.phase4 import messages_for,scan_public

spec=importlib.util.spec_from_file_location('phase7_cloud',Path(__file__).parents[3]/'scripts/qa/benchmark-phase7-cloud.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_cloud_preparation_is_bounded_and_uses_only_public_synthetic_payloads():
    config=Settings(_env_file=None,ANTHROPIC_API_KEY='',OPENAI_API_KEY='',JWT_ACCESS_SECRET='',SEARCH_SERVICE_TOKEN='',CATALOG_SERVICE_TOKEN='',CHATBOT_DATABASE_URL='',DB_WRITE_URL='')
    cases,secrets,report,budget=module.prepare(config)
    assert len(cases)==14 and report['network_requests']==0 and report['status']=='blocked_missing_key'
    assert report['planned_inferences_without_retries']==29<=budget.max_attempts
    assert budget.max_http_requests>=1+2*budget.max_attempts
    assert not report['budget_approved'] and budget.max_usd==1
    assert {'ambiguous_reference','unsupported_claim','injection','complex_constraints'}<={c['id'] for c in cases}
    for case in cases:scan_public(messages_for(case,secrets),secrets)
