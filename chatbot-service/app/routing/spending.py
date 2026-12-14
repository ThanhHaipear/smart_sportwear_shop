"""Shared production inference admission. No network/storage work at import.

Redis is mandatory when enabled; session-store memory fallback is not reused.
Production wallets must be provisioned by an operator, never auto-reinitialized.
Money is integer nano-USD. Evaluation JSON ledgers are never opened here.
"""
import asyncio
from dataclasses import dataclass
from decimal import Decimal,ROUND_CEILING
import hashlib
import json
from pathlib import Path
import re
import uuid

from app.observability import llm_metrics

NANO=1_000_000_000
RESERVE=(Path(__file__).with_name('spending_reserve.lua')).read_text(encoding='utf-8')
SETTLE=(Path(__file__).with_name('spending_settle.lua')).read_text(encoding='utf-8')


class Denied(Exception):
    """Only safe bounded reason codes; never include Redis URLs or provider data."""


def required(config):
    return getattr(config,'LLM_PROTECTION_ENABLED',False) or getattr(config,'CHATBOT_ENV','development').lower()=='production'


def nanos(value):
    value=Decimal(str(value))
    if not value.is_finite() or value<0:raise Denied('invalid_pricing')
    return int((value*NANO).to_integral_value(rounding=ROUND_CEILING))


def policy(config):
    if not config.LLM_PROTECTION_ENABLED:raise Denied('protection_not_enabled')
    if len(config.LLM_PROTECTION_IDENTITY_SECRET)<32:raise Denied('identity_configuration_missing')
    if not re.fullmatch(r'[A-Za-z0-9:_-]+\{[A-Za-z0-9_-]+\}[A-Za-z0-9:_-]*',config.LLM_PROTECTION_NAMESPACE):
        raise Denied('invalid_namespace')
    if not re.fullmatch('[A-Za-z0-9_-]{1,64}',config.LLM_PROTECTION_EPOCH):raise Denied('invalid_epoch')
    data={name:str(getattr(config,name)) for name in (
        'LLM_PROTECTION_DAILY_USD','LLM_PROTECTION_REQUEST_USD','LLM_PROTECTION_MAX_INPUT_TOKENS',
        'LLM_PROTECTION_USER_RPM','LLM_PROTECTION_GUEST_RPM','LLM_PROTECTION_ALL_GUESTS_RPM',
        'LLM_PROTECTION_IDEMPOTENCY_SECONDS','LLM_PROTECTION_EPOCH','LLM_MAX_OUTPUT_TOKENS','LLM_ALLOWED_PROVIDERS')}
    data['pricing']=config.LLM_PRICING
    data['identity_version']=hashlib.sha256(config.LLM_PROTECTION_IDENTITY_SECRET.encode()).hexdigest()
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Quote:
    amount: int
    input_rate: int
    output_rate: int
    max_input: int
    max_output: int


def quote(config,target,messages,max_output,tools):
    # Only this native API's output and cache/tier controls are audited here.
    # Other adapters remain available but require a separate cost-contract audit.
    if target.provider!='openai' or target.model!='gpt-6-luna':raise Denied('unsupported_cost_contract')
    pricing=config.LLM_PRICING.get(target.provider+':'+target.model,{})
    if not all(key in pricing for key in ('input_per_million','output_per_million')):raise Denied('pricing_unknown')
    incoming=nanos(pricing['input_per_million']);outgoing=nanos(pricing['output_per_million'])
    if incoming<=0 or outgoing<=0:raise Denied('pricing_unknown')
    if any(set(message)-{'role','content'} or message.get('role') not in {'system','user','assistant','developer'}
           or not isinstance(message.get('content'),str) for message in messages):raise Denied('unsupported_input_shape')
    if tools and any(tool.get('type')!='function' for tool in tools):raise Denied('unsupported_paid_tool')
    payload={'messages':messages,'tools':tools or [],'schema':config.OPENAI_RESPONSE_SCHEMA}
    # Conservative byte-based text bound with framing headroom. Never fetch a
    # tokenizer/model or call a provider to count tokens in this implementation.
    # Real model/framing compatibility must pass the integration gate before rollout.
    bound=len(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode())+256
    if bound>config.LLM_PROTECTION_MAX_INPUT_TOKENS:raise Denied('input_budget_exceeded')
    maximum=config.LLM_PROTECTION_MAX_INPUT_TOKENS
    amount=(maximum*incoming+max_output*outgoing+999999)//1000000
    if amount<=0 or amount>=2**53:raise Denied('invalid_pricing')
    return Quote(amount,incoming,outgoing,maximum,max_output)


@dataclass
class Reservation:
    store: object
    config: object
    keys: list[str]
    owner: str
    quote: Quote


class RedisSpendingStore:
    def __init__(self,client):self.client=client

    async def reserve(self,keys,args):
        result=await self.client.eval(RESERVE,len(keys),*keys,*args)
        if int(result[0])!=1:raise Denied(str(result[1]))
        return result

    async def settle(self,keys,args):
        result=await self.client.eval(SETTLE,len(keys),*keys,*args)
        if int(result[0])!=1:raise Denied('settlement_unavailable')
        return str(result[1])


_stores={}


def store_for(config):
    url=config.LLM_PROTECTION_REDIS_URL or config.REDIS_URL
    if not url:raise Denied('storage_unavailable')
    key=(asyncio.get_running_loop(),url)
    if key not in _stores:
        from redis.asyncio import Redis
        from redis.asyncio.retry import Retry
        from redis.backoff import NoBackoff
        client=Redis.from_url(url,decode_responses=True,socket_connect_timeout=.5,socket_timeout=.5,
            retry=Retry(NoBackoff(),0),max_connections=20)
        _stores[key]=RedisSpendingStore(client)
    return _stores[key]


async def close_clients():
    for key in list(_stores):
        if key[0] is asyncio.get_running_loop():await _stores.pop(key).client.aclose()


async def admit(config,target,messages,max_output,tools,budget):
    if not required(config):return None
    try:
        fingerprint=policy(config)
        if not budget.principal:raise Denied('trusted_identity_missing')
        priced=quote(config,target,messages,max_output,tools)
        prefix=config.LLM_PROTECTION_NAMESPACE
        keys=[prefix+':control',prefix+':wallet',prefix+':reservation:'+uuid.uuid4().hex,
              prefix+':request:'+budget.request_id,prefix+':principal:'+budget.principal,prefix+':guests']
        store=store_for(config)
        args=[config.LLM_PROTECTION_EPOCH,fingerprint,budget.owner,priced.amount,
            nanos(config.LLM_PROTECTION_DAILY_USD),nanos(config.LLM_PROTECTION_REQUEST_USD),
            config.LLM_PROTECTION_GUEST_RPM if budget.guest else config.LLM_PROTECTION_USER_RPM,
            config.LLM_PROTECTION_ALL_GUESTS_RPM,int(budget.guest),config.LLM_PROTECTION_IDEMPOTENCY_SECONDS,
            priced.input_rate,priced.output_rate,priced.max_input,priced.max_output,target.provider+':'+target.model]
        result=await asyncio.wait_for(store.reserve(keys,args),timeout=min(.75,budget.remaining()))
        ratio=int(result[3])/max(1,nanos(config.LLM_PROTECTION_DAILY_USD))
        llm_metrics.record_protection('admitted',priced.amount,ratio,config.LLM_PROTECTION_ALERT_FRACTION)
        return Reservation(store,config,keys,budget.owner,priced)
    except Denied as error:
        llm_metrics.record_protection(str(error));return False
    except asyncio.CancelledError:raise
    except Exception:
        # A lost Redis acknowledgement may already hold a reservation. Never
        # retry it or dispatch inference; never log the exception or Redis URL.
        llm_metrics.record_protection('storage_unavailable');return False


async def settle(reservation,usage):
    if reservation is None:return True
    q=reservation.quote;cost=-1;halt=0
    if usage is not None:
        values=(usage.input_tokens,usage.output_tokens)
        if all(type(v) is int and 0<=v<=2**31 for v in values):
            cost=(values[0]*q.input_rate+values[1]*q.output_rate+999999)//1000000
            halt=int(values[0]>q.max_input or values[1]>q.max_output)
        else:halt=1
    try:
        result=await asyncio.wait_for(reservation.store.settle(
            [reservation.keys[1],reservation.keys[2],reservation.keys[3]],
            [reservation.config.LLM_PROTECTION_EPOCH,reservation.owner,cost,halt]),timeout=.75)
        llm_metrics.record_protection(result,cost if cost>=0 else None)
        return cost>=0 and not halt and result!='usage_overrun_halted'
    except asyncio.CancelledError:raise
    except Exception:
        llm_metrics.record_protection('settlement_unavailable');return False
