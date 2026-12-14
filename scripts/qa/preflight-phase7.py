"""Read-only Phase7 resource/configuration preflight; never calls AI APIs."""
import csv,datetime,hashlib,json,os,re,socket,subprocess,sys
from pathlib import Path
from urllib.parse import urlsplit
import httpx,psutil
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase7';OUT.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(ROOT/'chatbot-service'))
from app.config.settings import settings
from app.routing.model_router import configured_target


def run():
    resources={'available_ram_gib':psutil.virtual_memory().available/2**30,'total_ram_gib':psutil.virtual_memory().total/2**30,
        'physical_cpu':psutil.cpu_count(logical=False),'logical_cpu':psutil.cpu_count(),'system_cpu_percent':psutil.cpu_percent(interval=.15)}
    ports=[]
    with httpx.Client(trust_env=False,timeout=4) as client:
        for port,path in ((8090,'/health/ready'),(8092,'/actuator/health'),(8002,'/health/live'),(8012,'/health/live'),(5672,None),(6379,None)):
            with socket.socket() as sock:sock.settimeout(.25);opened=sock.connect_ex(('127.0.0.1',port))==0
            row={'port':port,'listening':opened}
            if opened and path:
                try:
                    response=client.get(f'http://127.0.0.1:{port}{path}');row['http_status']=response.status_code
                    body=response.json();row['status']=body.get('status')
                    row['components']={k:{'status':v.get('status'),'error_class':str((v.get('details') or {}).get('error','')).split(':')[0] or None} for k,v in body.get('components',{}).items()}
                except Exception as exc:row['error_class']=type(exc).__name__
            ports.append(row)
    docker={'engine_running':False}
    try:
        result=subprocess.run(['docker','info','--format','{{.ServerVersion}}'],capture_output=True,text=True,timeout=10)
        docker['engine_running']=result.returncode==0
        if result.returncode==0:
            docker['version']=result.stdout.strip() if re.fullmatch(r'[\d.]+',result.stdout.strip()) else 'available'
            result=subprocess.run(['docker','ps','-a','--format','{{.Names}} {{.State}}'],capture_output=True,text=True,timeout=5)
            docker['relevant_containers']=[line for line in result.stdout.splitlines() if re.fullmatch(r'[\w-]*(?:rabbitmq|redis)[\w-]* (?:running|created|exited|paused|restarting|removing|dead)',line)]
    except Exception as exc:docker['error_class']=type(exc).__name__
    target=configured_target(settings);providers={}
    for name in ('anthropic','openai'):
        key=getattr(settings,name.upper()+'_API_KEY');base=getattr(settings,name.upper()+'_API_BASE_URL')
        parsed=urlsplit(base);expected='api.anthropic.com' if name=='anthropic' else 'api.openai.com'
        providers[name]={'credential_present':bool(key.strip()),'key_validity':'not_verified_no_api_call',
            'official_https_endpoint':parsed.scheme=='https' and parsed.hostname==expected and not parsed.username and not parsed.password,
            'adapter_present':(ROOT/f'chatbot-service/app/providers/{name}_provider.py').exists()}
    preserved_paths=['docs/retrieval-phase6c-report.json','tmp/phase6c/fixture-evaluation.json','docs/retrieval-phase6b-report.json']
    frozen=ROOT/'services/search-service/evaluation/phase6'
    manifest=json.loads((frozen/'manifest.json').read_text(encoding='utf-8'))
    preserved_paths += [str((frozen/name).relative_to(ROOT)) for name in manifest['sha256']]
    preserved={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest() for path in preserved_paths}
    if not (OUT/'preserved.json').exists():(OUT/'preserved.json').write_text(json.dumps(preserved,indent=2),encoding='utf-8')
    with (frozen/'independent-review.csv').open(encoding='utf-8-sig',newline='') as stream:reviews=list(csv.DictReader(stream))
    completed=sum(bool(r.get('reviewer','').strip() and r.get('decision','').strip()) for r in reviews)
    services_ready=all(next(r for r in ports if r['port']==p).get('http_status')==200 for p in (8090,8092))
    reserve=1.75 if services_ready else 4.75
    report={'time_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'resources':resources,'ports':ports,'docker':docker,
        'minimum_set':{'required':['Search8090','Catalog8092','Existing PostgreSQL connectivity','RabbitMQ for current Catalog readiness','Isolated chatbot8012 with in-memory sessions'],
            'not_required':['Redis for in-memory canary','Identity/Sales/Gateway/Recommendation HTTP services','Frontend','Search worker','Local model runtime'],
            'minimum_available_ram_gib_before_start':reserve,
            'estimate_basis':'Conservative guard: prior startup of Docker/broker/Java/Search reduced free RAM by roughly3.9GiB; retain~0.75GiB. If Search/Catalog already healthy reserve1.75GiB for isolated tooling. Not a hardware benchmark or resource guarantee.',
            'catalog_db_pool_max':4,'search_pool':'existing bounded configuration unchanged'},
        'resource_stage':'READY' if resources['available_ram_gib']>=reserve else 'BLOCKED',
        'live_stage':'BLOCKED_PENDING_PHASE7_EXECUTION_APPROVAL' if resources['available_ram_gib']>=reserve else 'BLOCKED_RESOURCES',
        'providers':providers,'configured_fast_target':{'provider':target.provider if target.provider in providers else 'unsupported',
            'model':target.model if re.fullmatch(r'[A-Za-z0-9._:-]{1,100}',target.model) else 'invalid_model_configuration'},
        'remote_model_availability':'not_verified_no_api_call','cloud_stage':'BLOCKED_MISSING_KEY' if not providers.get(target.provider,{}).get('credential_present') else 'BLOCKED_PENDING_PHASE7_PROVIDER_AND_BUDGET_APPROVAL',
        'configured_pricing_present':target.provider+':'+target.model in settings.LLM_PRICING,
        'approved_phase7_cloud_budget':False,'external_ai_calls':0,'workloads_executed':False,'services_started':False,
        'independent_review':{'completed':completed,'required':len(reviews),'status':'pending' if completed<len(reviews) else 'requires_versioned_review'},
        'phase6c_summary':json.loads((ROOT/'docs/retrieval-phase6c-report.json').read_text(encoding='utf-8'))['fixture_validation']['enhanced_by_split']}
    (OUT/'preflight.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({k:report[k] for k in ('resources','ports','docker','resource_stage','live_stage','providers','configured_fast_target','cloud_stage','configured_pricing_present','independent_review')}))


if __name__=='__main__':run()
