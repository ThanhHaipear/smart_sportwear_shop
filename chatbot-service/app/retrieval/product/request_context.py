"""Fresh facts and derived work scoped to one graph request, never a cache TTL."""
import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass,field


@dataclass
class RequestFacts:
    documents: dict=field(default_factory=dict)
    queries: dict=field(default_factory=dict)
    lock: asyncio.Lock=field(default_factory=asyncio.Lock)
    timings: dict=field(default_factory=dict)
    counts: dict=field(default_factory=dict)


current: ContextVar[RequestFacts|None]=ContextVar('retrieval_request_facts',default=None)


@contextmanager
def request_facts(enabled=True):
    if not enabled:
        yield None;return
    existing=current.get()
    if existing is not None:
        yield existing;return
    value=RequestFacts();token=current.set(value)
    try:yield value
    finally:
        current.reset(token)
        value.documents.clear();value.queries.clear()
