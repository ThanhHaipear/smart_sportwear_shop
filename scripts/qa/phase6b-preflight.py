"""Read-only preflight. Does not start services or change retained Phase 6 files."""
import csv,datetime,hashlib,json,re,socket,sys
from pathlib import Path
import httpx,psutil
ROOT=Path(__file__).resolve().parents[2];out=ROOT/'tmp/phase6b';out.mkdir(parents=True,exist_ok=True)
ports=[]
with httpx.Client(trust_env=False,timeout=4) as client:
    for port,path in [(8090,'/health/ready'),(8092,'/actuator/health'),(8002,'/health/ready'),(8012,'/health/live'),(5672,None),(6379,None)]:
        with socket.socket() as probe:
            probe.settimeout(.3);opened=probe.connect_ex(('127.0.0.1',port))==0
        entry={'port':port,'listening':opened}
        if path and opened:
            try:
                response=client.get(f'http://127.0.0.1:{port}{path}');entry['http_status']=response.status_code
                body=response.json();entry['status']=body.get('status');entry['checks']=body.get('checks')
                entry['components']={name:{'status':value.get('status'),
                  'error_class':str((value.get('details') or {}).get('error','')).split(':')[0] or None}
                  for name,value in body.get('components',{}).items()}
            except Exception as exc:entry['error_class']=type(exc).__name__
        ports.append(entry)
phase6=json.loads((ROOT/'docs/retrieval-phase6-report.json').read_text(encoding='utf-8'))
manifest=json.loads((ROOT/'services/search-service/evaluation/phase6/manifest.json').read_text())
base=ROOT/'services/search-service/evaluation/phase6'
hashes=all(hashlib.sha256((base/name).read_bytes()).hexdigest()==value for name,value in manifest['sha256'].items())
with (base/'independent-review.csv').open(encoding='utf-8-sig',newline='') as f:
    worksheet=list(csv.DictReader(f))
reviewed=[row['id'] for row in worksheet if row.get('reviewer','').strip() and row.get('decision','').strip()]
log=ROOT/'logs/local/catalog-service.log';diagnosis={'retained_log_found':log.exists()}
if log.exists():
    raw=log.read_bytes()
    text=raw.decode('utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8',errors='replace').replace('\x00','')
    tail=text[-160000:]
    diagnosis.update(rabbit_health_indicator_failure=bool(re.search(r'Rabbit(?:MQ)?HealthIndicator|Rabbit health check failed',tail,re.I)),
                     connection_refused=bool(re.search(r'Connection refused|ConnectException',tail,re.I)),
                     source='Retained log tail only; current component diagnosis requires a fresh readiness response.')
report={'time_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
  'memory':{'available_gib':psutil.virtual_memory().available/2**30,'total_gib':psutil.virtual_memory().total/2**30},
  'cpu':{'physical':psutil.cpu_count(logical=False),'logical':psutil.cpu_count()},'ports':ports,
  'phase6_archive':{'test_count':phase6['regression_tests']['total'],'cases':manifest['cases'],
                    'fixture_runs':phase6['summary']['fixture_graph_runs'],'frozen_hashes_match':hashes},
  'independent_review':{'worksheet_rows':len(worksheet),'completed_reviewer_decisions':reviewed,
                        'status':'pending' if len(reviewed)<len(worksheet) else 'requires_signed_label_version'},
  'catalog_retained_log_diagnosis':diagnosis,'workload_started':False,'canary_started':False}
name=sys.argv[1] if len(sys.argv)>1 else 'preflight-initial.json'
(out/name).write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))
