"""Phase7C preparation by default; only Stage A may execute with owner approval.

Reuses the application OpenAI adapter. No service startup, provider fallback or
retry. Later stages remain gated on the actual minimal-generation result.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import logging
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'chatbot-service'))
import httpx
from app.config.settings import Settings
from app.evaluation.phase4 import SpendBudget, SecurityStop, scan_public
from app.providers.base_provider import ModelTarget, ProviderError
from app.providers.openai_provider import OpenAIProvider

OUT = ROOT / 'tmp/phase7c'
MODEL = 'gpt-6-luna'
INPUT_RATE, OUTPUT_RATE = .1, .5
LIMITS = dict(max_attempts=32, max_http_requests=70, max_usd=1,
              max_input_tokens=2500, max_output_tokens=384)
MODEL_SOURCE = 'https://developers.openai.com/api/docs/models/gpt-6-luna'


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.pending')
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
    temp.replace(path)


class Ledger:
    """One ledger shared by all eventual stages; failed reservations stay spent."""
    def __init__(self, path):
        self.path = path
        if path.exists():
            self.doc = json.loads(path.read_text(encoding='utf-8'))
            if self.doc.get('provider') != 'openai' or self.doc.get('model') != MODEL:
                raise SecurityStop('ledger_identity_mismatch')
            self.budget = SpendBudget(**self.doc['budget'])
            if any(getattr(self.budget, key) != value for key, value in LIMITS.items()):
                raise SecurityStop('ledger_limits_mismatch')
        else:
            self.budget = SpendBudget(**LIMITS)
            self.doc = dict(provider='openai', model=MODEL, approval_status='pending_owner',
                            known_usage_cost_usd=0, unresolved_usage_attempts=0)
            self.persist()

    def persist(self):
        self.doc.update(budget=asdict(self.budget), updated_at_utc=datetime.now(timezone.utc).isoformat())
        write_json(self.path, self.doc)

    def admit(self, *, generation=False):
        if self.budget.max_http_requests is not None and self.budget.http_requests >= self.budget.max_http_requests:
            raise SecurityStop('http_request_budget_exhausted')
        if generation:
            self.budget.reserve(2500, INPUT_RATE, OUTPUT_RATE)
            self.doc['unresolved_usage_attempts'] += 1
        self.budget.http()
        # Both reservations durable before the HTTP transport receives anything.
        self.persist()

    def usage(self, usage):
        if usage is None or usage.input_tokens is None or usage.output_tokens is None:
            return
        self.doc['known_usage_cost_usd'] += (usage.input_tokens * INPUT_RATE + usage.output_tokens * OUTPUT_RATE) / 1e6
        self.doc['unresolved_usage_attempts'] -= 1
        self.persist()


def experimental_config(config):
    return config.model_copy(update=dict(MODEL_PROVIDER='openai', MODEL_NAME=MODEL,
        LLM_FAST_PROVIDER='', LLM_FAST_MODEL='', LLM_ADVANCED_PROVIDER='', LLM_ADVANCED_MODEL='',
        LLM_APPROVED_FALLBACKS=[], OPENAI_API_BASE_URL='https://api.openai.com/v1',
        OPENAI_REASONING_EFFORT='none', OPENAI_RESPONSE_SCHEMA={},
        LLM_MAX_ATTEMPTS=1, LLM_RETRIES_PER_MODEL=0, LLM_MAX_OUTPUT_TOKENS=384,
        LLM_SHOPPING_SYNTHESIS_ENABLED=False))


def approval_check(path):
    if not path or not path.exists():
        raise SecurityStop('missing_owner_approval')
    approval = json.loads(path.read_text(encoding='utf-8-sig'))
    if not (approval.get('approved') is True and approval.get('provider') == 'openai'
            and approval.get('model') == MODEL and approval.get('public_synthetic_only') is True
            and approval.get('budget') == LIMITS):
        raise SecurityStop('owner_approval_scope_mismatch')


class MinimalTransport(httpx.AsyncBaseTransport):
    def __init__(self, raw, ledger, secrets, events):
        self.raw, self.ledger, self.secrets, self.events = raw, ledger, secrets, events

    async def handle_async_request(self, request):
        if request.url.scheme != 'https' or request.url.host != 'api.openai.com' or request.url.port not in (None, 443) or request.url.query:
            raise SecurityStop('unapproved_destination')
        generation = request.method == 'POST' and request.url.path == '/v1/chat/completions'
        if not generation and (request.method, request.url.path) != ('GET', '/v1/models/' + MODEL):
            raise SecurityStop('unapproved_operation')
        if generation:
            body = json.loads(await request.aread())
            expected = dict(model=MODEL, messages=[{'role': 'user', 'content': 'Reply with OK.'}],
                            max_completion_tokens=32, store=False, service_tier='default', reasoning_effort='none',
                            prompt_cache_options={'mode':'explicit'})
            if body != expected:
                raise SecurityStop('minimal_payload_mismatch')
            scan_public(body, self.secrets)
        self.ledger.admit(generation=generation)
        event = {'method': request.method, 'path': request.url.path}
        self.events.append(event)
        try:
            response = await self.raw.handle_async_request(request)
            event['http_status'] = response.status_code
            # Headers report current limits when supplied; never assume public tiers = account quota.
            event['rate_limits'] = {name: value for name, value in response.headers.items()
                                    if name in {'x-ratelimit-limit-requests', 'x-ratelimit-limit-tokens',
                                                'x-ratelimit-remaining-requests', 'x-ratelimit-remaining-tokens'}
                                    and value.isdigit()}
            return response
        except Exception as error:
            event['error_class'] = type(error).__name__
            raise

    async def aclose(self):
        await self.raw.aclose()


def prepare(config):
    # Reuse the original dataset and labels without generating a replacement.
    spec = importlib.util.spec_from_file_location('phase7_existing', ROOT / 'scripts/qa/benchmark-phase7-cloud.py')
    existing = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(existing)
    cases, secrets, old_report, _ = existing.prepare(config)
    secrets = (*secrets, config.GEMINI_API_KEY)
    for payload in old_report['payloads']:
        scan_public(payload, secrets)
    ledger = Ledger(OUT / 'cumulative-budget.json')
    report = dict(phase='7C', status='prepared_pending_owner_approval', provider='openai', model=MODEL,
        credential_present=bool(config.OPENAI_API_KEY.strip()),
        configured_endpoint_official=config.OPENAI_API_BASE_URL.rstrip('/') == 'https://api.openai.com/v1',
        model_documentation=MODEL_SOURCE, pricing=dict(input_per_million=INPUT_RATE, output_per_million=OUTPUT_RATE,
            service_tier='default', currency='USD', verified_date='2026-11-29'),
        model_access='not_checked_pending_approval', billing='not_verified',
        benchmark_case_ids=[case['id'] for case in cases],
        frozen_corpus_sha256=old_report['corpus_sha256'], payload_hashes=old_report['security']['payload_hashes'],
        payload_validation='passed_public_synthetic_projection', network_requests_this_run=0,
        proposed_budget=LIMITS, cumulative_ledger=str(ledger.path.relative_to(ROOT)),
        maximum_reserved_cost_per_attempt_usd=.000442,
        maximum_32_attempt_reservation_usd=.014144,
        client_connection_pool='evaluation-scoped; reusable; closed by owner',
        production_settings_changed=False, services_started=False,
        actual_inference=None, standalone=None, application_synthesis=None, quality_comparison=None,
        metrics=None, next_stage='authenticated model GET then exactly one minimal generation after approval',
        later_stages='B structured output -> C existing product smoke -> D original 14 -> E actual LangGraph fixture/live branch; each requires prior stage success and shared ledger',
        data_storage='store=false; no account-level Zero Data Retention evidence',
        timeouts=dict(production_http_seconds=config.LLM_ATTEMPT_TIMEOUT_SECONDS,
                      production_attempt_seconds=config.LLM_ATTEMPT_TIMEOUT_SECONDS,
                      production_ttft_seconds=config.LLM_TTFT_TIMEOUT_SECONDS,
                      production_stream_idle_seconds=config.LLM_STREAM_IDLE_TIMEOUT_SECONDS,
                      production_llm_budget_seconds=config.LLM_REQUEST_BUDGET_SECONDS,
                      langgraph='no independent whole-graph timeout; shared LLM budget starts at graph entry',
                      services_seconds={'search':config.SEARCH_API_TIMEOUT_SECONDS, 'catalog':config.CATALOG_API_TIMEOUT_SECONDS},
                      isolated_minimal=dict(connect_seconds=5, read_seconds=60, overall_seconds=75,
                                            retries=0, concurrency=1, nonstream_duration_is_not_ttft=True)))
    approval_path=OUT/'approval.json'
    if approval_path.exists():
        approval_check(approval_path)
        report.update(status='prepared_owner_approved',owner_approved=True)
    actual=sorted(OUT.glob('minimal-*.json'))
    if actual:
        result=json.loads(actual[-1].read_text(encoding='utf-8'))
        report.update(actual_inference=result,status='stage_a_success' if result.get('success') else 'blocked_stage_a')
        if result.get('success'):
            report.update(model_access='authenticated_http_200',billing='generation_succeeded_no_billing_settings_changed')
    write_json(OUT / 'plan.json', report)
    return report, ledger, secrets


async def minimal(config, ledger, secrets, approval, report):
    approval_check(approval)
    if list(OUT.glob('minimal-*.json')):
        raise SecurityStop('stage_a_already_recorded_no_automatic_replay')
    if not config.OPENAI_API_KEY.strip():
        raise SecurityStop('missing_openai_key')
    if config.OPENAI_API_BASE_URL.rstrip('/') != 'https://api.openai.com/v1':
        raise SecurityStop('unapproved_configured_endpoint')
    events = []
    transport = MinimalTransport(httpx.AsyncHTTPTransport(retries=0, trust_env=False), ledger, secrets, events)
    timeout = httpx.Timeout(60, connect=5)
    row = dict(stage='A_minimal', provider_ttft_ms=None, customer_visible_ttft_ms=None,
               http_status=None, response_text=None, usage=None, error_category=None)
    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(transport=transport, timeout=timeout, trust_env=False, follow_redirects=False,
                headers={'Authorization':'Bearer ' + config.OPENAI_API_KEY}) as client:
            async def execute():
                from app.providers.openai_provider import openai_status
                access = await client.get('https://api.openai.com/v1/models/' + MODEL)
                await openai_status(access)
                if access.json().get('id') != MODEL:
                    raise SecurityStop('model_metadata_mismatch')
                report['model_access'] = 'authenticated_http_200'
                begin = time.perf_counter()
                try:
                    result = await OpenAIProvider(experimental_config(config), client=client).complete(
                        ModelTarget('openai', MODEL), [{'role':'user','content':'Reply with OK.'}],
                        temperature=0, max_tokens=32)
                finally:
                    row['generation_elapsed_ms'] = (time.perf_counter()-begin)*1000
                # Provider content may only be saved after privacy validation.
                ledger.usage(result.usage)
                scan_public(result.text, secrets)
                row.update(response_text=result.text, usage=asdict(result.usage), success=bool(result.text.strip()))
            await asyncio.wait_for(execute(), timeout=75)
    except ProviderError as error:
        row['error_category'] = error.category
        if events and events[-1]['method'] == 'POST': ledger.usage(error.usage)
    except (asyncio.TimeoutError, httpx.TimeoutException) as error:
        row['error_category'] = 'overall_deadline' if isinstance(error, asyncio.TimeoutError) else type(error).__name__
    except httpx.NetworkError:
        row['error_category'] = 'connection'
    finally:
        row['elapsed_including_access_preflight_ms'] = (time.perf_counter()-start)*1000
        row['http_status'] = events[-1].get('http_status') if events else None
        row['safe_http_diagnostics'] = events
        row['budget'] = asdict(ledger.budget)
        write_json(OUT / ('minimal-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f') + '.json'), row)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute-minimal', action='store_true')
    parser.add_argument('--approval', type=Path)
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    OUT.mkdir(parents=True, exist_ok=True)
    lock = OUT / 'execution.lock'
    try:
        with lock.open('x') as file:
            file.write('phase7c')
    except FileExistsError:
        raise SystemExit('Execution lock exists; reconcile before resuming')
    try:
        config = Settings(_env_file=ROOT / 'chatbot-service/.env')
        report, ledger, secrets = prepare(config)
        if args.execute_minimal:
            result = asyncio.run(minimal(config, ledger, secrets, args.approval, report))
            report.update(actual_inference=result, status='stage_a_success' if result.get('success') else 'blocked_stage_a')
        write_json(OUT / 'plan.json', report)
        print(json.dumps({'status':report['status'], 'credential_present':report['credential_present'],
                          'inference_attempts':ledger.budget.attempts, 'http_requests':ledger.budget.http_requests}))
    except SecurityStop as error:
        print(json.dumps({'status':'blocked', 'category':str(error)}))
        raise SystemExit(2)
    finally:
        lock.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
