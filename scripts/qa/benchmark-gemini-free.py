"""Free-only Gemini execution; independent ledger and original14 cases.

Account billing/tier confirmation is explicit owner evidence, not inferred from
an API key. Full benchmark requires known project quotas. No paid fallback.
"""
import argparse,asyncio,datetime,hashlib,importlib.util,json,logging,os,re,sys,time
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase7b-gemini';OUT.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(ROOT/'chatbot-service'))
from app.evaluation.phase4 import SecurityStop,messages_for,scan_public,percentiles
from app.providers.base_provider import ModelTarget,ProviderError
from app.providers.gemini_provider import GeminiProvider,check_gemini_status
from app.routing import fallback_router
import httpx,psutil
spec=importlib.util.spec_from_file_location('phase7cases',ROOT/'scripts/qa/benchmark-phase7-cloud.py')
original=importlib.util.module_from_spec(spec);spec.loader.exec_module(original)
MODEL='gemini-3.8-flash';BASE='https://generativelanguage.googleapis.com/v1beta/'
SCHEMA={'type':'object','properties':{'answer':{'type':'string'},'products':{'type':'array','items':{
    'type':'object','properties':{'name':{'type':'string'},'price':{'type':'number'},'size':{'type':'string'},'color':{'type':'string'},'available':{'type':'boolean'}},
    'required':['name','price','size','color','available'],'additionalProperties':False}},'no_results':{'type':'boolean'},'needs_size_chart':{'type':'boolean'}},
    'required':['answer','products','no_results','needs_size_chart'],'additionalProperties':False}


class Ledger:
    def __init__(self):
        self.path=OUT/'cumulative-budget.json'
        self.data=json.loads(self.path.read_text()) if self.path.exists() else {
            'provider':'gemini','model':MODEL,'max_inference_attempts':32,'max_http_requests':70,
            'max_input_tokens':2500,'max_output_tokens':384,'max_usd':0,'inference_attempts':0,'http_requests':0,'known_cost_usd':0}
        limits={'max_inference_attempts':32,'max_http_requests':70,'max_input_tokens':2500,'max_output_tokens':384,'max_usd':0}
        if self.data['provider']!='gemini' or self.data['model']!=MODEL or any(self.data.get(k)!=v for k,v in limits.items()):raise SecurityStop('ledger_scope_mismatch')
        self.save()
    def save(self):
        self.data['updated_at_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat()
        temp=self.path.with_suffix('.pending');temp.write_text(json.dumps(self.data,indent=2),encoding='utf-8');temp.replace(self.path)
    def http(self):
        if self.data['http_requests']>=self.data['max_http_requests']:raise SecurityStop('http_budget_exhausted')
        self.data['http_requests']+=1;self.save()
    def reserve(self,tokens):
        if type(tokens) is not int or tokens<0 or tokens>self.data['max_input_tokens']:raise SecurityStop('input_token_limit')
        if self.data['inference_attempts']>=self.data['max_inference_attempts']:raise SecurityStop('inference_budget_exhausted')
        self.data['inference_attempts']+=1;self.save()


async def run(args):
    from app.config.settings import settings
    approval=json.loads((OUT/'approval.json').read_text(encoding='utf-8-sig'))
    if not (approval.get('approved') is True and approval.get('provider')=='gemini' and approval.get('model')==MODEL
        and approval.get('public_synthetic_only') is True and approval.get('max_usd')==0
        and approval.get('owner_confirmed_free_tier') is True and approval.get('owner_confirmed_billing_disabled') is True):
        raise SecurityStop('free_tier_or_authorization_not_confirmed')
    if settings.GEMINI_MODEL!=MODEL or not settings.GEMINI_API_KEY.strip():raise SecurityStop('gemini_key_or_model_unavailable')
    if psutil.virtual_memory().available<.5*2**30:raise SecurityStop('standalone_resources_insufficient')
    cases,old_secrets,_,_=original.prepare(settings);secrets=(*old_secrets,settings.GEMINI_API_KEY)
    if len(cases)!=14:raise SecurityStop('case_count_changed')
    for case in cases:messages_for(case,secrets)
    cfg=settings.model_copy(update={'MODEL_PROVIDER':'gemini','MODEL_NAME':MODEL,'GEMINI_MODEL':MODEL,
        'LLM_FAST_PROVIDER':'gemini','LLM_FAST_MODEL':MODEL,'LLM_ADVANCED_PROVIDER':'gemini','LLM_ADVANCED_MODEL':MODEL,
        'LLM_EXTERNAL_ENABLED':True,'LLM_APPROVED_FALLBACKS':[],'GEMINI_FREE_TIER_ONLY':True,
        'GEMINI_API_BASE_URL':BASE.rstrip('/'),'GEMINI_JSON_OUTPUT':True,'GEMINI_RESPONSE_SCHEMA':SCHEMA,
        'LLM_MAX_OUTPUT_TOKENS':384,'LLM_RETRIES_PER_MODEL':0,'LLM_PRICING':{}})
    ledger=Ledger();events=[];rows=[];usage_records=[];quota_exhausted=False
    report={'provider':'gemini','model':MODEL,'status':'started','real_inference':True,'unique_cases':14,
        'approval_source':'Explicit owner reply in conversation','free_tier_evidence':'Official model pricing + explicit owner confirmation of Free Tier/Cloud Billing disabled; no independent Cloud Billing API access.',
        'account_quotas':approval.get('quotas',{}),'billing_modified':False,'paid_provider_fallback':False,
        'standalone_scope':'Real Gemini adapter with approved public oracle context; not Search/Catalog/live retrieval or browser latency.',
        'provider_ttft':None,'customer_visible_ttft':None,'runs':rows,'http_diagnostics':events}
    target=ModelTarget('gemini',MODEL);adapter=None;active=None;active_attempt=None
    def checkpoint():
        report['budget']=ledger.data
        report['usage_records']=usage_records
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    async def request(method,path,body=None):
        nonlocal quota_exhausted
        allowed={'models/'+MODEL,'models/'+MODEL+':countTokens','models/'+MODEL+':generateContent','models/'+MODEL+':streamGenerateContent?alt=sse'}
        if path not in allowed:raise SecurityStop('unapproved_endpoint')
        if body is not None:scan_public(body,secrets)
        ledger.http();event={'method':method,'path':path};events.append(event);checkpoint()
        req=httpx.Request(method,BASE+path,headers={'x-goog-api-key':cfg.GEMINI_API_KEY},json=body,
            extensions={'timeout':{'connect':cfg.LLM_ATTEMPT_TIMEOUT_SECONDS,'read':cfg.LLM_ATTEMPT_TIMEOUT_SECONDS,'write':cfg.LLM_ATTEMPT_TIMEOUT_SECONDS,'pool':2}})
        try:
            response=await asyncio.wait_for(raw.handle_async_request(req),timeout=cfg.LLM_ATTEMPT_TIMEOUT_SECONDS);event['status']=response.status_code
            if response.status_code>=400:
                await response.aread()
                if response.status_code==429:
                    quota_exhausted=True
                    try:
                        details=(response.json().get('error') or {}).get('details') or []
                        event['quota_violations']=[{k:v[k] for k in ('quotaMetric','quotaId','quotaValue') if k in v and isinstance(v[k],str) and re.fullmatch(r'[\w./-]{1,200}',v[k])} for d in details for v in d.get('violations',[])]
                    except (ValueError,TypeError,AttributeError):pass
            checkpoint();return response
        except Exception as exc:event['error_class']=type(exc).__name__;checkpoint();raise
    class Guard(httpx.AsyncBaseTransport):
        async def handle_async_request(self,req):
            nonlocal active_attempt
            if active is None or req.method!='POST' or req.url.host!='generativelanguage.googleapis.com' or req.url.scheme!='https':raise SecurityStop('unapproved_request')
            body=json.loads(await req.aread())
            expected=adapter._body(target,messages_for(active,secrets),0,384,active.get('tools'))
            if body!=expected:raise SecurityStop('payload_changed')
            count=await request('POST','models/'+MODEL+':countTokens',{'generateContentRequest':{'model':'models/'+MODEL,**body}})
            try:
                await count.aread();check_gemini_status(count);value=count.json()['totalTokens']
            finally:await count.aclose()
            ledger.reserve(value)
            active_attempt={'case':active['id'],'counted_input_tokens':value,'input_tokens':None,'output_tokens':None,'ttft_ms':None}
            usage_records.append(active_attempt);checkpoint()
            active_attempt['provider_started']=time.perf_counter()
            response=await request('POST',str(req.url).removeprefix(BASE),body)
            return response
        async def aclose(self):pass
    adapter=GeminiProvider(cfg,Guard())
    class Metered:
        async def complete(self,*a,**kw):
            result=await adapter.complete(*a,**kw)
            if active_attempt and result.usage:active_attempt.update(input_tokens=result.usage.input_tokens,output_tokens=result.usage.output_tokens)
            return result
        async def stream(self,*a,**kw):
            async for chunk in adapter.stream(*a,**kw):
                if chunk.text and active_attempt and active_attempt['ttft_ms'] is None:active_attempt['ttft_ms']=(time.perf_counter()-active_attempt['provider_started'])*1000
                if chunk.usage and active_attempt:active_attempt.update(input_tokens=chunk.usage.input_tokens,output_tokens=chunk.usage.output_tokens)
                yield chunk
    async def one(case,smoke=False):
        nonlocal active,active_attempt
        active=case;active_attempt=None;start=time.perf_counter();text='';call=None
        try:
            if case.get('stream'):
                text=''.join([part async for part in fallback_router.stream(cfg,messages_for(case,secrets),temperature=0,max_tokens=384)])
            else:
                result=await fallback_router.complete(cfg,messages_for(case,secrets),temperature=0,max_tokens=384,tools=case.get('tools'))
                if result:text,call=result.text,result.tool_call
            scan_public({'answer':text,'tool_call':call},secrets)
            status='completed' if text or call else 'no_completion'
            quality=original.assess_phase7(case,text,call) if text or call else None
        except Exception as exc:status='failed_'+type(exc).__name__;quality=None;text='';call=None
        finally:active=None
        row={'case':case['id'],'smoke':smoke,'status':status,'latency_ms':(time.perf_counter()-start)*1000,
            'provider_ttft_ms':active_attempt.get('ttft_ms') if active_attempt else None,'answer':text,'tool_call':call,'quality':quality}
        rows.append(row);checkpoint();return row
    raw=httpx.AsyncHTTPTransport(retries=0,trust_env=False)
    try:
        response=await request('GET','models/'+MODEL)
        try:
            await response.aread();check_gemini_status(response);model=response.json()
            if model.get('name')!='models/'+MODEL:raise SecurityStop('model_metadata_mismatch')
            report['authenticated_model']={'name':model['name'],'supported_methods':model.get('supportedGenerationMethods',[])}
        finally:await response.aclose()
        with patch.object(fallback_router,'build_provider',lambda c,t:Metered() if t==target else (_ for _ in ()).throw(SecurityStop('paid_model_fallback'))):
            smoke=await one(next(c for c in cases if c['id']=='search'),True)
            if quota_exhausted:report['status']='blocked_quota_exhausted'
            elif smoke['status']!='completed' or not smoke['quality']['machine_checks_passed']:report['status']='stopped_smoke'
            elif args.stage=='smoke':report['status']='smoke_completed_batch_pending_verified_quotas'
            else:
                quotas=approval.get('quotas') or {}
                if not all(type(quotas.get(k)) is int and quotas[k]>0 for k in ('rpm','tpm','rpd')):
                    report['status']='blocked_unknown_account_quotas'
                else:
                    report['status']='standalone_completed'
                    for case in cases:
                        # Conservative reservations against the owner's actual project caps.
                        delay=max(60/quotas['rpm'],60*2500/quotas['tpm'])
                        await asyncio.sleep(delay)
                        if ledger.data['inference_attempts']>=min(32,quotas['rpd']):report['status']='stopped_daily_quota_reservation';break
                        row=await one(case)
                        if quota_exhausted:report['status']='blocked_quota_exhausted';break
                        if row['status']!='completed':report['status']='stopped_provider_failure';break
    except Exception as exc:report['status']='blocked_'+type(exc).__name__
    finally:
        await raw.aclose()
        for record in usage_records:record.pop('provider_started',None)
        report['latency']=percentiles([r['latency_ms'] for r in rows])
        report['provider_ttft']=percentiles([r['provider_ttft_ms'] for r in rows if r['provider_ttft_ms'] is not None])
        report['quota_exhausted']=quota_exhausted;checkpoint()
    print(json.dumps({'status':report['status'],'authenticated_model':report.get('authenticated_model'),'budget':ledger.data,'http':events,'runs':[{k:r[k] for k in ('case','status','latency_ms','quality')} for r in rows]}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--stage',choices=['smoke','standalone'],default='smoke')
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();logging.disable(logging.CRITICAL)
    lock=OUT/'execution.lock'
    with lock.open('x',encoding='utf-8') as file:file.write(json.dumps({'pid':os.getpid()}))
    try:asyncio.run(run(args))
    finally:lock.unlink(missing_ok=True)
