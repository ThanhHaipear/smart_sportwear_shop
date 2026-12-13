"""Local readiness/schema inspection, no writes and no secret output."""
import datetime,hashlib,json,os
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode
import httpx,psutil

ROOT=Path(__file__).resolve().parents[2]
out=ROOT/'tmp/phase6';out.mkdir(parents=True,exist_ok=True)
report={'time_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'available_ram_gib':psutil.virtual_memory().available/2**30,'services':[]}
with httpx.Client(trust_env=False,timeout=5) as client:
    for port,path in [(8090,'/health/ready'),(8092,'/actuator/health'),(8002,'/health/live')]:
        try:status=client.get(f'http://127.0.0.1:{port}{path}').status_code
        except httpx.HTTPError:status='unreachable'
        report['services'].append({'port':port,'status':status})
try:
    import psycopg
    raw=os.environ['CATALOG_DATABASE_URL'].removeprefix('jdbc:')
    parts=urlsplit(raw)
    options=[(k,v) for k,v in parse_qsl(parts.query) if k in {'sslmode','connect_timeout','options'}]
    dsn=urlunsplit((parts.scheme,parts.netloc,parts.path,urlencode(options),''))
    with psycopg.connect(dsn,user=os.environ.get('CATALOG_DB_USERNAME'),password=os.environ.get('CATALOG_DB_PASSWORD'),connect_timeout=10) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        rows=conn.execute("select table_name,column_name,data_type from information_schema.columns where table_schema='catalog' and table_name in ('products','product_variants') order by table_name,ordinal_position").fetchall()
        report['catalog_schema']=[{'table':r[0],'column':r[1],'type':r[2]} for r in rows]
        report['catalog_variant_count']=conn.execute('select count(*) from catalog.product_variants').fetchone()[0]
        conn.rollback()
    report['schema_inspection']='read_only_success'
except Exception as exc:report['schema_inspection']='blocked_'+type(exc).__name__
report['phase5_preserved']=all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==digest
    for path,digest in json.loads((out/'phase5-preserved.json').read_text(encoding='utf-8')).items())
(out/'preflight.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in report.items() if k!='catalog_schema'}))
