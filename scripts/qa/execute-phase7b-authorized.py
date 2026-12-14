"""Execution-only orchestration for the existing approved Phase7B benchmark.

No application features/settings files are changed. Persistent reservations are
written before dispatch. This ledger must be reused by application evaluation.
"""
import argparse,asyncio,datetime,importlib.util,json,logging,os,re,sys
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase7b';sys.path.insert(0,str(ROOT/'chatbot-service'))
from app.evaluation.phase4 import SpendBudget,SecurityStop,scan_public
import httpx
spec=importlib.util.spec_from_file_location('existing_phase7',ROOT/'scripts/qa/benchmark-phase7-cloud.py')
existing=importlib.util.module_from_spec(spec);spec.loader.exec_module(existing)
LEDGER=OUT/'cumulative-budget.json'


class PersistentBudget(SpendBudget):
    def persist(self):
        doc={'budget':asdict(self),'updated_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
             'note':'Cumulative Phase7B reservations; never reset/reclaim failed-attempt reservations.'}
        temp=LEDGER.with_suffix('.pending');temp.write_text(json.dumps(doc,indent=2),encoding='utf-8');temp.replace(LEDGER)
    def http(self):super().http();self.persist()
    def reserve(self,*a,**kw):super().reserve(*a,**kw);self.persist()


def load_budget():
    if LEDGER.exists():return PersistentBudget(**json.loads(LEDGER.read_text())['budget'])
    for file in OUT.rglob('cloud-execution.json'):
        old=json.loads(file.read_text(encoding='utf-8-sig'))
        if old.get('inference_requests',0) or old.get('network_requests',0):raise RuntimeError('Nonzero historical execution requires reconciliation; refusing fresh budget')
    budget=PersistentBudget(max_attempts=32,max_http_requests=70,max_usd=1,max_input_tokens=2500,max_output_tokens=384)
    budget.persist();return budget


class AuditTransport(httpx.AsyncBaseTransport):
    def __init__(self,raw,secrets,events):self.raw,self.secrets,self.events=raw,secrets,events
    async def handle_async_request(self,request):
        if request.url.scheme!='https' or request.url.host!='api.anthropic.com' or request.url.port not in (None,443):raise SecurityStop('unapproved_destination')
        if (request.method,request.url.path) not in {('GET','/v1/models/claude-sonnet-4-6'),('POST','/v1/messages'),('POST','/v1/messages/count_tokens')}:raise SecurityStop('unapproved_operation')
        if request.method=='POST':
            body=json.loads(await request.aread());scan_public(body,self.secrets)
            if body.get('model')!='claude-sonnet-4-6' or body.get('max_tokens',384)>384:raise SecurityStop('unapproved_model_or_output_limit')
        row={'method':request.method,'path':request.url.path};self.events.append(row)
        try:
            response=await self.raw.handle_async_request(request);row['status']=response.status_code
            if response.status_code>=400:
                await response.aread()
                try:
                    error=response.json().get('error') or {};kind=error.get('type')
                    row['error_type']=kind if kind in {'invalid_request_error','authentication_error','permission_error','not_found_error','rate_limit_error','overloaded_error','api_error'} else 'unknown'
                    text=str(error.get('message') or '')
                    if re.search(r'credit balance.{0,30}too low|insufficient.{0,30}credit',text,re.I):row['safe_category']='billing_credit_insufficient'
                except (ValueError,AttributeError):row['error_type']='unparseable_error'
            return response
        except Exception as exc:row['error_class']=type(exc).__name__;raise
    async def aclose(self):await self.raw.aclose()


async def standalone(output):
    from app.config.settings import settings
    if not settings.ANTHROPIC_API_KEY.strip() or not settings.ANTHROPIC_API_KEY.startswith('sk-ant-'):raise RuntimeError('Anthropic key unavailable or wrong provider format')
    if (settings.LLM_FAST_PROVIDER or settings.MODEL_PROVIDER)!='anthropic' or (settings.LLM_FAST_MODEL or settings.MODEL_NAME)!='claude-sonnet-4-6':raise RuntimeError('Configured provider/model differs from owner approval')
    approved=json.loads((OUT/'approval.json').read_text(encoding='utf-8-sig'))
    if not (approved.get('approved') is True and approved.get('public_synthetic_only') is True and approved.get('provider')=='anthropic' and approved.get('model')=='claude-sonnet-4-6'):raise RuntimeError('Missing matching owner authorization')
    cases,secrets,report,_=existing.prepare(settings);budget=load_budget()
    for field in ('max_attempts','max_http_requests','max_usd','max_input_tokens','max_output_tokens'):
        if getattr(budget,field)!=approved['budget'][field]:raise RuntimeError('Budget differs from approved limits')
    report.update(budget_approved=True,authorization='Explicit owner Phase7B approval; cumulative ledger reused.')
    events=[];raw=httpx.AsyncHTTPTransport(retries=0,trust_env=False);audit=AuditTransport(raw,secrets,events)
    args=SimpleNamespace(input_usd_per_million=3,output_usd_per_million=15,pricing_source='https://platform.claude.com/docs/en/about-claude/pricing')
    try:
        with patch.object(httpx,'AsyncHTTPTransport',lambda **kw:audit),patch.object(existing.runner,'assess_answer',existing.assess_phase7):
            await existing.runner.cloud_run(args,cases,secrets,report,budget,settings)
    finally:
        budget.persist();report['budget']=asdict(budget);report['safe_http_diagnostics']=events
        report['shared_budget_ledger']='tmp/phase7b/cumulative-budget.json'
        output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'status':report['status'],'model_access':report['model_availability'],'inference_attempts':budget.attempts,
        'http_requests':budget.http_requests,'reserved_usd':budget.reserved_usd,'diagnostics':events}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    logging.disable(logging.CRITICAL)
    lock=OUT/'execution.lock'
    try:
        with lock.open('x',encoding='utf-8') as file:file.write(json.dumps({'pid':os.getpid()}))
    except FileExistsError:raise SystemExit('Another execution lock exists; reconcile before resuming')
    try:asyncio.run(standalone(args.output))
    finally:lock.unlink(missing_ok=True)
