"""Emit a redacted startup error excerpt, never environment values."""
import json,os,re
from pathlib import Path
path=Path(__file__).resolve().parents[2]/'logs/local/catalog-service.log'
raw=path.read_bytes();text=raw.decode('utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8',errors='replace')
for key,value in os.environ.items():
    if len(value)>=6 and any(part in key for part in ('PASSWORD','TOKEN','SECRET','DATABASE_URL','DB_USERNAME','API_KEY')):
        text=text.replace(value,'[REDACTED]')
text=re.sub(r'(?:jdbc:)?postgresql://[^\s]+','[DB_URL]',text)
lines=text.splitlines()
selected=[line for line in lines[-120:] if re.search(r'ERROR|Caused by:|APPLICATION FAILED|Description:|Action:|FATAL|Exception:',line)]
print(json.dumps({'source':str(path),'startup_error_excerpt':selected[-14:]},ensure_ascii=True))
