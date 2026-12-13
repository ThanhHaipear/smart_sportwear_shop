"""Bounded read-only reproduction; records exception classes, never DSNs/messages."""
import json,os
from pathlib import Path
import psycopg
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase6b'


def run():
    data=json.loads((OUT/'live-results.json').read_text(encoding='utf-8'))
    failed=[h['search_request'] for r in data['runs'] if r['phase']=='quality' and r['mode']=='baseline' for h in r['http'] if h.get('status')==503][:2]
    result={'scope':'Up to 48 SELECT search_text calls, each in an explicitly READ ONLY transaction; no application configuration change.','runs':[]}
    for threshold in (5,None):
        with psycopg.connect(os.environ['SEARCH_DATABASE_URL'],connect_timeout=10,prepare_threshold=threshold) as conn:
            for n in range(12):
                for request in failed:
                    row={'prepare_threshold':threshold,'iteration':n,'query':request['query']}
                    try:
                        conn.execute('SET TRANSACTION READ ONLY',prepare=False)
                        rows=conn.execute('select * from ai_search.search_text(%s::text,%s::extensions.vector,%s::integer,%s::jsonb,%s::real,%s::integer,%s::real,%s::real)',
                            (request['query'],None,request['limit']*2,json.dumps(request['filters']),.4,60,1.2,1.)).fetchall()
                        row['returned']=len(rows)
                    except Exception as exc:row.update(error_class=type(exc).__name__,sqlstate=getattr(exc,'sqlstate',None))
                    finally:conn.rollback()
                    result['runs'].append(row)
    (OUT/'search-errors-diagnosis.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'runs':len(result['runs']),'errors':[r for r in result['runs'] if r.get('error_class')]}))


if __name__=='__main__':run()
