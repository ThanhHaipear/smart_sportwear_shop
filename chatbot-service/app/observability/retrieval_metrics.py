"""Bounded metadata-only retrieval metrics: no text, IDs, secrets or customer labels."""
from collections import Counter
from contextlib import contextmanager
import time

counts=Counter();seconds=Counter()
_STAGES={'parsing','candidate_search','hydration','validation','context','hydration_wait'}
_EVENTS={'catalog_reuse','recovery','empty','validation_reject','candidates','truncated','comparison_complete',
         'comparison_partial','comparison_clarify','recommendation_success','recommendation_empty'}


def event(name,amount=1):
    if name not in _EVENTS:raise ValueError('Unknown retrieval event')
    counts['event',name]+=amount
    from app.retrieval.product.request_context import current
    ctx=current.get()
    if ctx is not None:ctx.counts[name]=ctx.counts.get(name,0)+amount


@contextmanager
def stage(name):
    if name not in _STAGES:raise ValueError('Unknown retrieval stage')
    started=time.perf_counter()
    try:yield
    finally:
        elapsed=time.perf_counter()-started;counts['stage',name]+=1;seconds[name]+=elapsed
        from app.retrieval.product.request_context import current
        ctx=current.get()
        if ctx is not None:ctx.timings[name]=ctx.timings.get(name,0)+elapsed*1000


def prometheus_lines(enabled):
    lines=[f'chatbot_retrieval_intelligence_enabled {int(enabled)}']
    for (kind,name),value in sorted(counts.items()):
        if kind=='event':lines.append(f'chatbot_retrieval_events_total{{event="{name}"}} {value}')
        else:
            lines.append(f'chatbot_retrieval_stage_seconds_count{{stage="{name}"}} {value}')
            lines.append(f'chatbot_retrieval_stage_seconds_sum{{stage="{name}"}} {seconds[name]:.6f}')
    return lines
