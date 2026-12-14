from __future__ import annotations

import json
import httpx
from app.providers.base_provider import ProviderError


def check_status(response: httpx.Response) -> None:
    status = response.status_code
    if status < 400:
        return
    category = "authentication" if status in (401, 403) else "rate_limit" if status == 429 else "unavailable" if status >= 500 else "invalid_request"
    raise ProviderError(category, status in (408, 429, 500, 502, 503, 504))


async def sse_json(response: httpx.Response):
    data = []
    async for line in response.aiter_lines():
        if not line:
            if data:
                raw = "\n".join(data)
                data = []
                if raw == "[DONE]":
                    yield {"_done": True}
                    return
                yield json.loads(raw)
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        raw = "\n".join(data)
        yield {"_done": True} if raw == "[DONE]" else json.loads(raw)
