import asyncio,json
import httpx,pytest
from app.config.settings import Settings
from app.providers.gemini_provider import GeminiProvider
from app.providers.base_provider import ModelTarget,ProviderError,Usage
from app.routing import fallback_router
from app.routing.model_router import configured_target,targets
from app.policy.llm_privacy import prepare_messages

TARGET=ModelTarget('gemini','gemini-3.8-flash')
MESSAGES=[{'role':'system','content':'Chỉ JSON.'},{'role':'user','content':'Gợi ý áo.'},{'role':'assistant','content':'Bạn cần size nào?'},{'role':'user','content':'M'}]


def config(**kwargs):
    values=dict(_env_file=None,MODEL_PROVIDER='gemini',GEMINI_MODEL=TARGET.model,GEMINI_API_KEY='synthetic-key',
        LLM_FAST_PROVIDER='',LLM_FAST_MODEL='',LLM_RETRY_BACKOFF_SECONDS=0,
        LLM_ALLOWED_PROVIDERS=['gemini'],  # Explicit isolated adapter test, not runtime default.
        LLM_APPROVED_FALLBACKS=['openai:paid','anthropic:paid'],OPENAI_API_KEY='synthetic-openai',ANTHROPIC_API_KEY='synthetic-anthropic')
    return Settings(**{**values,**kwargs})


def payload(text='{"products":[]}'):
    return {'candidates':[{'content':{'parts':[{'thought':True,'text':'private reasoning'},{'text':text}]},'finishReason':'STOP'}],
        'usageMetadata':{'promptTokenCount':10,'candidatesTokenCount':8,'thoughtsTokenCount':4,'totalTokenCount':22}}


async def test_native_json_contract_history_usage_and_no_key_in_url():
    def handler(request):
        assert request.url.path=='/v1beta/models/gemini-3.8-flash:generateContent'
        assert not request.url.query and request.headers['x-goog-api-key']=='synthetic-key'
        body=json.loads(request.content)
        assert [c['role'] for c in body['contents']]==['user','model','user']
        assert body['systemInstruction']['parts'][0]['text']=='Chỉ JSON.'
        assert body['generationConfig']['responseMimeType']=='application/json'
        assert body['generationConfig']['responseJsonSchema']=={'type':'object'}
        assert body['generationConfig']['thinkingConfig']['thinkingLevel']=='LOW'
        assert 'synthetic-key' not in request.content.decode()
        return httpx.Response(200,json=payload())
    result=await GeminiProvider(config(GEMINI_RESPONSE_SCHEMA={'type':'object'}),httpx.MockTransport(handler)).complete(TARGET,MESSAGES,temperature=0,max_tokens=384)
    assert result.text=='{"products":[]}' and result.usage==Usage(10,12)


async def test_tool_mapping_uses_only_declared_business_functions():
    tools=[{'type':'function','function':{'name':'search_products','description':'search','parameters':{'type':'object'}}}]
    def handler(request):
        body=json.loads(request.content)
        assert body['tools'][0]['functionDeclarations'][0]['name']=='search_products'
        assert 'responseMimeType' not in body['generationConfig']
        data=payload();data['candidates'][0]['content']['parts']=[{'functionCall':{'name':'search_products','args':{'query':'áo'}}}]
        return httpx.Response(200,json=data)
    result=await GeminiProvider(config(),httpx.MockTransport(handler)).complete(TARGET,MESSAGES,temperature=0,max_tokens=384,tools=tools)
    assert result.tool_call==('search_products',{'query':'áo'})


async def test_sse_final_usage_is_cumulative_and_thoughts_not_displayed():
    values=[{'candidates':[{'content':{'parts':[{'thought':True,'text':'hidden'}]}}]},
        {'candidates':[{'content':{'parts':[{'text':'{"products":[]}' }]}}]},payload('')]
    def handler(request):
        assert request.url.params['alt']=='sse'
        return httpx.Response(200,content=''.join('data: '+json.dumps(v)+'\n\n' for v in values),headers={'content-type':'text/event-stream'})
    chunks=[c async for c in GeminiProvider(config(),httpx.MockTransport(handler)).stream(TARGET,MESSAGES,temperature=0,max_tokens=384)]
    assert ''.join(c.text for c in chunks)=='{"products":[]}'
    assert chunks[-1].finished and chunks[-1].usage==Usage(10,12)


@pytest.mark.parametrize('status,category,retryable',[(400,'invalid_request',False),(401,'authentication',False),(403,'authentication',False),(429,'rate_limit',False),(503,'unavailable',True)])
async def test_http_failures_normalized_without_body_or_secret(status,category,retryable):
    adapter=GeminiProvider(config(),httpx.MockTransport(lambda _:httpx.Response(status,json={'error':{'message':'private synthetic-key'}})))
    with pytest.raises(ProviderError) as caught:await adapter.complete(TARGET,MESSAGES,temperature=0,max_tokens=384)
    assert caught.value.category==category and caught.value.retryable==retryable
    assert 'synthetic-key' not in str(caught.value)


@pytest.mark.parametrize('value,category',[(payload(''),'incomplete_response'),({'candidates':[]},'empty_response'),
    ({'promptFeedback':{'blockReason':'SAFETY'}},'safety_blocked'),([], 'invalid_response')])
async def test_malformed_or_blocked_completion(value,category):
    adapter=GeminiProvider(config(),httpx.MockTransport(lambda _:httpx.Response(200,json=value)))
    with pytest.raises(ProviderError,match=category):await adapter.complete(TARGET,MESSAGES,temperature=0,max_tokens=384)


async def test_incomplete_stream_is_rejected():
    event={'candidates':[{'content':{'parts':[{'text':'partial'}]}}]}
    adapter=GeminiProvider(config(),httpx.MockTransport(lambda _:httpx.Response(200,content='data: '+json.dumps(event)+'\n\n')))
    with pytest.raises(ProviderError,match='incomplete_stream'):
        async for _ in adapter.stream(TARGET,MESSAGES,temperature=0,max_tokens=384):pass


def test_free_route_never_uses_paid_primary_advanced_or_fallback():
    cfg=config(LLM_ADVANCED_PROVIDER='openai',LLM_ADVANCED_MODEL='paid')
    assert configured_target(cfg,'advanced')==TARGET
    assert targets(cfg)==targets(cfg,'advanced')==[TARGET]
    assert targets(config(GEMINI_API_KEY=''))==[]


async def test_quota_stops_router_without_retries_or_other_provider(monkeypatch):
    requests=[]
    def handler(request):requests.append(request);return httpx.Response(429)
    monkeypatch.setattr(fallback_router,'build_provider',lambda cfg,target:GeminiProvider(cfg,httpx.MockTransport(handler)))
    assert await fallback_router.complete(config(LLM_RETRIES_PER_MODEL=2),MESSAGES) is None
    assert len(requests)==1


async def test_cancellation_closes_in_flight_transport():
    closed=[]
    async def handler(request):
        try:await asyncio.sleep(30)
        finally:closed.append(True)
    task=asyncio.create_task(GeminiProvider(config(),httpx.MockTransport(handler)).complete(TARGET,MESSAGES,temperature=0,max_tokens=384))
    await asyncio.sleep(.01);task.cancel()
    with pytest.raises(asyncio.CancelledError):await task
    assert closed


def test_google_key_is_private_even_outside_shopping_context():
    assert prepare_messages([{'role':'user','content':'AIza'+'x'*35}],'block') is None
    assert prepare_messages([{'role':'user','content':'AQ.'+'x'*35}],'block') is None


@pytest.mark.parametrize('wrong_price',[False,True])
async def test_native_gemini_stream_integrates_with_existing_graph_validation_and_cards(http_client,monkeypatch,wrong_price):
    from unittest.mock import AsyncMock
    from app.config.settings import settings
    from app.tools.registry import registry
    from app.graph.nodes import save_result
    cfg=config()
    for key in ('MODEL_PROVIDER','GEMINI_MODEL','GEMINI_API_KEY','LLM_FAST_PROVIDER','LLM_FAST_MODEL','LLM_APPROVED_FALLBACKS','GEMINI_JSON_OUTPUT','LLM_ALLOWED_PROVIDERS'):
        monkeypatch.setattr(settings,key,getattr(cfg,key))
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)
    monkeypatch.setattr(settings,'LLM_SHOPPING_SYNTHESIS_ENABLED',True)
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    item={'productId':'synthetic-p','slug':'synthetic-shirt','name':'Áo kiểm thử','priceMin':400000,'verifiedFeatures':['breathable'],
        'matchingVariants':[{'size':'M','color':'Đen','price':400000,'available':1}]}
    definition,_=registry.get('recommend_products')
    monkeypatch.setitem(registry._tools,'recommend_products',(definition,AsyncMock(return_value={'items':[item]})))
    text=json.dumps({'products':[{'name':'Áo kiểm thử','price':1 if wrong_price else 400000,'size':'M','color':'Đen','available':True,'features':['breathable']}]},ensure_ascii=False)
    transport=httpx.MockTransport(lambda _:httpx.Response(200,content='data: '+json.dumps(payload(text))+'\n\n',headers={'content-type':'text/event-stream'}))
    monkeypatch.setattr(fallback_router,'build_provider',lambda c,t:GeminiProvider(c,transport))
    response=await http_client.post('/chat/stream',json={'sessionId':'synthetic-gemini-'+str(wrong_price),'message':'Gợi ý áo thoáng khí','isNewSession':True})
    await save_result.drain_pending_saves()
    events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
    final=next(event for event in events if event.get('done'))
    assert final['products'][0]['slug']=='synthetic-shirt' and final['products'][0]['price']==400000
    assert '400,000đ' in final['reply'] and '1đ' not in final['reply']
    assert all('"products"' not in event.get('delta','') for event in events)
