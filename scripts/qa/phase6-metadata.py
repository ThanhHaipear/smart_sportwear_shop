"""Current derived-index metadata and safe dependency health, read-only."""
import json,os
from pathlib import Path
import httpx,psycopg
ROOT=Path(__file__).resolve().parents[2]
report={'database_writes':0,'source_schema':'tmp/phase6/preflight.json'}
try:
    with psycopg.connect(os.environ['SEARCH_DATABASE_URL'],connect_timeout=10) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        total,missing=conn.execute('select count(*),count(*) filter(where color_family is null) from ai_search.variant_facets').fetchone()
        documents=conn.execute("select count(*) from ai_search.search_documents where status='ACTIVE'").fetchone()[0]
        report.update(search_variants=total,search_missing_families=missing,active_search_documents=documents)
        conn.rollback()
except Exception as exc:report['search_inspection']='blocked_'+type(exc).__name__
try:
    with httpx.Client(trust_env=False,timeout=5) as client:
        response=client.get('http://127.0.0.1:8092/actuator/health')
        body=response.json();report['catalog_health']={'http_status':response.status_code,'status':body.get('status'),
            'components':{name:value.get('status') for name,value in body.get('components',{}).items()}}
except Exception as exc:report['catalog_health']='blocked_'+type(exc).__name__
report['live_sync_delay_ms']=None
(ROOT/'tmp/phase6/metadata.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))
