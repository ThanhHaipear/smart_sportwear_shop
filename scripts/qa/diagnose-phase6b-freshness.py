"""Read-only product/index snapshots; no event publishing or queue consumption."""
import datetime,hashlib,json,os,sys
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode
import psycopg
from psycopg.rows import dict_row
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase6b'


def digest(rows):return hashlib.sha256(json.dumps(rows,sort_keys=True,default=str).encode()).hexdigest()


def run():
    result={'time_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'writes':0,'live_sync_delay_ms':None}
    try:
        with psycopg.connect(os.environ['SEARCH_DATABASE_URL'],connect_timeout=10,options='-c default_transaction_read_only=on',row_factory=dict_row) as conn:
            startup=conn.execute('show default_transaction_read_only').fetchone()['default_transaction_read_only']
            conn.rollback();conn.execute('SET TRANSACTION READ ONLY')
            assert conn.execute('show transaction_read_only').fetchone()['transaction_read_only']=='on'
            result['diagnostic_transaction_read_only']=True
            result['startup_readonly_option_effective']=startup=='on'
            docs=conn.execute('select product_id,status,source_version,document_hash from ai_search.search_documents order by product_id').fetchall()
            facets=conn.execute('select * from ai_search.variant_facets order by product_id,variant_id').fetchall()
            result['search']={'documents':len(docs),'active_documents':sum(d['status']=='ACTIVE' for d in docs),'variants':len(facets),'document_fingerprint':digest(docs),'variant_fingerprint':digest(facets),
                'null_color_family':sum(v['color_family'] is None for v in facets)}
            conn.rollback()
        parts=urlsplit(os.environ['CATALOG_DATABASE_URL'].removeprefix('jdbc:'))
        params=[(k,v) for k,v in parse_qsl(parts.query) if k in {'sslmode','connect_timeout'}]
        dsn=urlunsplit((parts.scheme,parts.netloc,parts.path,urlencode(params),''))
        with psycopg.connect(dsn,user=os.environ.get('CATALOG_DB_USERNAME'),password=os.environ.get('CATALOG_DB_PASSWORD'),options='-c default_transaction_read_only=on',connect_timeout=10,row_factory=dict_row) as conn:
            conn.execute('SET TRANSACTION READ ONLY')
            assert conn.execute('show transaction_read_only').fetchone()['transaction_read_only']=='on'
            products=conn.execute('select id,status,version from catalog.products order by id').fetchall()
            variants=conn.execute('select id,product_id,version,status,stock_quantity,reserved_quantity,price,size_label,color_label from catalog.product_variants order by id').fetchall()
            result['catalog']={'products':len(products),'variants':len(variants),'product_fingerprint':digest(products),'variant_fingerprint':digest(variants)}
            indexed={str(d['product_id']):d for d in docs};active=[p for p in products if p['status']=='ACTIVE']
            result['missing_active_index']=[str(p['id']) for p in active if str(p['id']) not in indexed]
            result['incorrect_inactive_index']=[str(p['id']) for p in active if str(p['id']) in indexed and indexed[str(p['id'])]['status']!='ACTIVE']
            result['product_version_mismatches']=[{'id':str(p['id']),'catalog_version':p['version'],'search_version':indexed[str(p['id'])]['source_version']} for p in active if str(p['id']) in indexed and indexed[str(p['id'])]['source_version']!=p['version']]
            conn.rollback()
        result['status']='read_only_complete'
    except Exception as exc:result['status']='blocked_'+type(exc).__name__
    result['limits']=['Version equality alone cannot prove variant freshness; quantity/price changes may be independent of product version.',
        'No writes/events generated; live synchronization delay cannot be measured from these snapshots.',
        'Read-only snapshots are diagnostics, not a transactional cross-service snapshot.',
        '80-candidate truncation is a known bounded-window behavior; this catalog cannot establish >80 live candidate behavior.']
    result['sync_mechanism']=['Catalog transactional outbox -> RabbitMQ -> Search worker -> fresh Catalog document -> version-guarded Search upsert.',
        'Catalog events disabled and Search worker not started in this read-only validation; no backlog consumed or index repaired.']
    name=sys.argv[1] if len(sys.argv)>1 else 'freshness.json'
    (OUT/name).write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))


if __name__=='__main__':run()
