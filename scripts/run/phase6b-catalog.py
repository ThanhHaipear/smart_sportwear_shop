"""Start Catalog with migrations/events disabled for allowlisted read traffic.

The existing pooler ignores startup read-only options; do not claim DB enforcement.
"""
import json,os,subprocess,sys
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode
ROOT=Path(__file__).resolve().parents[2]
env=dict(os.environ)
raw=env['CATALOG_DATABASE_URL'];prefix='jdbc:' if raw.startswith('jdbc:') else ''
parts=urlsplit(raw.removeprefix('jdbc:'));params=dict(parse_qsl(parts.query))
params['options']=(params.get('options','')+' -c default_transaction_read_only=on').strip()
env['CATALOG_DATABASE_URL']=prefix+urlunsplit((parts.scheme,parts.netloc,parts.path,urlencode(params),parts.fragment))
for key in ('SPRING_DATASOURCE_HIKARI_READ_ONLY','SPRING_DATASOURCE_HIKARI_CONNECTION_INIT_SQL'):env.pop(key,None)
env['CATALOG_FLYWAY_ENABLED']='false';env['CATALOG_EVENTS_ENABLED']='false'
(ROOT/'tmp/phase6b/catalog-write-guard.json').write_text(json.dumps({'server_startup_readonly_option':True,'migrations_enabled':False,'events_enabled':False}),encoding='utf-8')
args=[str(ROOT/'mvnw.cmd'),'-o','-f','pom.xml','spring-boot:run',
 '-Dspring-boot.run.arguments=--server.address=127.0.0.1 --spring.flyway.enabled=false --app.events.enabled=false --management.endpoint.health.show-details=always --management.endpoint.health.show-components=always']
raise SystemExit(subprocess.call(args,cwd=ROOT/'catalog-service',env=env))
