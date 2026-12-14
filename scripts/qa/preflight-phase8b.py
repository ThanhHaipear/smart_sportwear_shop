"""Privacy-safe read-only preflight. Never starts services or calls an AI API."""
import argparse
import csv
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import statistics
import subprocess
import time
from urllib.parse import urlsplit,parse_qs,unquote

import httpx
import psutil
from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase8b'


def env(path):
    return {k:v for k,v in dotenv_values(path).items() if v is not None} if path.exists() else {}


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.pending');temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temporary.replace(path)


def safe_processes():
    values=[]
    for process in psutil.process_iter(['pid','name','memory_info']):
        try:
            info=process.info;name=info['name'] or ''
            scope='not_inspected'
            if re.search(r'python|java',name,re.I):
                try:
                    cmd=' '.join(process.cmdline()).lower();cwd=process.cwd().lower()
                    scope='this_preflight' if 'preflight-phase8b.py' in cmd else 'repository' if str(ROOT).lower() in cwd or str(ROOT).lower() in cmd else 'other'
                except psutil.Error:scope='unknown'
            values.append(dict(pid=info['pid'],name=name,rss_mib=round(info['memory_info'].rss/2**20,2),scope=scope))
        except (psutil.Error,AttributeError):pass
    return dict(largest_rss=sorted(values,key=lambda r:r['rss_mib'],reverse=True)[:15],
        java_python=[v for v in values if re.search('java|python',v['name'],re.I)],
        docker_vm=[v for v in values if re.search('docker|vmmem|wsl',v['name'],re.I)],
        note='RSS can include shared pages; not a sum of unique physical memory. No command lines or process paths exported.')


def docker():
    result={'engine_running':False,'containers':[],'resource_stats':[]}
    try:
        check=subprocess.run(['docker','info','--format','{{.ServerVersion}}'],capture_output=True,text=True,timeout=8)
        result['engine_running']=check.returncode==0
        if check.returncode:
            result['category']='engine_unavailable';return result
        ps=subprocess.run(['docker','ps','-a','--format','{{json .}}'],capture_output=True,text=True,timeout=5)
        for line in ps.stdout.splitlines():
            item=json.loads(line);name=item.get('Names','')
            if re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',name):result['containers'].append({'name':name,'state':item.get('State')})
        stats=subprocess.run(['docker','stats','--no-stream','--format','{{json .}}'],capture_output=True,text=True,timeout=8)
        for line in stats.stdout.splitlines():
            item=json.loads(line);result['resource_stats'].append({k:item.get(k) for k in ('Name','CPUPerc','MemUsage','MemPerc')})
    except (OSError,subprocess.TimeoutExpired,ValueError) as error:result['error_class']=type(error).__name__
    return result


def database_checks(environments,enabled):
    results=[]
    for service,values in environments:
        row={'service':service,'configured':False,'connection_succeeded':False,'read_only_transaction_verified':False}
        raw=values.get('SEARCH_DATABASE_URL') if service=='search' else values.get('CATALOG_DATABASE_URL')
        row['configured']=bool(raw)
        if not raw or not enabled:
            row['status']='not_configured' if not raw else 'not_checked';results.append(row);continue
        started=time.perf_counter()
        try:
            import psycopg
            if service=='search':connection=psycopg.connect(raw,connect_timeout=5,prepare_threshold=None)
            else:
                parsed=urlsplit(raw.removeprefix('jdbc:'));params=parse_qs(parsed.query)
                kwargs=dict(host=parsed.hostname,port=parsed.port or 5432,dbname=parsed.path.lstrip('/'),
                    user=unquote(parsed.username) if parsed.username else values.get('CATALOG_DB_USERNAME','') or params.get('user',[''])[0],
                    password=unquote(parsed.password) if parsed.password else values.get('CATALOG_DB_PASSWORD','') or params.get('password',[''])[0],
                    sslmode=params.get('sslmode',['require'])[0],connect_timeout=5,prepare_threshold=None)
                connection=psycopg.connect(**kwargs)
            with connection:
                connection.execute('SET TRANSACTION READ ONLY',prepare=False)
                connection.execute("SET LOCAL statement_timeout = '3000ms'",prepare=False)
                value=connection.execute("SELECT 1, current_setting('transaction_read_only')",prepare=False).fetchone()
                row.update(connection_succeeded=value[0]==1,read_only_transaction_verified=value[1]=='on',status='passed')
                connection.rollback()
        except Exception as error:
            row.update(status='failed',error_class=type(error).__name__)
            sqlstate=getattr(error,'sqlstate',None)
            if sqlstate and re.fullmatch('[A-Z0-9]{5}',sqlstate):row['sqlstate']=sqlstate
        row['elapsed_ms']=round((time.perf_counter()-started)*1000,2);results.append(row)
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--database',action='store_true');args=parser.parse_args()
    OUT.mkdir(exist_ok=True,parents=True)
    root_values=env(ROOT/'.env.phase10.local')
    search={**env(ROOT/'services/search-service/.env'),**root_values}
    catalog={**env(ROOT/'catalog-service/.env'),**root_values}
    chatbot={**env(ROOT/'chatbot-service/.env'),**root_values}
    samples=[]
    for _ in range(5):samples.append(dict(cpu_percent=psutil.cpu_percent(interval=1),available_ram_gib=round(psutil.virtual_memory().available/2**30,3)))
    ports=[]
    catalog_port=int(catalog.get('SERVER_PORT','8092'));chatbot_port=int(chatbot.get('CHATBOT_PORT','8002'))
    with httpx.Client(timeout=2,trust_env=False,follow_redirects=False) as client:
        for service,port,path in [('search',8090,'/health/ready'),('catalog',catalog_port,'/actuator/health'),
            ('existing_chatbot',chatbot_port,'/health/live'),('canary',8012,'/health/live'),
            ('rabbitmq',5672,None),('redis',6379,None),('gateway',8085,None),('frontend',3000,None)]:
            with socket.socket() as probe:probe.settimeout(.2);opened=probe.connect_ex(('127.0.0.1',port))==0
            row=dict(service=service,port=port,listening=opened)
            if opened and path:
                try:
                    response=client.get(f'http://127.0.0.1:{port}{path}');row['http_status']=response.status_code
                    value=response.json();status=value.get('status')
                    row['status']=status if status in {'ok','UP','DOWN','ready','not_ready','alive','disabled'} else 'unrecognized'
                    row['components']={k:{'status':v.get('status')} for k,v in value.get('components',{}).items() if isinstance(v,dict)}
                except Exception as error:row['error_class']=type(error).__name__
            ports.append(row)
    fields={'search':(['SEARCH_DATABASE_URL','SEARCH_SERVICE_INTERNAL_TOKEN','CATALOG_INTERNAL_TOKEN'],search),
            'catalog':(['CATALOG_DATABASE_URL','CATALOG_DB_USERNAME','CATALOG_DB_PASSWORD','CATALOG_INTERNAL_TOKEN'],catalog),
            'chatbot':(['OPENAI_API_KEY','SEARCH_SERVICE_TOKEN','CATALOG_SERVICE_TOKEN','JWT_ACCESS_SECRET'],chatbot)}
    presence={name:{k:bool(v.get(k)) for k in names} for name,(names,v) in fields.items()}
    # Local launcher deliberately aliases root tokens into chatbot/search settings.
    presence['launcher_token_aliases']={'chatbot_search_token_available':bool(chatbot.get('SEARCH_SERVICE_TOKEN') or root_values.get('SEARCH_SERVICE_INTERNAL_TOKEN')),
        'chatbot_catalog_token_available':bool(chatbot.get('CATALOG_SERVICE_TOKEN') or root_values.get('CATALOG_INTERNAL_TOKEN'))}
    paths=[*list((ROOT/'docs').glob('*phase*-report.json')),ROOT/'docs/chatbot-gemini-free-report.json',
        ROOT/'tmp/phase7c/cumulative-budget.json',ROOT/'tmp/phase7b/cumulative-budget.json',ROOT/'tmp/phase7b-gemini/cumulative-budget.json',
        ROOT/'docs/review/phase8a/blinded-worksheet.csv',ROOT/'docs/review/phase8a/owner-review-key.json',
        ROOT/'docs/review/phase8a/additional-vietnamese-cases.json']
    historical=OUT/'historical-hashes.json'
    if not historical.exists():save(historical,{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.exists() and p.name!='chatbot-phase8b-report.json'})
    worksheet=ROOT/'docs/review/phase8a/blinded-worksheet.csv'
    with worksheet.open(encoding='utf-8-sig',newline='') as file:reviews=list(csv.DictReader(file))
    completed=sum(bool(r.get('reviewer','').strip() and any(r.get(k,'').strip() for k in r if k.endswith(('_A','_B')) and k not in {'response_A','response_B'})) for r in reviews)
    ledger=json.loads((ROOT/'tmp/phase7c/cumulative-budget.json').read_text());b=ledger['budget']
    minimum_ram=min(s['available_ram_gib'] for s in samples)
    report=dict(time_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        resources=dict(samples=samples,available_ram_min_gib=minimum_ram,total_ram_gib=round(psutil.virtual_memory().total/2**30,2),
            cpu_mean_percent=round(statistics.mean(s['cpu_percent'] for s in samples),2),cpu_max_percent=max(s['cpu_percent'] for s in samples),
            disk_free_gib=round(psutil.disk_usage(ROOT.anchor).free/2**30,2),startup_reserve_gib=4.75,
            resource_gate='READY_snapshot_recheck_before_start' if minimum_ram>=4.75 else 'BLOCKED_insufficient_ram'),
        processes=safe_processes(),docker=docker(),ports=ports,environment_presence=presence,
        configuration=dict(search_port_source='services/search-service/run.py hard-coded 8090',catalog_port_source='SERVER_PORT, default 8092',
            canary_port='Explicit isolated 8012; must remain free',
            text_embedding_provider=search.get('TEXT_EMBEDDING_PROVIDER','disabled'),
            text_embedding_model=search.get('TEXT_EMBEDDING_MODEL','text-embedding-3-small'),
            visual_search_enabled=search.get('VISUAL_SEARCH_ENABLED','true').lower()=='true',
            visual_startup_risk='If visual local provider is enabled, startup prepares model; isolated text-only API must disable visual search before start, without touching embedding index',
            migrations='Catalog wrapper disables Flyway and events; no Search worker; canary persistent storage disabled'),
        postgres=database_checks([('search',search),('catalog',catalog)],args.database),
        human_review=dict(status='PENDING' if completed<len(reviews) else 'REQUIRES_REVIEW_VALIDATION',rows=len(reviews),actual_reviewer_rows=completed,
            independent_expected_labels_for_12_new_cases='not_supplied_not_evaluated'),
        remaining_cloud_budget=dict(attempts=32-b['attempts'],http_requests=70-b['http_requests'],admission_usd=round(1-b['reserved_usd'],9),
            known_usage_cost_usd=ledger['known_usage_cost_usd'],limits_unchanged=True),
        services_started=False,ai_api_calls=0,canary_started=False,production_flags_changed=False)
    save(OUT/'preflight.json',report)
    print(json.dumps({k:report[k] for k in ('resources','docker','ports','environment_presence','configuration','postgres','human_review','remaining_cloud_budget')}))


if __name__=='__main__':main()
