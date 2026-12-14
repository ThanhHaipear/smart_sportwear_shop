"""Check exported Phase 6B evidence for configured secret values, no value output."""
import hashlib,json,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'tmp/phase6b'
paths=list(OUT.glob('*.json'))+list(OUT.glob('*.xml'))+list(OUT.glob('*.txt'))+[ROOT/'docs/retrieval-phase6b-report.json']
secrets={k:v for k,v in os.environ.items() if any(s in k.upper() for s in ('PASSWORD','SECRET','TOKEN','API_KEY','DATABASE_URL','DB_WRITE_URL')) and len(v)>=12}
matches=[]
for path in paths:
    data=path.read_text(encoding='utf-8-sig',errors='replace')
    if any(value in data for value in secrets.values()):matches.append(str(path.relative_to(ROOT)))
report={'scope':'Phase6B exported JSON/XML/text and final report, not a certification of every historical log.',
    'checked_files':len(paths),'configured_secret_values_checked':len(secrets),'files_with_secret_matches':matches,
    'status':'passed' if secrets and not matches else 'blocked_no_configured_secrets' if not secrets else 'failed',
    'outgoing_payload_policy':'Only synthetic questions and public product search constraints sent to loopback Search/Catalog. External destinations denied by process-local guard.',
    'persistent_writes':'No history/Redis or business-write tools; migrations/events/index workers off. Diagnostic SQL transactions explicitly read-only.',
    'database_option_caveat':'Startup read-only option ignored by pooler; confirmed via SHOW. No claim of service DB role/session read-only enforcement.'}
(OUT/'security-output-check.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))
if report['status']!='passed':raise SystemExit(1)
