from collections import Counter
from contextlib import nullcontext
import json
import logging
from app.observability.http_middleware import current_correlation_id

logger = logging.getLogger('chatbot.llm')
counts, input_tokens, output_tokens = Counter(), Counter(), Counter()
latency, ttft = Counter(), Counter()
histograms = Counter()
routes = Counter()
protection_events=Counter()
protection_fraction=0.0


def record_protection(event,amount_nanos=None,fraction=None,alert_fraction=.8):
    global protection_fraction
    allowed={'admitted','policy_unavailable','wallet_halted','duplicate_reservation','duplicate_request',
        'request_budget_exhausted','daily_budget_exhausted','principal_rate_limited','global_guest_rate_limited',
        'protection_not_enabled','identity_configuration_missing','invalid_namespace','invalid_epoch',
        'invalid_pricing','unsupported_cost_contract','pricing_unknown','unsupported_input_shape','unsupported_paid_tool',
        'input_budget_exceeded','trusted_identity_missing','storage_unavailable','settlement_unavailable',
        'already_settled','unknown_retained','usage_overrun_halted','reconciled'}
    event=event if event in allowed else 'unknown'
    protection_events[event]+=1
    if fraction is not None:
        protection_fraction=fraction
        if fraction>=alert_fraction:protection_events['alert_daily_threshold']+=1
    logger.info(json.dumps(dict(event='llm_protection',reason=event,amount_nanos=amount_nanos,
        daily_fraction=fraction),separators=(',',':')))
_BUCKETS = (.05,.1,.25,.5,1,2,3,5,10,15,30,60)
_provider = None


def observe(name, labels, value):
    histograms[(name,labels,'count')] += 1
    histograms[(name,labels,'sum')] += value
    for bound in _BUCKETS:
        if value<=bound: histograms[(name,labels,str(bound))] += 1


def record_chat(elapsed, first_token=None):
    observe('chatbot_chat_duration_seconds',(),elapsed)
    if first_token is not None: observe('chatbot_chat_ttft_seconds',(),first_token)


def setup(config):
    global _provider
    if not config.OTEL_ENABLED:
        return
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    _provider = TracerProvider(resource=Resource.create({'service.name':'chatbot-service'}))
    if config.OTEL_EXPORTER_OTLP_ENDPOINT:
        _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(
            endpoint=config.OTEL_EXPORTER_OTLP_ENDPOINT.rstrip('/')+'/v1/traces',timeout=2)))
    trace.set_tracer_provider(_provider)


def shutdown():
    if _provider:
        _provider.shutdown()


def span(name, attributes):
    try:
        from opentelemetry import trace
        return trace.get_tracer('chatbot.llm').start_as_current_span(name,attributes=attributes,record_exception=False,set_status_on_exception=False)
    except ImportError:
        return nullcontext()


def record(config, target, operation, status, elapsed, first_token=None, usage=None, fallback=False):
    provider, model = (target.provider,target.model) if target else ('none','none')
    key = provider, model, operation, status
    counts[key] += 1
    latency[key] += elapsed
    observe('chatbot_llm_duration_seconds',key,elapsed)
    if first_token is not None:
        ttft[key] += first_token
        observe('chatbot_llm_ttft_seconds',key,first_token)
    incoming, outgoing = (usage.input_tokens,usage.output_tokens) if usage else (None,None)
    if incoming is not None: input_tokens[key] += incoming
    if outgoing is not None: output_tokens[key] += outgoing
    pricing = config.LLM_PRICING.get(provider+':'+model)
    cost = None
    if pricing and incoming is not None and outgoing is not None and all(pricing.get(key,-1)>=0 for key in ('input_per_million','output_per_million')):
        cost = (incoming*pricing['input_per_million']+outgoing*pricing['output_per_million'])/1_000_000
    try:
        from opentelemetry import trace
        current=trace.get_current_span()
        for key,value in {'llm.status':status,'llm.latency_ms':elapsed*1000,'correlation_id':current_correlation_id(),
                          'gen_ai.usage.input_tokens':incoming,'gen_ai.usage.output_tokens':outgoing,
                          'gen_ai.usage.reasoning_tokens':usage.reasoning_tokens if usage else None,
                          'llm.ttft_ms':first_token*1000 if first_token is not None else None,'llm.estimated_cost_usd':cost}.items():
            if value is not None: current.set_attribute(key,value)
    except ImportError:
        pass
    logger.info(json.dumps(dict(event='llm_attempt',correlation_id=current_correlation_id(),provider=provider,model=model,
        operation=operation,status=status,latency_ms=round(elapsed*1000,2),ttft_ms=round(first_token*1000,2) if first_token is not None else None,
        input_tokens=incoming,output_tokens=outgoing,reasoning_tokens=usage.reasoning_tokens if usage else None,estimated_cost_usd=cost,fallback=fallback),separators=(',',':')))


def prometheus_lines():
    lines=[]
    for reason,value in sorted(protection_events.items()):
        lines.append(f'chatbot_llm_protection_events_total{{reason={json.dumps(reason)}}} {value}')
    lines.append(f'chatbot_llm_protection_daily_fraction {protection_fraction}')
    for (tier,reason),value in sorted(routes.items()):
        lines.append(f'chatbot_model_routes_total{{tier={json.dumps(tier)},reason={json.dumps(reason)}}} {value}')
    for key, count in sorted(counts.items()):
        provider,model,operation,status=key
        labels=','.join(f'{name}={json.dumps(value)}' for name,value in zip(('provider','model','operation','status'),key))
        for name,value in [('attempts_total',count),('latency_seconds_sum',latency[key]),('ttft_seconds_sum',ttft[key]),
                           ('input_tokens_total',input_tokens[key]),('output_tokens_total',output_tokens[key])]:
            lines.append(f'chatbot_llm_{name}{{{labels}}} {value}')
    declared=set()
    for name,key in sorted({(name,key) for name,key,bound in histograms}):
        names=('node','status') if name.startswith('chatbot_graph_node_') else ('provider','model','operation','status')
        labels=','.join(f'{n}={json.dumps(v)}' for n,v in zip(names,key))
        prefix=labels+',' if labels else ''
        if name not in declared:
            lines.append(f'# TYPE {name} histogram')
            declared.add(name)
        for bound in _BUCKETS:
            lines.append(f'{name}_bucket{{{prefix}le="{bound}"}} {histograms[(name,key,str(bound))]}')
        lines.append(f'{name}_bucket{{{prefix}le="+Inf"}} {histograms[(name,key,"count")]}')
        for suffix in ('count','sum'):
            lines.append(f'{name}_{suffix}{{{labels}}} {histograms[(name,key,suffix)]}')
    return lines
