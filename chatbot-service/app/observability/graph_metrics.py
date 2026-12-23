"""Node timing inside LangGraph. Metadata only: no prompts, tokens or customer IDs."""
from collections import Counter, deque
from functools import wraps
import json
import logging
import time
from app.routing.request_budget import current_budget
from app.observability.http_middleware import current_correlation_id
from app.observability.llm_metrics import observe, span

node_calls, node_seconds, node_attempts = Counter(), Counter(), Counter()
recent_runs = deque(maxlen=256)
logger = logging.getLogger('chatbot.graph')


def timed_node(name, function):
    @wraps(function)
    async def measured(state):
        started=time.perf_counter()
        budget=current_budget.get()
        before=budget.attempts if budget else 0
        status='success'
        with span('chat.node.'+name,{'graph.node':name,'correlation_id':current_correlation_id()}):
            try:
                result=await function(state)
            except BaseException:
                status='error'
                raise
            finally:
                seconds=time.perf_counter()-started
                attempts=(budget.attempts-before) if budget else 0
                node_calls[name]+=1
                node_seconds[name]+=seconds
                node_attempts[name]+=attempts
                observe('chatbot_graph_node_duration_seconds',(name,status),seconds)
                logger.info(json.dumps(dict(event='graph_node',correlation_id=current_correlation_id(),node=name,
                    status=status,latency_ms=round(seconds*1000,3),llm_attempts=attempts),separators=(',',':')))
        return {**(result or {}),'node_timings':[dict(node=name,latency_ms=round(seconds*1000,3),llm_attempts=attempts)]}
    return measured


def record_run(state,seconds,attempts):
    from app.observability.retrieval_metrics import event
    result=state.get('tool_result') or {}
    if state.get('intent')=='PRODUCT_COMPARE':
        status=result.get('comparisonStatus')
        if status in {'complete','partial','clarify'}:event('comparison_'+status)
    if state.get('intent')=='RECOMMEND_PRODUCTS':event('recommendation_success' if result.get('items') else 'recommendation_empty')
    summary=dict(intent=state.get('intent'),execution_mode=state.get('execution_mode'),model_tier=state.get('model_tier'),
        latency_ms=round(seconds*1000,3),llm_attempts=attempts,node_count=len(state.get('node_timings') or []),
        nodes=state.get('node_timings') or [])
    recent_runs.append(summary)
    logger.info(json.dumps({'event':'graph_completed','correlation_id':current_correlation_id(),**summary},separators=(',',':')))


def snapshot():
    return {'nodes':[dict(node=name,calls=count,mean_latency_ms=round(node_seconds[name]*1000/count,3),llm_attempts=node_attempts[name]) for name,count in node_calls.items()],
            'recent_runs':list(recent_runs)}
