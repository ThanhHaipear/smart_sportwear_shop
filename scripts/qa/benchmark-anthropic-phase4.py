"""Bounded Anthropic-only generation benchmark; preparation is the default.

Does not change the application, its index, or provider configuration. Oracle
public contexts isolate generation from retrieval. Not a production SLA test.
"""
from __future__ import annotations

import argparse
import asyncio
from contextvars import ContextVar
from dataclasses import asdict
import hashlib
import json
import logging
import math
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'chatbot-service'))
from app.evaluation.phase4 import (SecurityStop, SpendBudget, assess_answer, build_cases,
                                  messages_for, payload_hash, percentiles, scan_public, approved_anthropic_body)


def prepare(corpus_path, config, budget):
    corpus = json.loads(corpus_path.read_text(encoding='utf-8'))
    cases = build_cases(corpus)
    secrets = (config.ANTHROPIC_API_KEY, config.OPENAI_API_KEY, config.JWT_ACCESS_SECRET,
               config.SEARCH_SERVICE_TOKEN, config.CATALOG_SERVICE_TOKEN, config.CHATBOT_DATABASE_URL,
               config.DB_WRITE_URL)
    payloads = [{'id': c['id'], 'messages': messages_for(c, secrets), 'tools': c.get('tools')}
                for c in cases]
    model = (config.LLM_FAST_MODEL if config.LLM_FAST_PROVIDER == 'anthropic' else '') or config.MODEL_NAME
    return cases, secrets, {
        'status': 'prepared_not_run', 'authorization': 'Anthropic only; public/synthetic benchmark data',
        'endpoint': 'https://api.anthropic.com/v1', 'model': model,
        'credential_present': bool(config.ANTHROPIC_API_KEY.strip()),
        'model_availability': 'not_verified_no_api_call', 'network_requests': 0, 'inference_requests': 0,
        'corpus_sha256': hashlib.sha256(corpus_path.read_bytes()).hexdigest(),
        'security': {'payload_validation': 'passed', 'case_count': len(cases),
                     'provenance': 'frozen public product projection + synthetic questions/history/availability',
                     'excluded': ['all source identifiers', 'customer/order data', 'raw stock quantities',
                                  'non-public attributes', 'credentials', 'source code'],
                     'payload_hashes': {p['id']: payload_hash(p['messages']) for p in payloads},
                     'stop_on_violation': True, 'other_providers_allowed': False},
        'budget': asdict(budget), 'planned_concurrency': [1, 2], 'planned_repetitions': 1,
        'planned_order': 'model availability -> token-counted smoke -> concurrency 1 -> concurrency 2 if stable',
        'payloads': payloads,
        'cloud_measurements': {'ttft': None, 'end_to_end': None, 'input_tokens': None, 'output_tokens': None,
                               'estimated_cost_usd': None, 'throughput': None, 'error_rate': None,
                               'retry_rate': None, 'fallback_rate': None},
        'limitations': ['Oracle context isolates generation; does not benchmark retrieval or fresh Catalog validation.',
                        'Structured answer schema differs from current storefront prose; production answer quality remains a separate gate.',
                        'Streaming TTFT is measured at the provider adapter, excluding production SSE/frontend transport.',
                        'Automated checks flag exact facts; fluency, relevance and unsupported prose claims require human review.',
                        'Small development samples cannot establish a production P95/P99 or SLA.']}


async def cloud_run(args, cases, secrets, report, budget, config):
    """The live path is opt-in and was not executed during API-deferred work."""
    import httpx
    from unittest.mock import patch
    from app.providers.anthropic_provider import AnthropicProvider
    from app.providers.base_provider import ModelTarget, ProviderError
    from app.routing import fallback_router
    from app.evaluation.phase4 import TOOLS

    rate_in, rate_out = args.input_usd_per_million, args.output_usd_per_million
    if not all(rate is not None and math.isfinite(rate) and rate > 0 for rate in (rate_in, rate_out)):
        report.update(status='blocked_pricing', reason='Explicit reviewed input/output rates required; no price is assumed')
        return
    if not args.pricing_source or not args.pricing_source.startswith(('https://platform.claude.com/', 'https://docs.anthropic.com/', 'https://www.anthropic.com/')):
        report.update(status='blocked_pricing', reason='Supply an official reviewed pricing source URL')
        return
    if not report['credential_present']:
        report.update(status='blocked_missing_key', reason='ANTHROPIC_API_KEY unavailable')
        return
    model = report['model']
    if not re.fullmatch(r'claude-[a-zA-Z0-9.-]+', model):
        report.update(status='blocked_model', reason='Invalid Anthropic model identifier')
        return
    # This copy only affects this process and enforces the authorized provider.
    cfg = config.model_copy(update={'MODEL_PROVIDER': 'anthropic', 'MODEL_NAME': model,
        'LLM_FAST_PROVIDER': 'anthropic', 'LLM_FAST_MODEL': model,
        'LLM_ADVANCED_PROVIDER': 'anthropic', 'LLM_ADVANCED_MODEL': model,
        'LLM_APPROVED_FALLBACKS': [], 'LLM_EXTERNAL_ENABLED': True,
        'ANTHROPIC_API_BASE_URL': 'https://api.anthropic.com/v1',
        'LLM_MAX_OUTPUT_TOKENS': budget.max_output_tokens})
    target = ModelTarget('anthropic', model)
    context = ContextVar('phase4_case', default=None)
    call_context = ContextVar('phase4_calls', default=None)
    lock = asyncio.Lock()
    attempts = []
    stopped = []
    raw = httpx.AsyncHTTPTransport(retries=0, trust_env=False)
    headers = {'x-api-key': cfg.ANTHROPIC_API_KEY, 'anthropic-version': '2023-06-01'}

    async def metadata(method, path, body=None):
        # No arbitrary URL, redirects, environment proxy or upstream-body logging.
        if path != f'models/{model}' and path != 'messages/count_tokens':
            raise SecurityStop('unapproved_metadata_endpoint')
        async with lock:
            budget.http()
        request = httpx.Request(method, 'https://api.anthropic.com/v1/' + path, headers=headers, json=body)
        response = await asyncio.wait_for(raw.handle_async_request(request), timeout=cfg.LLM_ATTEMPT_TIMEOUT_SECONDS)
        try:
            await response.aread()
            if response.status_code >= 300:
                raise ProviderError('authentication' if response.status_code in (401, 403) else 'model_or_token_count_unavailable')
            return response.json()
        finally:
            await response.aclose()

    class GuardedTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            try:
                case = context.get()
                if case is None or request.method != 'POST' or str(request.url) != 'https://api.anthropic.com/v1/messages':
                    raise SecurityStop('unapproved_destination_or_method')
                body = json.loads(await request.aread())
                expected = approved_anthropic_body(case, model, budget.max_output_tokens, secrets)
                if body != expected:
                    raise SecurityStop('payload_differs_from_approved_fixture')
                scan_public(body, secrets)
                count_body = {k: v for k, v in body.items() if k in ('model', 'system', 'messages', 'tools', 'tool_choice')}
                counted = await metadata('POST', 'messages/count_tokens', count_body)
                async with lock:
                    budget.reserve(counted.get('input_tokens'), rate_in, rate_out)
                    budget.http()
                attempt = {'case': case['id'], 'input_token_bound': counted['input_tokens'],
                           'input_tokens': None, 'output_tokens': None}
                attempts.append(attempt)
                call_context.get().append(attempt)
                attempt['_started'] = time.perf_counter()
                return await raw.handle_async_request(request)
            except SecurityStop as exc:
                stopped.append(str(exc))
                raise ProviderError('benchmark_security_or_budget_stop') from None

        async def aclose(self):
            pass  # the shared underlying transport is closed once by this runner

    adapter = AnthropicProvider(cfg, transport=GuardedTransport())
    def factory(selected_config, selected_target):
        if selected_target != target:
            stopped.append('unapproved_provider_or_model')
            raise ProviderError('benchmark_security_or_budget_stop')
        return adapter

    rows = []
    async def one(case, concurrency, smoke=False):
        if stopped:
            return None
        token = context.set(case)
        call_records = []
        call_token = call_context.set(call_records)
        began = time.perf_counter()
        ttft = None
        usage = None
        text = ''
        selected = None
        try:
            messages = messages_for(case, secrets)
            if case.get('stream'):
                # Existing adapter exposes usage; existing router retains retry,
                # TTFT/idle timeout, total budget and partial-stream protection.
                parts = []
                async for delta in fallback_router.stream(cfg, messages, temperature=0, max_tokens=budget.max_output_tokens):
                    if ttft is None:
                        ttft = (time.perf_counter() - began) * 1000
                    parts.append(delta)
                text = ''.join(parts)
            else:
                result = await fallback_router.complete(cfg, messages, temperature=0, max_tokens=budget.max_output_tokens,
                                                        tools=case.get('tools'), operation='phase4_generation')
                if result:
                    text, usage, selected = result.text, result.usage, result.tool_call
            scan_public({'answer': text, 'tool_call': selected}, secrets)
            status = 'success' if text or selected else 'no_completion'
        except SecurityStop as exc:
            stopped.append(str(exc))
            text, selected = '', None
            status = 'security_blocked'
        except Exception:
            status = 'failed'  # never persist upstream exception bodies
        finally:
            context.reset(token)
            call_context.reset(call_token)
        calls = len(call_records)
        if call_records:
            last = call_records[-1]
            incoming, outgoing = last['input_tokens'], last['output_tokens']
        else:
            incoming = outgoing = None
        row = {'case': case['id'], 'concurrency': concurrency, 'smoke': smoke,
               'status': status, 'end_to_end_ms': (time.perf_counter() - began) * 1000,
               'provider_ttft_ms': call_records[-1].get('ttft_ms') if call_records else None,
               'pipeline_first_text_ms': ttft,
               'input_tokens': incoming, 'output_tokens': outgoing, 'attempts': call_records,
               'llm_calls': calls, 'retry_calls': max(0, calls - 1), 'provider_fallbacks': 0,
               'answer': text, 'tool_call': selected, 'quality': assess_answer(case, text, selected)}
        rows.append(row)
        if status != 'success':
            stopped.append('stop_after_unsuccessful_completion')
        return row

    # Mutable task-local records survive the router's asyncio.wait_for child task.
    class MeteredAdapter:
        async def complete(self, *a, **kw):
            result = await adapter.complete(*a, **kw)
            if result.usage and call_context.get():
                call_context.get()[-1].update(input_tokens=result.usage.input_tokens, output_tokens=result.usage.output_tokens)
            return result

        async def stream(self, *a, **kw):
            async for chunk in adapter.stream(*a, **kw):
                if chunk.text and call_context.get() and 'ttft_ms' not in call_context.get()[-1]:
                    record = call_context.get()[-1]
                    record['ttft_ms'] = (time.perf_counter() - record['_started']) * 1000
                if chunk.usage and call_context.get():
                    call_context.get()[-1].update(input_tokens=chunk.usage.input_tokens, output_tokens=chunk.usage.output_tokens)
                yield chunk

    metered = MeteredAdapter()
    def metered_factory(c, t):
        factory(c, t)  # authorization check
        return metered

    try:
        availability = await metadata('GET', f'models/{model}')
        if not availability.get('id'):
            raise ProviderError('invalid_model_metadata')
        report['model_availability'] = 'verified_by_authenticated_model_lookup'
        with patch.object(fallback_router, 'build_provider', metered_factory):
            began = time.perf_counter()
            smoke = await one(next(c for c in cases if c['id'] == 'search'), 1, True)
            if not smoke or smoke['status'] != 'success' or not smoke['quality']['machine_checks_passed'] or stopped:
                report.update(status='stopped_smoke', reason='Smoke failed security, availability or exact fact checks')
            else:
                report['status'] = 'evaluated_cloud'
                for concurrency in (1, 2):
                    semaphore = asyncio.Semaphore(concurrency)
                    async def bounded(case):
                        async with semaphore:
                            return await one(case, concurrency)
                    stage = await asyncio.gather(*(bounded(c) for c in cases))
                    if stopped or any(r is None or r['status'] != 'success' or not r['quality']['machine_checks_passed'] for r in stage):
                        report.update(status='stopped_unstable', reason='No concurrency escalation after errors or a budget/security stop')
                        break
            report['wall_seconds'] = time.perf_counter() - began
    except Exception:
        report.update(status='blocked_preflight', reason='Model availability or token-count preflight failed; inspect credentials/model without exposing upstream body')
    finally:
        await raw.aclose()
    report['network_requests'] = budget.http_requests
    report['inference_requests'] = budget.attempts
    report['budget'] = asdict(budget)
    report['security_stops'] = stopped
    report['runs'] = rows
    for attempt in attempts:
        attempt.pop('_started', None)
    successful = [r for r in rows if r['status'] == 'success']
    known_usage = [r for r in attempts if r['input_tokens'] is not None and r['output_tokens'] is not None]
    report['cloud_measurements'] = {
        'ttft': percentiles([r['provider_ttft_ms'] for r in successful if r['provider_ttft_ms'] is not None]),
        'end_to_end': percentiles([r['end_to_end_ms'] for r in rows]),
        'by_concurrency': {str(c): percentiles([r['end_to_end_ms'] for r in rows if r['concurrency'] == c and not r['smoke']]) for c in (1, 2)},
        'input_tokens_known': sum(r['input_tokens'] for r in known_usage) if known_usage else None,
        'output_tokens_known': sum(r['output_tokens'] for r in known_usage) if known_usage else None,
        'estimated_cost_usd_known_usage': sum((r['input_tokens'] * rate_in + r['output_tokens'] * rate_out) / 1_000_000 for r in known_usage) if known_usage else None,
        'usage_complete': len(known_usage) == len(attempts) and bool(attempts),
        'cost_ceiling_reserved_usd': budget.reserved_usd,
        'failed_attempt_billing': 'unknown; reservations retained',
        'pricing': {'input_usd_per_million': rate_in, 'output_usd_per_million': rate_out, 'source': args.pricing_source},
        'throughput': len(rows) / report['wall_seconds'] if report.get('wall_seconds') else None,
        'error_rate': sum(r['status'] != 'success' for r in rows) / len(rows) if rows else None,
        'retry_rate': sum(r['retry_calls'] for r in rows) / budget.attempts if budget.attempts else None,
        'fallback_rate': 0 if rows else None,
        'note': 'Provider fallback disabled by benchmark authorization; deterministic application fallback is measured separately.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path, default=ROOT / 'services/search-service/evaluation/phase3/corpus.json')
    parser.add_argument('--output', type=Path, default=ROOT / 'tmp/phase4/cloud.json')
    parser.add_argument('--run-cloud', action='store_true')
    parser.add_argument('--max-attempts', type=int, default=24)
    parser.add_argument('--max-http-requests', type=int, default=50)
    parser.add_argument('--max-usd', type=float, default=1)
    parser.add_argument('--max-input-tokens', type=int, default=2500)
    parser.add_argument('--max-output-tokens', type=int, default=384)
    parser.add_argument('--input-usd-per-million', type=float)
    parser.add_argument('--output-usd-per-million', type=float)
    parser.add_argument('--pricing-source')
    args = parser.parse_args()
    from app.config.settings import settings
    budget = SpendBudget(args.max_attempts, args.max_http_requests, args.max_usd, args.max_input_tokens, args.max_output_tokens)
    logging.disable(logging.CRITICAL)  # benchmark reports are allowlisted, no raw payload/error logging
    try:
        cases, secrets, report = prepare(args.corpus, settings, budget)
    except SecurityStop:
        report = {'status': 'blocked_payload_validation', 'reason': 'Rejected input omitted from all artifacts',
                  'credential_present': bool(settings.ANTHROPIC_API_KEY.strip()),
                  'model_availability': 'not_verified_no_api_call', 'network_requests': 0, 'inference_requests': 0}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report))
        return
    if args.run_cloud:
        asyncio.run(cloud_run(args, cases, secrets, report, budget, settings))
    elif not report['credential_present']:
        report.update(status='blocked_missing_key', reason='Prepared only: no Anthropic key; user deferred API calls')
    else:
        report.update(status='prepared_not_run', reason='API calls deferred; explicit --run-cloud required')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('status', 'credential_present', 'model_availability', 'network_requests', 'inference_requests')}))


if __name__ == '__main__':
    main()
