from __future__ import annotations

import json
import math
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx
from app.providers.base_provider import LLMProvider, Completion, Usage, StreamChunk, ProviderError
from app.providers.http_provider import sse_json


def token_usage(value):
    value = value or {}
    return Usage(value.get('prompt_tokens'), value.get('completion_tokens'),
                 (value.get('completion_tokens_details') or {}).get('reasoning_tokens'))


async def openai_status(response):
    """Normalize without logging upstream messages, headers or credentials."""
    status = response.status_code
    if status < 400:
        return
    await response.aread()
    try:
        error = response.json().get('error') or {}
        quota = error.get('code') == 'insufficient_quota' or error.get('type') == 'insufficient_quota'
    except (ValueError, AttributeError):
        quota = False
    category = ('insufficient_quota' if quota else 'authentication' if status == 401 else
                'permission' if status == 403 else 'rate_limit' if status == 429 else
                'unavailable' if status >= 500 else 'invalid_request')
    retry_after = None
    raw = response.headers.get('retry-after')
    if raw:
        try:
            retry_after = float(raw)
        except ValueError:
            try:
                retry_after = (parsedate_to_datetime(raw) - datetime.now(timezone.utc)).total_seconds()
            except (ValueError, TypeError, OverflowError):
                pass
        if retry_after is not None and (not math.isfinite(retry_after) or retry_after < 0):
            retry_after = None
    raise ProviderError(category, not quota and status in (408, 429, 500, 502, 503, 504),
                        retry_after_seconds=retry_after)


def finish_check(choice, usage=None):
    reason = choice.get('finish_reason')
    if reason in ('length', 'content_filter'):
        raise ProviderError('token_budget_exhausted' if reason == 'length' else 'refusal', usage=usage)
    if (choice.get('message') or choice.get('delta') or {}).get('refusal'):
        raise ProviderError('refusal', usage=usage)
    if reason not in (None, 'stop', 'tool_calls'):
        raise ProviderError('incomplete_output', usage=usage)


class OpenAIProvider(LLMProvider):
    def __init__(self, config, transport=None, *, client=None):
        self.config, self.transport, self.client = config, transport, client

    @asynccontextmanager
    async def _client(self):
        if self.config.OPENAI_API_BASE_URL.rstrip('/') != 'https://api.openai.com/v1':
            raise ProviderError('unapproved_endpoint')
        if self.client is not None:
            # Borrow an evaluation-scoped connection pool; owner closes it.
            yield self.client
            return
        async with httpx.AsyncClient(base_url='https://api.openai.com/v1/',
            headers={'Authorization': 'Bearer ' + self.config.OPENAI_API_KEY},
            timeout=self.config.LLM_ATTEMPT_TIMEOUT_SECONDS, transport=self.transport,
            trust_env=False, follow_redirects=False) as client:
            yield client

    def _body(self, target, messages, temperature, max_tokens):
        body = dict(model=target.model, messages=messages, max_completion_tokens=max_tokens,
                    store=False, service_tier='default')
        effort = getattr(self.config, 'OPENAI_REASONING_EFFORT', '')
        if effort:
            body['reasoning_effort'] = effort
        # Avoid unsupported sampling settings on reasoning models; preserve older model behavior.
        if not target.model.startswith('gpt-6'):
            body['temperature'] = temperature
        else:
            # No breakpoints: avoid implicit billable cache writes in the bounded experiment.
            body['prompt_cache_options'] = {'mode': 'explicit'}
        schema = getattr(self.config, 'OPENAI_RESPONSE_SCHEMA', {})
        if schema:
            body['response_format'] = {'type': 'json_schema', 'json_schema': {
                'name': 'shopping_answer', 'strict': True, 'schema': schema}}
        return body

    async def complete(self, target, messages, *, temperature, max_tokens, tools=None):
        body = self._body(target, messages, temperature, max_tokens)
        if tools:
            if target.model.startswith('gpt-6') and not (target.model == 'gpt-6-luna' and body.get('reasoning_effort') == 'none'):
                raise ProviderError('unsupported_tool_configuration')
            body.update(tools=tools, tool_choice='auto')
        async with self._client() as client:
            response = await client.post('https://api.openai.com/v1/chat/completions', json=body)
            await openai_status(response)
            try:
                result = response.json()
                usage = token_usage(result.get('usage'))
                choice = result['choices'][0]
                finish_check(choice, usage)
                if target.model.startswith('gpt-6') and choice.get('finish_reason') not in ('stop', 'tool_calls'):
                    raise ProviderError('incomplete_output', usage=usage)
                message = choice['message']
                calls = message.get('tool_calls') or []
                selected = None
                if calls:
                    fn = calls[0]['function']
                    arguments = json.loads(fn.get('arguments') or '{}')
                    if not isinstance(arguments, dict):
                        raise ProviderError('invalid_tool_arguments', usage=usage)
                    selected = fn['name'], arguments
                text = message.get('content') or ''
                if not isinstance(text, str):
                    raise ProviderError('invalid_response', usage=usage)
                return Completion(text, selected, usage)
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                raise ProviderError('invalid_response') from None

    async def stream(self, target, messages, *, temperature, max_tokens):
        body = self._body(target, messages, temperature, max_tokens)
        body.update(stream=True, stream_options={'include_usage': True})
        finished, stop_seen = False, False
        async with self._client() as client:
            async with client.stream('POST', 'https://api.openai.com/v1/chat/completions', json=body) as response:
                await openai_status(response)
                try:
                    async for chunk in sse_json(response):
                        if chunk.get('_done'):
                            if target.model.startswith('gpt-6') and not stop_seen:
                                raise ProviderError('incomplete_stream', True)
                            finished = True
                            yield StreamChunk(finished=True)
                            break
                        if chunk.get('error'):
                            raise ProviderError('stream_error', True)
                        usage = chunk.get('usage')
                        if usage:
                            yield StreamChunk(usage=token_usage(usage))
                        for choice in chunk.get('choices') or []:
                            finish_check(choice, token_usage(usage) if usage else None)
                            stop_seen |= choice.get('finish_reason') == 'stop'
                            text = (choice.get('delta') or {}).get('content')
                            if text:
                                yield StreamChunk(text=text)
                except (ValueError, TypeError, AttributeError, KeyError):
                    raise ProviderError('invalid_response') from None
        if not finished:
            raise ProviderError('incomplete_stream', True)
