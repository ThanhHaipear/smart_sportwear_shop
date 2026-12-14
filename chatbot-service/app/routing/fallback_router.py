from __future__ import annotations

import asyncio
import time
import httpx
from app.providers.base_provider import ProviderError, PartialStreamError
from app.providers.openai_provider import OpenAIProvider
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.gemini_provider import GeminiProvider
from app.routing.model_router import targets, configured_target, provider_allowed
from app.routing.request_budget import request_budget
from app.policy.llm_privacy import prepare_messages
from app.observability import llm_metrics
from app.routing import spending


def build_provider(config,target):
    if not provider_allowed(config,target.provider):
        raise ProviderError('provider_not_allowed')
    return {'openai':OpenAIProvider,'anthropic':AnthropicProvider,'gemini':GeminiProvider}[target.provider](config)


def classify(error):
    if isinstance(error, ProviderError): return error
    if isinstance(error,(asyncio.TimeoutError,httpx.TimeoutException)): return ProviderError('timeout',True)
    if isinstance(error,httpx.NetworkError): return ProviderError('connection',True)
    return ProviderError('invalid_response')


async def admit_attempt(config,target,messages,max_tokens,tools,budget):
    if not budget.remaining() or budget.attempts+budget.pending_attempts>=config.LLM_MAX_ATTEMPTS:
        return False
    budget.pending_attempts+=1
    try:
        reservation=await spending.admit(config,target,messages,max_tokens,tools,budget)
    finally:budget.pending_attempts-=1
    if reservation is not False:budget.attempts+=1
    return reservation


async def complete(config,messages,*,tier='fast',operation='generation',temperature=.4,max_tokens=600,tools=None):
    clean=prepare_messages(messages,config.LLM_SENSITIVE_DATA_POLICY)
    if clean is None:
        llm_metrics.record(config,None,operation,'privacy_blocked',0)
        return None
    with request_budget(config) as budget:
        for index,target in enumerate(targets(config,tier)):
            for retry in range(config.LLM_RETRIES_PER_MODEL+1):
                if not budget.remaining() or budget.attempts>=config.LLM_MAX_ATTEMPTS:
                    llm_metrics.record(config,None,operation,'budget_exhausted',0)
                    return None
                reservation=await admit_attempt(config,target,clean,min(max_tokens,config.LLM_MAX_OUTPUT_TOKENS),tools,budget)
                if reservation is False:return None
                start=time.perf_counter()
                finalized=False
                with llm_metrics.span('llm.'+operation,{'gen_ai.provider.name':target.provider,'gen_ai.request.model':target.model,'llm.fallback':target != configured_target(config,tier)}):
                    try:
                        result=await asyncio.wait_for(build_provider(config,target).complete(target,clean,temperature=temperature,
                            max_tokens=min(max_tokens,config.LLM_MAX_OUTPUT_TOKENS),tools=tools),
                            timeout=min(config.LLM_ATTEMPT_TIMEOUT_SECONDS,budget.remaining()))
                        finalized=True
                        if not await spending.settle(reservation,result.usage):
                            llm_metrics.record(config,target,operation,'financial_fallback',time.perf_counter()-start,usage=result.usage)
                            return None
                        llm_metrics.record(config,target,operation,'success',time.perf_counter()-start,usage=result.usage,fallback=target != configured_target(config,tier))
                        return result
                    except Exception as exc:
                        error=classify(exc)
                        finalized=True
                        await spending.settle(reservation,error.usage)
                        llm_metrics.record(config,target,operation,error.category,time.perf_counter()-start,usage=error.usage,fallback=target != configured_target(config,tier))
                    finally:
                        if not finalized:
                            await asyncio.shield(spending.settle(reservation,None))
                if not error.retryable:
                    # Auth/permission/invalid input are not made acceptable by another provider.
                    return None
                if error.retry_after_seconds is not None:
                    if error.retry_after_seconds >= budget.remaining(): return None
                    await asyncio.sleep(error.retry_after_seconds)
                if retry<config.LLM_RETRIES_PER_MODEL:
                    await asyncio.sleep(min(config.LLM_RETRY_BACKOFF_SECONDS*(retry+1),budget.remaining()))
    return None


async def stream(config,messages,*,tier='fast',temperature=.4,max_tokens=600):
    clean=prepare_messages(messages,config.LLM_SENSITIVE_DATA_POLICY)
    if clean is None:
        llm_metrics.record(config,None,'stream','privacy_blocked',0)
        return
    with request_budget(config) as budget:
        for index,target in enumerate(targets(config,tier)):
            for retry in range(config.LLM_RETRIES_PER_MODEL+1):
                if not budget.remaining() or budget.attempts>=config.LLM_MAX_ATTEMPTS:
                    llm_metrics.record(config,None,'stream','budget_exhausted',0)
                    return
                reservation=await admit_attempt(config,target,clean,min(max_tokens,config.LLM_MAX_OUTPUT_TOKENS),None,budget)
                if reservation is False:return
                start=time.perf_counter()
                deadline=min(start+config.LLM_ATTEMPT_TIMEOUT_SECONDS,budget.deadline)
                first_token,usage,finished=None,None,False
                iterator=None;finalized=False;buffer=[]
                with llm_metrics.span('llm.stream',{'gen_ai.provider.name':target.provider,'gen_ai.request.model':target.model,'llm.fallback':target != configured_target(config,tier)}):
                    try:
                        iterator=build_provider(config,target).stream(target,clean,temperature=temperature,max_tokens=min(max_tokens,config.LLM_MAX_OUTPUT_TOKENS))
                        while True:
                            now=time.perf_counter()
                            wait=min(deadline-now,(start+config.LLM_TTFT_TIMEOUT_SECONDS-now) if first_token is None else config.LLM_STREAM_IDLE_TIMEOUT_SECONDS)
                            if wait<=0: raise asyncio.TimeoutError()
                            try:
                                chunk=await asyncio.wait_for(iterator.__anext__(),timeout=wait)
                            except StopAsyncIteration:
                                break
                            if chunk.usage is not None: usage=chunk.usage
                            if chunk.text:
                                if first_token is None: first_token=time.perf_counter()-start
                                if reservation is None:yield chunk.text
                                else:buffer.append(chunk.text)
                            finished |= chunk.finished
                        if not finished or first_token is None:
                            raise ProviderError('incomplete_stream',True)
                        finalized=True
                        if not await spending.settle(reservation,usage):
                            llm_metrics.record(config,target,'stream','financial_fallback',time.perf_counter()-start,first_token,usage)
                            return
                        for text in buffer:yield text
                        llm_metrics.record(config,target,'stream','success',time.perf_counter()-start,first_token,usage,target != configured_target(config,tier))
                        return
                    except Exception as exc:
                        error=classify(exc)
                        if error.usage is not None:usage=error.usage
                        finalized=True
                        await spending.settle(reservation,error.usage if error.usage is not None else usage if finished else None)
                        reported=usage if reservation is None or finished or error.usage is not None else None
                        llm_metrics.record(config,target,'stream',error.category,time.perf_counter()-start,first_token,reported,target != configured_target(config,tier))
                        if first_token is not None:
                            raise PartialStreamError('partial_stream') from None
                    finally:
                        if not finalized:await asyncio.shield(spending.settle(reservation,usage if finished else None))
                        if iterator is not None:await iterator.aclose()
                if not error.retryable: return
                if error.retry_after_seconds is not None:
                    if error.retry_after_seconds >= budget.remaining(): return
                    await asyncio.sleep(error.retry_after_seconds)
                if retry<config.LLM_RETRIES_PER_MODEL:
                    await asyncio.sleep(min(config.LLM_RETRY_BACKOFF_SECONDS*(retry+1),budget.remaining()))
