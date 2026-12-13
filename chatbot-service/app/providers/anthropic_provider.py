from __future__ import annotations

import httpx
from app.providers.base_provider import LLMProvider, Completion, Usage, StreamChunk, ProviderError
from app.providers.http_provider import check_status, sse_json


class AnthropicProvider(LLMProvider):
    def __init__(self, config, transport=None):
        self.config, self.transport = config, transport

    def _client(self):
        return httpx.AsyncClient(base_url=self.config.ANTHROPIC_API_BASE_URL.rstrip('/')+'/',
            headers={"x-api-key": self.config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01"},
            timeout=self.config.LLM_ATTEMPT_TIMEOUT_SECONDS, transport=self.transport)

    def _body(self, target, messages, temperature, max_tokens):
        return dict(model=target.model, system='\n\n'.join(m['content'] for m in messages if m['role']=='system'),
            messages=[m for m in messages if m['role'] in ('user','assistant')],
            temperature=temperature, max_tokens=max_tokens)

    async def complete(self, target, messages, *, temperature, max_tokens, tools=None):
        body = self._body(target, messages, temperature, max_tokens)
        if tools:
            body.update(tools=[dict(name=t['function']['name'],description=t['function']['description'],input_schema=t['function']['parameters']) for t in tools],tool_choice={"type":"auto"})
        async with self._client() as client:
            response = await client.post('messages', json=body)
            check_status(response)
            result = response.json()
        blocks = result.get('content') or []
        selected = next(((b['name'], b['input']) for b in blocks if b['type']=='tool_use'), None)
        if selected and not isinstance(selected[1],dict):
            raise ProviderError('invalid_tool_arguments')
        usage = result.get('usage') or {}
        return Completion('\n'.join(b['text'] for b in blocks if b['type']=='text'),selected,
                          Usage(usage.get('input_tokens'),usage.get('output_tokens')))

    async def stream(self, target, messages, *, temperature, max_tokens):
        body = self._body(target, messages, temperature, max_tokens)
        body['stream'] = True
        usage, finished = Usage(), False
        async with self._client() as client:
            async with client.stream('POST','messages',json=body) as response:
                check_status(response)
                async for event in sse_json(response):
                    kind = event.get('type')
                    if kind == 'error':
                        raise ProviderError('stream_error', True)
                    if kind == 'message_start':
                        value = (event.get('message') or {}).get('usage') or {}
                        usage = Usage(value.get('input_tokens'),value.get('output_tokens'))
                    elif kind == 'content_block_delta':
                        delta = event.get('delta') or {}
                        if delta.get('type') == 'text_delta' and delta.get('text'):
                            yield StreamChunk(text=delta['text'])
                    elif kind == 'message_delta':
                        value = event.get('usage') or {}
                        # Provider counts are cumulative, not per-chunk increments.
                        if value.get('input_tokens') is not None: usage.input_tokens=value['input_tokens']
                        if value.get('output_tokens') is not None: usage.output_tokens=value['output_tokens']
                    elif kind == 'message_stop':
                        finished = True
                        yield StreamChunk(usage=usage,finished=True)
                        break
        if not finished:
            raise ProviderError('incomplete_stream', True)
