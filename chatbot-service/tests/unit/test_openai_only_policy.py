"""Default runtime rejects foreign-provider egress even with stale config/keys."""
from unittest.mock import Mock
import pytest
from app.config.settings import Settings
from app.providers.base_provider import ModelTarget,ProviderError
from app.routing import fallback_router as engine
from app.routing.model_router import targets,available

MESSAGES=[{'role':'user','content':'Synthetic sports question'}]

def config(**changes):
    values=dict(_env_file=None,OPENAI_API_KEY='synthetic-openai',
        ANTHROPIC_API_KEY='synthetic-legacy',GEMINI_API_KEY='synthetic-legacy',
        LLM_RETRIES_PER_MODEL=0,LLM_RETRY_BACKOFF_SECONDS=0)
    values.update(changes)
    return Settings(**values)

def test_default_runtime_uses_approved_openai_model():
    cfg=config()
    assert cfg.MODEL_PROVIDER=='openai' and cfg.MODEL_NAME=='gpt-6-luna'
    assert cfg.OPENAI_REASONING_EFFORT=='none'
    assert cfg.LLM_ALLOWED_PROVIDERS==['openai']
    assert targets(cfg)==[ModelTarget('openai','gpt-6-luna')]
    assert targets(cfg,'advanced')==[ModelTarget('openai','gpt-6-luna')]

def test_stale_foreign_fallbacks_cannot_authorize_egress():
    cfg=config(LLM_APPROVED_FALLBACKS=['anthropic:legacy','gemini:legacy','openai:gpt-6-luna'])
    assert targets(cfg)==[ModelTarget('openai','gpt-6-luna')]
    assert not available(cfg,ModelTarget('anthropic','legacy'))
    assert not available(cfg,ModelTarget('gemini','legacy'))

@pytest.mark.parametrize('provider',['anthropic','gemini'])
def test_stale_primary_or_advanced_provider_fails_closed(provider):
    assert targets(config(MODEL_PROVIDER=provider,MODEL_NAME='legacy',GEMINI_MODEL='legacy'))==[]
    cfg=config(LLM_ADVANCED_PROVIDER=provider,LLM_ADVANCED_MODEL='legacy')
    assert targets(cfg,'advanced')==[]

@pytest.mark.parametrize('provider',['anthropic','gemini'])
def test_factory_enforces_policy_before_legacy_constructor(monkeypatch,provider):
    factory=Mock(side_effect=AssertionError('Foreign provider must never be constructed'))
    monkeypatch.setattr(engine,'AnthropicProvider' if provider=='anthropic' else 'GeminiProvider',factory)
    with pytest.raises(ProviderError) as error:
        engine.build_provider(config(),ModelTarget(provider,'legacy'))
    assert error.value.category=='provider_not_allowed'
    factory.assert_not_called()

@pytest.mark.parametrize('stream',[False,True])
async def test_provider_failure_returns_deterministic_fallback_not_foreign_provider(monkeypatch,stream):
    calls=[]
    class Failed:
        async def complete(self,target,*args,**kwargs):
            calls.append(target.provider);raise ProviderError('unavailable',True)
        async def stream(self,target,*args,**kwargs):
            calls.append(target.provider);raise ProviderError('unavailable',True)
            yield  # async-generator contract
    monkeypatch.setattr(engine,'build_provider',lambda *_:Failed())
    cfg=config(LLM_APPROVED_FALLBACKS=['anthropic:legacy','gemini:legacy'])
    if stream:assert [t async for t in engine.stream(cfg,MESSAGES)]==[]
    else:assert await engine.complete(cfg,MESSAGES) is None
    assert calls==['openai']

async def test_missing_openai_key_never_uses_other_configured_keys(monkeypatch):
    factory=Mock(side_effect=AssertionError('No provider dispatch without OpenAI key'))
    monkeypatch.setattr(engine,'build_provider',factory)
    cfg=config(OPENAI_API_KEY='',LLM_APPROVED_FALLBACKS=['anthropic:legacy','gemini:legacy'])
    assert await engine.complete(cfg,MESSAGES) is None
    assert [t async for t in engine.stream(cfg,MESSAGES)]==[]
    factory.assert_not_called()

def test_disabling_external_inference_remains_effective():
    assert targets(config(LLM_EXTERNAL_ENABLED=False))==[]

def test_explicit_legacy_test_configuration_does_not_change_runtime_defaults():
    # Retain isolated adapter regression coverage, never enabled by key presence.
    legacy=config(MODEL_PROVIDER='anthropic',MODEL_NAME='legacy',LLM_ALLOWED_PROVIDERS=['anthropic'])
    assert targets(legacy)==[ModelTarget('anthropic','legacy')]
    assert config().LLM_ALLOWED_PROVIDERS==['openai']

@pytest.mark.parametrize('stream',[False,True])
async def test_graph_keeps_product_fallback_and_rejects_caller_provider_override(http_client,monkeypatch,stream):
    import json
    from unittest.mock import AsyncMock
    from app.config.settings import settings
    from app.tools.registry import registry
    from app.graph.nodes import save_result
    cfg=config()
    for key,value in cfg.model_dump().items():
        if key.startswith(('LLM_','MODEL_','OPENAI_','ANTHROPIC_','GEMINI_')):
            monkeypatch.setattr(settings,key,value)
    monkeypatch.setattr(settings,'LLM_APPROVED_FALLBACKS',['anthropic:legacy','gemini:legacy'])
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)
    monkeypatch.setattr(settings,'LLM_SHOPPING_SYNTHESIS_ENABLED',True)
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    definition,_=registry.get('recommend_products')
    item=dict(productId='synthetic-only',slug='synthetic-only',name='Áo kiểm thử',
        description='Áo thể thao.',priceMin=400000,priceMax=400000,totalAvailable=1,
        matchingVariants=[dict(size='M',color='Đen',price=400000,available=1)])
    monkeypatch.setitem(registry._tools,'recommend_products',(definition,AsyncMock(return_value={'items':[item]})))
    calls=[]
    class Failed:
        async def complete(self,target,*args,**kwargs):
            calls.append(target.provider);raise ProviderError('unavailable',True)
        async def stream(self,target,*args,**kwargs):
            calls.append(target.provider);raise ProviderError('unavailable',True)
            yield
    monkeypatch.setattr(engine,'build_provider',lambda *_:Failed())
    response=await http_client.post('/chat/stream' if stream else '/chat',json={
        'sessionId':'only-openai-'+str(stream),'message':'Gợi ý áo tập','isNewSession':True,
        'MODEL_PROVIDER':'anthropic','LLM_ALLOWED_PROVIDERS':['anthropic','gemini']})
    assert response.status_code==200
    if stream:
        events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        body=next(e for e in events if e.get('done'))
        assert body['products'][0]['slug']=='synthetic-only'
    else:body=response.json()
    assert '400,000' in body['reply']
    assert calls==['openai'] and settings.LLM_ALLOWED_PROVIDERS==['openai']
    await save_result.drain_pending_saves()
