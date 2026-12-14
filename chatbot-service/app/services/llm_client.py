"""Compatibility facade for model routing, bounded execution and provider adapters."""
from app.config.settings import settings
from app.routing.model_router import configured_target, targets
from app.routing import fallback_router


def provider_name() -> str:
    return configured_target(settings).provider


def is_available() -> bool:
    return bool(targets(settings))


async def chat_complete(messages, *, temperature=.4, max_tokens=600, tier='fast', operation='generation'):
    result=await fallback_router.complete(settings,messages,tier=tier,operation=operation,
        temperature=temperature,max_tokens=max_tokens)
    return (result.text.strip() or None) if result else None


async def stream_once(messages, *, temperature=.4, max_tokens=600, tier='fast'):
    async for text in fallback_router.stream(settings,messages,tier=tier,temperature=temperature,max_tokens=max_tokens):
        yield text


async def select_tool(system_prompt,message,tools):
    result=await fallback_router.complete(settings,[{'role':'system','content':system_prompt},{'role':'user','content':message}],
        operation='tool_selection',temperature=0,max_tokens=150,tools=tools)
    selected=result.tool_call if result else None
    approved={tool['function']['name'] for tool in tools}
    return selected if selected and selected[0] in approved else None
