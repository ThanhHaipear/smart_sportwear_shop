"""Evaluation token counting must not consume the provider's TTFT window."""


async def precounted_stream(stream, preflight, config, messages, **kwargs):
    # Run outside stream's provider timers; the caller's overall deadline stays
    # effective during preflight. Fail closed before creating a provider stream.
    await preflight(messages)
    async for text in stream(config, messages, **kwargs):
        yield text
