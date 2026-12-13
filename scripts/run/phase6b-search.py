"""Search API without worker/models; caller restricts traffic to read handlers.

The existing pooler ignores startup read-only options; do not claim DB enforcement.
"""
import os,runpy
from pathlib import Path
from psycopg.conninfo import conninfo_to_dict,make_conninfo
root=Path(__file__).resolve().parents[2]
options=conninfo_to_dict(os.environ['SEARCH_DATABASE_URL'])
options['options']=(options.get('options','')+' -c default_transaction_read_only=on').strip()
os.environ['DATABASE_URL']=make_conninfo(**options)
os.environ['SEARCH_ENABLED']='true';os.environ['TEXT_EMBEDDING_PROVIDER']='disabled';os.environ['VISUAL_SEARCH_ENABLED']='false'
os.chdir(root/'services/search-service')
import sys
sys.path.insert(0,str(Path.cwd()))
runpy.run_path('run.py',run_name='__main__')
