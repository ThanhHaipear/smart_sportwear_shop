"""Verify migration V6 (recommendation_requests.ranking_mode) on a disposable PostgreSQL, or check a live schema.

Plan: docs/recommendation-priority-stock-plan.md step 3. Two modes:

1. Rehearsal (default) on a LOCAL scratch server, e.g. `docker run postgres:17`:
       python scripts/verify_migration_v6.py --admin-url postgresql://postgres:pw@127.0.0.1:55432/postgres
   - clean:   fresh database, V1 -> V6, column and constraint exist.
   - upgrade: fresh database at V5 with requests written by the CURRENT app statement; shows the NEW statement
              fails on V5 (why V6 must run first); applies V6 twice; old rows become NORMAL and nothing else
              changes; the runtime role writes PRIORITY rows; the OLD statement still works on V6 (app rollback
              needs no schema rollback); the constraint rejects unknown modes; runs the permission probe.
   Refuses any host other than localhost so it can never touch Supabase. Writes a JSON evidence file.

2. Read-only check of a live schema (what the assigned person runs on Supabase before/after V6):
       python scripts/verify_migration_v6.py --check-only "<migration or runtime role DSN>"
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg

from verify_migration_v3 import (LOCAL_HOSTS, MIGRATIONS, ROOT, SERVICE, apply, check, enable_runtime_login,
                                 fresh_database, table_counts)

V1_TO_V5 = [MIGRATIONS / name for name in (
    "V1__create_recommendation_schema.sql", "V2__backfill_legacy_recommendation.sql",
    "V3__extend_evaluation_runs.sql", "V4__recommendation_retention.sql", "V5__prevent_account_relink.sql")]
V6 = MIGRATIONS / "V6__recommendation_ranking_mode.sql"
CONSTRAINT = "chk_recommendation_requests_ranking_mode"
# app/repository.py PostgresRepository.record_response before V6, and the statement step 4 adds.
OLD_APP_INSERT = ("insert into recommendation_requests(id,model_version,user_ref,context_type,source_product_ids,"
                  "latency_ms) values(%s,%s,%s,%s,%s,%s)")
NEW_APP_INSERT = ("insert into recommendation_requests(id,model_version,user_ref,context_type,source_product_ids,"
                  "latency_ms,ranking_mode) values(%s,%s,%s,%s,%s,%s,%s)")


def schema_state(connection: psycopg.Connection) -> dict:
    column = connection.execute(
        "select data_type, character_maximum_length, is_nullable, column_default from information_schema.columns "
        "where table_schema='recommendation' and table_name='recommendation_requests' and column_name='ranking_mode'"
    ).fetchone()
    constraint = connection.execute(
        "select 1 from pg_constraint c join pg_class t on t.oid=c.conrelid join pg_namespace n on n.oid=t.relnamespace "
        "where n.nspname='recommendation' and t.relname='recommendation_requests' and c.conname=%s",
        (CONSTRAINT,)).fetchone()
    shape_ok = column is not None and column[0] == "character varying" and column[1] == 20 and column[2] == "NO" \
        and "'NORMAL'" in (column[3] or "")
    return {"column": list(column) if column else None, "constraint": constraint is not None,
            "v6Applied": shape_ok and constraint is not None}


def check_only(url: str) -> int:
    with psycopg.connect(url) as connection:
        connection.read_only = True
        state = schema_state(connection)
    print(json.dumps(state, indent=2))
    return 0 if state["v6Applied"] else 1


def request_rows(url: str) -> list[list]:
    with psycopg.connect(url) as connection:
        return [[str(value) for value in row] for row in connection.execute(
            "select id,model_version,user_ref,context_type,source_product_ids,latency_ms,served_at "
            "from recommendation.recommendation_requests order by id").fetchall()]


def counts(url: str) -> dict:
    with psycopg.connect(url) as connection:
        extra = {table: connection.execute(f"select count(*) from recommendation.{table}").fetchone()[0]
                 for table in ("recommendation_requests", "recommendation_items")}
    return table_counts(url) | extra


def insert(runtime: str, statement: str, *mode: str) -> None:
    with psycopg.connect(runtime) as connection:
        request_id = uuid4()
        connection.execute(statement, (request_id, "association-a", None, "FREQUENTLY_BOUGHT_TOGETHER",
                                       [uuid4()], 3, *mode))
        connection.execute("insert into recommendation_items(request_id,rank,product_id,score,reason_code) "
                           "values(%s,1,%s,0.5,'ASSOCIATION_RULE')", (request_id, uuid4()))


def attempt(runtime: str, statement: str, *mode: str) -> str | None:
    try:
        insert(runtime, statement, *mode)
        return None
    except psycopg.Error as error:
        return type(error).__name__


def clean_install(admin_url: str, results: list) -> None:
    url = fresh_database(admin_url, "rec_v6_clean")
    apply(url, *V1_TO_V5, V6)
    with psycopg.connect(url) as connection:
        state = schema_state(connection)
    check(results, "clean: V1->V6 creates ranking_mode varchar(20) not null default 'NORMAL' and the constraint",
          state["v6Applied"], state)


def upgrade(admin_url: str, results: list) -> None:
    url = fresh_database(admin_url, "rec_v6_upgrade")
    apply(url, *V1_TO_V5)
    runtime = enable_runtime_login(url, "rec_v6_upgrade")
    for _ in range(2):
        insert(runtime, OLD_APP_INSERT)
    before_rows, before_counts = request_rows(url), counts(url)

    failure = attempt(runtime, NEW_APP_INSERT, "PRIORITY")
    check(results, "upgrade: NEW app statement fails on V5 schema (apply V6 before deploying step 4)",
          failure is not None, failure)

    apply(url, V6)
    apply(url, V6)  # idempotent: a retried deployment must not fail or change data
    with psycopg.connect(url) as connection:
        state = schema_state(connection)
        modes = dict(connection.execute("select ranking_mode, count(*) from recommendation.recommendation_requests "
                                        "group by ranking_mode").fetchall())
    check(results, "upgrade: V6 applied twice, column and constraint present", state["v6Applied"], state)
    check(results, "upgrade: existing requests unchanged", request_rows(url) == before_rows, {"rows": len(before_rows)})
    check(results, "upgrade: existing requests are NORMAL", modes == {"NORMAL": 2}, modes)
    check(results, "upgrade: row counts of every table unchanged", counts(url) == before_counts, before_counts)

    failure = attempt(runtime, NEW_APP_INSERT, "PRIORITY")
    check(results, "upgrade: runtime role writes a PRIORITY request with the NEW statement", failure is None, failure)
    failure = attempt(runtime, OLD_APP_INSERT)
    check(results, "rollback: OLD app statement still writes on V6 (defaults to NORMAL)", failure is None, failure)
    failure = attempt(runtime, NEW_APP_INSERT, "BOOSTED")
    check(results, "upgrade: constraint rejects an unknown ranking_mode", failure == "CheckViolation", failure)

    probe = subprocess.run([sys.executable, str(SERVICE / "scripts" / "verify_schema_permissions.py"), runtime],
                           capture_output=True, text=True)
    check(results, "upgrade: permission probe (runtime writes own schema, cannot write public)",
          probe.returncode == 0, (probe.stdout or probe.stderr).strip())


def rehearse(admin_url: str, evidence: Path | None) -> int:
    host = urlsplit(admin_url).hostname
    if host not in LOCAL_HOSTS:
        raise SystemExit(f"refusing to run the rehearsal on {host}: use a local scratch server (--check-only is read-only)")
    with psycopg.connect(admin_url) as connection:
        server = connection.execute("show server_version").fetchone()[0]
    results: list = []
    clean_install(admin_url, results)
    upgrade(admin_url, results)
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    report = {"migration": V6.name, "postgres": server, "commit": commit,
              "ranAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "passed": all(r["passed"] for r in results), "checks": results}
    text = json.dumps(report, indent=2, default=str)
    print(text)
    if evidence:
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text(text + "\n", encoding="utf-8")
    return 0 if report["passed"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--admin-url", help="superuser DSN of a LOCAL scratch PostgreSQL (rehearsal)")
    mode.add_argument("--check-only", metavar="DSN", help="read-only V6 schema check of a live database")
    parser.add_argument("--evidence", type=Path, help="write the rehearsal report to this JSON file")
    args = parser.parse_args()
    return check_only(args.check_only) if args.check_only else rehearse(args.admin_url, args.evidence)


if __name__ == "__main__":
    sys.exit(main())
