import importlib.util
from pathlib import Path
from types import SimpleNamespace

spec=importlib.util.spec_from_file_location('cloud_readiness',Path(__file__).parents[3]/'scripts/qa/check-cloud-benchmark-readiness.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def config(**overrides):
    return SimpleNamespace(**({'LLM_FAST_PROVIDER':'','LLM_FAST_MODEL':'','MODEL_PROVIDER':'openai','MODEL_NAME':'test',
        'OPENAI_API_KEY':'','ANTHROPIC_API_KEY':'','LLM_EXTERNAL_ENABLED':False}|overrides))


def test_missing_key_is_blocked_without_inference():
    result=module.readiness(config())
    assert result['status']=='blocked_configuration'
    assert result['network_requests']==result['inference_requests']==0
    assert result['cloud_latency_ms'] is result['cost_usd'] is None


def test_present_key_is_neither_exposed_nor_claimed_valid():
    result=module.readiness(config(OPENAI_API_KEY='sensitive-test-value'))
    assert result['status']=='configuration_present_not_verified'
    assert result['remote_key_validity']=='not_checked'
    assert 'sensitive-test-value' not in str(result)


def test_unsupported_provider_does_not_report_ready():
    assert not module.readiness(config(MODEL_PROVIDER='gemini',OPENAI_API_KEY='test'))['supported_by_current_adapter']


def test_fast_route_uses_matching_provider_credential():
    result=module.readiness(config(LLM_FAST_PROVIDER='anthropic',LLM_FAST_MODEL='fast-test',OPENAI_API_KEY='test'))
    assert result['provider']=='anthropic' and result['model']=='fast-test'
    assert not result['credential_present']
