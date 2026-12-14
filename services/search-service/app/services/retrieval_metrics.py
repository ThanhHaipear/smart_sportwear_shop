from contextvars import ContextVar
from contextlib import contextmanager
from collections import Counter
import time

timings=ContextVar('retrieval_timings',default=None)
counts,seconds=Counter(),Counter()


@contextmanager
def measure(stage):
    start=time.perf_counter()
    try:yield
    finally:
        elapsed=time.perf_counter()-start
        counts[stage]+=1;seconds[stage]+=elapsed
        current=timings.get()
        if current is not None:current[stage]=current.get(stage,0)+elapsed*1000
