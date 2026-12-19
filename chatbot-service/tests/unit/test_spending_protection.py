"""Real reservation Lua on embedded FakeRedis/Lua; no daemon or provider HTTP.

Shared FakeServer clients simulate workers. This is not live Redis/failover proof.
"""
import asyncio
import copy
import json
from decimal import Decimal
from unittest.mock import AsyncMock,patch

import fakeredis
import fakeredis.aioredis
import pytest
from app.config.settings import Settings,settings
from app.routing import spending,fallback_router
from app.routing.request_budget import request_budget
from app.providers.base_provider import ModelTarget,Completion,Usage,StreamChunk,ProviderError,PartialStreamError

TARGET=ModelTarget('openai','gpt-6-luna')
MESSAGES=[{'role':'user','content':'Synthetic shopping question'}]


def config(**updates):
    values=dict(_env_file=None,CHATBOT_ENV='test',MODEL_PROVIDER='openai',MODEL_NAME=TARGET.model,
        OPENAI_API_KEY='synthetic-provider-key',OPENAI_REASONING_EFFORT='none',
        LLM_PROTECTION_ENABLED=True,LLM_PROTECTION_IDENTITY_SECRET='synthetic-cost-identity-secret-at-least-32-bytes',
        LLM_PROTECTION_DAILY_USD='1',LLM_PROTECTION_REQUEST_USD='.01',
        LLM_PROTECTION_USER_RPM=1000,LLM_PROTECTION_GUEST_RPM=1000,LLM_PROTECTION_ALL_GUESTS_RPM=10000,
        LLM_MAX_OUTPUT_TOKENS=64,LLM_RETRIES_PER_MODEL=0,LLM_APPROVED_FALLBACKS=[],
        LLM_PRICING={'openai:gpt-6-luna':{'input_per_million':.1,'output_per_million':.5}})
    values.update(updates);return Settings(**values)


def turn(cfg,subject='guest-one',user=None,key=None):
    with request_budget(cfg,session_id=subject,user_id=user,request_id=key) as value:return value


async def provision(cfg,monkeypatch,*,two_clients=False):
    server=fakeredis.FakeServer()
    clients=[fakeredis.aioredis.FakeRedis(server=server,decode_responses=True) for _ in range(2 if two_clients else 1)]
    prefix=cfg.LLM_PROTECTION_NAMESPACE
    await clients[0].hset(prefix+':control',mapping={'enabled':'1','policy':spending.policy(cfg),'epoch':cfg.LLM_PROTECTION_EPOCH})
    await clients[0].hset(prefix+':wallet',mapping={'epoch':cfg.LLM_PROTECTION_EPOCH})
    stores=[spending.RedisSpendingStore(client) for client in clients]
    sequence=iter(range(10000))
    monkeypatch.setattr(spending,'store_for',lambda _:stores[next(sequence)%len(stores)])
    return clients[0],stores[0]


async def reserve(cfg,budget):return await spending.admit(cfg,TARGET,MESSAGES,64,None,budget)


async def wallet(client,cfg,day):
    value=await client.hgetall(cfg.LLM_PROTECTION_NAMESPACE+':wallet')
    return {k:int(value.get(f'd:{day}:{k}',0)) for k in ('held','spent','pending','unknown')}


async def test_admission_reconcile_is_idempotent_and_releases_only_known_excess(monkeypatch):
    cfg=config();client,_=await provision(cfg,monkeypatch)
    ticket=await reserve(cfg,turn(cfg));day=await client.hget(ticket.keys[2],'day')
    before=await wallet(client,cfg,day)
    assert await client.hget(ticket.keys[2],'input_rate')=='100000000'
    assert await client.hget(ticket.keys[2],'target')=='openai:gpt-6-luna'
    assert before=={'held':282000,'spent':0,'pending':1,'unknown':0}
    assert await spending.settle(ticket,Usage(100,20,10))
    assert await spending.settle(ticket,Usage(100,20,10))
    assert await wallet(client,cfg,day)=={'held':0,'spent':20000,'pending':0,'unknown':0}
    assert await client.ttl(ticket.keys[2])>0


async def test_global_concurrent_reservations_across_fake_worker_clients(monkeypatch):
    cfg=config(LLM_PROTECTION_DAILY_USD='.001');client,_=await provision(cfg,monkeypatch,two_clients=True)
    tickets=await asyncio.gather(*(reserve(cfg,turn(cfg,subject='guest-'+str(i))) for i in range(100)))
    admitted=[t for t in tickets if t is not False]
    assert len(admitted)==3
    day=await client.hget(admitted[0].keys[2],'day');totals=await wallet(client,cfg,day)
    assert totals['held']==846000 and totals['held']+totals['spent']<=1000000
    assert totals['pending']==3


async def test_per_request_cap_shared_by_parallel_calls_and_unknowns(monkeypatch):
    cfg=config(LLM_PROTECTION_REQUEST_USD='.0004');client,_=await provision(cfg,monkeypatch)
    budget=turn(cfg)
    tickets=await asyncio.gather(*(reserve(cfg,budget) for _ in range(10)))
    assert sum(t is not False for t in tickets)==1
    ticket=next(t for t in tickets if t is not False)
    assert not await spending.settle(ticket,None)
    assert not await spending.settle(ticket,None)
    day=await client.hget(ticket.keys[2],'day')
    assert await wallet(client,cfg,day)=={'held':282000,'spent':0,'pending':1,'unknown':1}
    assert await client.ttl(ticket.keys[2])==-1
    assert await spending.settle(ticket,Usage(10,4))
    assert (await wallet(client,cfg,day))['unknown']==0


async def test_duplicate_request_owned_by_one_worker_only(monkeypatch):
    cfg=config();client,_=await provision(cfg,monkeypatch,two_clients=True)
    tickets=await asyncio.gather(*(reserve(cfg,turn(cfg,key='stable-idempotency-key')) for _ in range(30)))
    assert sum(t is not False for t in tickets)==1
    ticket=next(t for t in tickets if t is not False)
    # Same reservation cannot be admitted twice, including a lost-ack replay.
    with pytest.raises(spending.Denied,match='duplicate_reservation'):
        await ticket.store.reserve(ticket.keys,[cfg.LLM_PROTECTION_EPOCH,spending.policy(cfg),ticket.owner,
            ticket.quote.amount,10**9,10**7,1000,10000,1,86400])


async def test_daily_rollover_reconciles_into_original_admission_day(monkeypatch):
    cfg=config(LLM_PROTECTION_DAILY_USD='.0003');client,_=await provision(cfg,monkeypatch)
    with patch('time.time',return_value=2_000_000_000):
        first=await reserve(cfg,turn(cfg));first_day=await client.hget(first.keys[2],'day')
        assert await reserve(cfg,turn(cfg,subject='second')) is False
    with patch('time.time',return_value=2_000_086_410):
        second=await reserve(cfg,turn(cfg,subject='second'));second_day=await client.hget(second.keys[2],'day')
        assert second_day!=first_day
        assert await spending.settle(first,Usage(10,4))
        assert (await wallet(client,cfg,first_day))['spent']==3000
        assert (await wallet(client,cfg,second_day))['held']==282000


@pytest.mark.parametrize('user', [None,'verified-user'])
async def test_principal_rate_limit_across_sessions_and_guest_rotation_cap(monkeypatch,user):
    cfg=config(LLM_PROTECTION_USER_RPM=1,LLM_PROTECTION_GUEST_RPM=1,LLM_PROTECTION_ALL_GUESTS_RPM=1)
    client,_=await provision(cfg,monkeypatch)
    assert await reserve(cfg,turn(cfg,user=user)) is not False
    assert await reserve(cfg,turn(cfg,user=user)) is False
    if user:
        assert await reserve(cfg,turn(cfg,subject='different-session',user=user)) is False
    else:
        assert await reserve(cfg,turn(cfg,subject='rotated-session')) is False
    # Rate window is Redis time; a fresh minute allows a new user turn.
    with patch('time.time',return_value=2_500_000_000):
        assert await reserve(cfg,turn(cfg,user=user)) is not False


async def test_missing_or_changed_policy_and_lost_wallet_fail_closed(monkeypatch):
    cfg=config();client,_=await provision(cfg,monkeypatch)
    await client.delete(cfg.LLM_PROTECTION_NAMESPACE+':wallet')
    assert await reserve(cfg,turn(cfg)) is False
    # No automatic initialization after loss of accounting data.
    assert not await client.exists(cfg.LLM_PROTECTION_NAMESPACE+':wallet')
    await client.hset(cfg.LLM_PROTECTION_NAMESPACE+':wallet',mapping={'epoch':cfg.LLM_PROTECTION_EPOCH})
    changed=cfg.model_copy(update={'LLM_PROTECTION_DAILY_USD':Decimal('2')})
    assert await reserve(changed,turn(changed)) is False


async def test_timeout_and_unknown_provider_usage_hold_reservations(monkeypatch):
    cfg=config(LLM_ATTEMPT_TIMEOUT_SECONDS=.01);client,_=await provision(cfg,monkeypatch)
    class Slow:
        async def complete(self,*args,**kwargs):await asyncio.sleep(1)
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Slow())
    with request_budget(cfg,session_id='synthetic-guest'):
        assert await fallback_router.complete(cfg,MESSAGES) is None
    keys=[key async for key in client.scan_iter(cfg.LLM_PROTECTION_NAMESPACE+':reservation:*')]
    assert len(keys)==1 and await client.hget(keys[0],'state')=='unknown'
    assert await client.ttl(keys[0])==-1


async def test_failed_attempt_with_reported_final_usage_charged(monkeypatch):
    cfg=config();client,_=await provision(cfg,monkeypatch)
    class Truncated:
        async def complete(self,*args,**kwargs):raise ProviderError('token_budget_exhausted',usage=Usage(100,64))
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Truncated())
    with request_budget(cfg,session_id='synthetic-guest'):
        assert await fallback_router.complete(cfg,MESSAGES) is None
    key=await anext(client.scan_iter(cfg.LLM_PROTECTION_NAMESPACE+':reservation:*'))
    day=await client.hget(key,'day');assert (await wallet(client,cfg,day))['spent']==42000


async def test_storage_failure_never_constructs_provider_and_never_logs_secret(monkeypatch,caplog):
    cfg=config();_,store=await provision(cfg,monkeypatch)
    async def broken(*args):raise RuntimeError('redis://private-secret-and-host')
    monkeypatch.setattr(store,'reserve',broken)
    provider=AsyncMock(side_effect=AssertionError('must not dispatch'))
    monkeypatch.setattr(fallback_router,'build_provider',provider)
    with caplog.at_level('INFO',logger='chatbot.llm'),request_budget(cfg,session_id='private-customer-session'):
        assert await fallback_router.complete(cfg,MESSAGES) is None
    provider.assert_not_called()
    assert 'private-secret' not in caplog.text and 'private-customer-session' not in caplog.text


async def test_stream_partial_usage_not_refunded_and_no_text_exposed(monkeypatch):
    cfg=config();client,_=await provision(cfg,monkeypatch)
    class Broken:
        async def stream(self,*args,**kwargs):
            yield StreamChunk(text='unsafe partial',usage=Usage(10,1))
            raise ProviderError('incomplete_stream',True)
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Broken())
    seen=[]
    with request_budget(cfg,session_id='guest'):
        with pytest.raises(PartialStreamError):
            async for text in fallback_router.stream(cfg,MESSAGES):seen.append(text)
    assert not seen
    key=await anext(client.scan_iter(cfg.LLM_PROTECTION_NAMESPACE+':reservation:*'))
    assert await client.hget(key,'state')=='unknown'
    assert (await wallet(client,cfg,await client.hget(key,'day')))['held']==282000


async def test_stream_success_settles_before_exposure(monkeypatch):
    cfg=config();client,_=await provision(cfg,monkeypatch)
    class Good:
        async def stream(self,*args,**kwargs):
            yield StreamChunk(text='validated later')
            yield StreamChunk(usage=Usage(10,4),finished=True)
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Good())
    with request_budget(cfg,session_id='guest'):
        iterator=fallback_router.stream(cfg,MESSAGES)
        assert await anext(iterator)=='validated later'
        keys=[key async for key in client.scan_iter(cfg.LLM_PROTECTION_NAMESPACE+':reservation:*')]
        assert await client.hget(keys[0],'state')=='settled'
        await iterator.aclose()


async def test_usage_overrun_halts_future_admission(monkeypatch):
    cfg=config();client,_=await provision(cfg,monkeypatch)
    ticket=await reserve(cfg,turn(cfg))
    assert not await spending.settle(ticket,Usage(3000,100))
    assert await client.hget(cfg.LLM_PROTECTION_NAMESPACE+':wallet','halted')=='1'
    assert await reserve(cfg,turn(cfg,subject='new')) is False


async def test_request_identity_is_namespaced_hmac_and_not_client_user_hint():
    cfg=config();a=turn(cfg,subject='guest:a',key='repeated-idempotency-key')
    b=turn(cfg,subject='guest:a',key='repeated-idempotency-key')
    c=turn(cfg,subject='guest:b',key='repeated-idempotency-key')
    assert a.request_id==b.request_id and a.owner!=b.owner and a.request_id!=c.request_id
    assert 'guest:a' not in a.principal and len(a.principal)==64
    assert turn(cfg,subject='session-one',user='verified').principal==turn(cfg,subject='session-two',user='verified').principal


async def test_production_cannot_bypass_protection_by_disabling_flag(monkeypatch):
    cfg=config(CHATBOT_ENV='production',LLM_PROTECTION_ENABLED=False)
    provider=AsyncMock(side_effect=AssertionError('No unprotected production dispatch'))
    monkeypatch.setattr(fallback_router,'build_provider',provider)
    with request_budget(cfg,session_id='guest'):
        assert await fallback_router.complete(cfg,MESSAGES) is None
    provider.assert_not_called()


async def test_unknown_pricing_large_input_and_unsupported_provider_denied(monkeypatch):
    cfg=config();await provision(cfg,monkeypatch)
    bad=cfg.model_copy(update={'LLM_PRICING':{}})
    assert await reserve(bad,turn(bad)) is False
    with pytest.raises(spending.Denied,match='input_budget_exceeded'):
        spending.quote(cfg,TARGET,[{'role':'user','content':'x'*5000}],64,None)
    with pytest.raises(spending.Denied,match='unsupported_cost_contract'):
        spending.quote(cfg,ModelTarget('anthropic','unchanged-adapter'),MESSAGES,64,None)


async def test_provider_cancellation_and_lost_reservation_ack_retain_upper_bound(monkeypatch):
    cfg=config();client,store=await provision(cfg,monkeypatch)
    original=store.reserve
    async def lose_ack(*args):
        await original(*args)
        raise ConnectionError('private connection detail')
    monkeypatch.setattr(store,'reserve',lose_ack)
    assert await reserve(cfg,turn(cfg)) is False
    keys=[k async for k in client.scan_iter(cfg.LLM_PROTECTION_NAMESPACE+':reservation:*')]
    assert len(keys)==1 and await client.ttl(keys[0])==-1
    monkeypatch.setattr(store,'reserve',original)
    started=asyncio.Event()
    class Slow:
        async def complete(self,*args,**kwargs):started.set();await asyncio.sleep(60)
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Slow())
    with request_budget(cfg,session_id='other-guest'):
        task=asyncio.create_task(fallback_router.complete(cfg,MESSAGES))
        await started.wait();task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
        await asyncio.sleep(.01)
    keys=[k async for k in client.scan_iter(cfg.LLM_PROTECTION_NAMESPACE+':reservation:*')]
    assert len(keys)==2
    assert 'unknown' in [await client.hget(key,'state') for key in keys]


async def test_redis_script_failure_leaves_wallet_halted(monkeypatch):
    cfg=config();client,_=await provision(cfg,monkeypatch)
    # Simulate corrupt operator state at a write after reservation freeze.
    import time
    day=int(time.time())//86400
    await client.hset(cfg.LLM_PROTECTION_NAMESPACE+':wallet',f'd:{day}:pending','invalid')
    assert await reserve(cfg,turn(cfg)) is False
    assert await client.hget(cfg.LLM_PROTECTION_NAMESPACE+':wallet','halted')=='1'
    assert await reserve(cfg,turn(cfg,subject='another')) is False


async def test_settlement_outage_returns_fallback_without_refunding(monkeypatch):
    cfg=config();client,store=await provision(cfg,monkeypatch)
    async def fail(*args):raise ConnectionError('private backend detail')
    monkeypatch.setattr(store,'settle',fail)
    class Good:
        async def complete(self,*args,**kwargs):return Completion('model text',usage=Usage(10,4))
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Good())
    with request_budget(cfg,session_id='guest'):
        assert await fallback_router.complete(cfg,MESSAGES) is None
    key=await anext(client.scan_iter(cfg.LLM_PROTECTION_NAMESPACE+':reservation:*'))
    assert await client.hget(key,'state')=='held'


async def test_legacy_embedding_cannot_bypass_shared_protection(monkeypatch):
    from app.services import embedder
    monkeypatch.setattr(settings,'LLM_PROTECTION_ENABLED',True)
    factory=AsyncMock(side_effect=AssertionError('No unbudgeted SDK request'))
    monkeypatch.setattr(embedder,'_get_openai_client',factory)
    assert await embedder.embed('synthetic') is None
    assert await embedder.embed_batch(['synthetic']) is None
    factory.assert_not_called()


async def test_actual_graph_sse_duplicate_and_rate_fallback_preserve_cards(http_client,monkeypatch):
    from app.tools.registry import registry
    from app.graph.nodes import save_result
    from app.services.shopping_understanding import Changes
    cfg=config(LLM_PROTECTION_MAX_INPUT_TOKENS=32768,LLM_PROTECTION_GUEST_RPM=1,LLM_MAX_OUTPUT_TOKENS=384)
    for key,value in cfg.model_dump().items():
        if key.startswith(('LLM_','MODEL_','OPENAI_')):monkeypatch.setattr(settings,key,value)
    monkeypatch.setattr(settings,'RETRIEVAL_INTELLIGENCE_ENABLED',True)
    monkeypatch.setattr(settings,'LLM_SHOPPING_SYNTHESIS_ENABLED',True)
    await provision(cfg,monkeypatch)
    item=dict(productId='synthetic-item',slug='synthetic-item',name='Áo Echo',priceMin=400000,priceMax=400000,
        totalAvailable=1,verifiedFeatures=['breathable'],description='Thoáng khí.',
        matchingVariants=[dict(size='M',color='Đen',price=400000,available=1)])
    for name in ('search_products', 'recommend_products'):
        definition,_=registry.get(name)
        monkeypatch.setitem(registry._tools,name,(definition,AsyncMock(return_value={'items':[item]})))
    monkeypatch.setattr(save_result,'_db_save',AsyncMock())
    calls=[]
    answer=json.dumps({'products':[dict(name='Áo Echo',size='M',color='Đen',price=400000,available=True,features=['breathable'])]},ensure_ascii=False)
    class Good:
        async def complete(self,*args,**kwargs):
            calls.append('understand')
            return Completion(json.dumps({'intent':'PRODUCT_SEARCH','confidence':.95,'scope':'new',
                'keyword':None,'product_index':None,'changes':dict.fromkeys(Changes.model_fields),
                'clear_fields':[],'preferences':[],'product_references':None,'goal':None}),usage=Usage(180,100))

        async def stream(self,*args,**kwargs):
            calls.append('synthesize')
            yield StreamChunk(text=answer)
            yield StreamChunk(usage=Usage(100,30),finished=True)
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Good())
    initial_cap=settings.LLM_PROTECTION_DAILY_USD
    for key in ('repeat-key-00000001','repeat-key-00000001','new-request-0000002'):
        response=await http_client.post('/chat/stream',headers={'Idempotency-Key':key},json={
            'sessionId':'synthetic-shared-guest','message':'Gợi ý áo thoáng khí','isNewSession':True,
            'userId':'fake-admin','userRole':'admin','LLM_PROTECTION_DAILY_USD':1000})
        events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        done=next(event for event in events if event.get('done'))
        assert '400,000đ' in done['reply'] and done['products'][0]['slug']=='synthetic-item'
        assert all('{"products"' not in event.get('delta','') for event in events)
    await save_result.drain_pending_saves()
    assert calls==['understand','synthesize'] and settings.LLM_PROTECTION_DAILY_USD==initial_cap


async def test_parallel_local_attempt_slots_do_not_exceed_request_attempt_cap(monkeypatch):
    cfg=config(LLM_MAX_ATTEMPTS=1);client,store=await provision(cfg,monkeypatch)
    original=store.reserve
    async def slow(*args):await asyncio.sleep(.01);return await original(*args)
    monkeypatch.setattr(store,'reserve',slow)
    class Good:
        async def complete(self,*args,**kwargs):return Completion('ok',usage=Usage(10,4))
    monkeypatch.setattr(fallback_router,'build_provider',lambda *_:Good())
    with request_budget(cfg,session_id='guest') as budget:
        results=await asyncio.gather(*(fallback_router.complete(cfg,MESSAGES) for _ in range(10)))
        assert sum(r is not None for r in results)==1
        assert budget.attempts==1 and budget.pending_attempts==0


async def test_lazy_redis_factory_uses_async_zero_retry_and_no_implicit_connection(monkeypatch):
    from redis.asyncio.retry import Retry
    monkeypatch.setattr(spending,'_stores',{})
    cfg=config(LLM_PROTECTION_REDIS_URL='redis://never-contact.invalid:6379/0')
    store=spending.store_for(cfg)
    assert isinstance(store.client.connection_pool.connection_kwargs['retry'],Retry)
    assert store.client.connection_pool.connection_kwargs['retry'].get_retries()==0
    assert spending.store_for(cfg) is store
    await spending.close_clients()
