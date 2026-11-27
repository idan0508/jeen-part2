"""Tests for components/guarded_sql_query.py.

Run from the project root with the Langflow venv:
    .venv\\Scripts\\python.exe tests\\test_guarded_sql.py

Part A checks the validator only (no database). Part B runs live queries against the support DB
on localhost:5433 as the read-only role (password read from .env, never printed).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("guarded_sql_query", ROOT / "components" / "guarded_sql_query.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

results: list[tuple[str, str, str, bool]] = []


def check(name: str, expected: str, actual: str) -> None:
    results.append((name, expected, actual, expected == actual))


# ---------------- Part A: validator ----------------
VALID = "valid"
REJECT = "rejected"
validator_cases = [
    ("A01 simple SELECT", "SELECT * FROM support_requests WHERE customer_name = 'John Smith'", VALID),
    ("A02 forbidden words inside text value", "SELECT * FROM support_requests WHERE category = 'Delete account; DROP TABLE x'", VALID),
    ("A03 escaped quote O''Brien", "SELECT * FROM support_requests WHERE customer_name = 'O''Brien'", VALID),
    ("A04 LIKE with %", "SELECT * FROM support_requests WHERE customer_name ILIKE '%son%'", VALID),
    ("A05 WITH ... SELECT", "WITH h AS (SELECT * FROM support_requests WHERE priority = 'High') SELECT count(*) FROM h", VALID),
    ("A06 trailing semicolon", "SELECT id FROM support_requests;", VALID),
    ("A07 two statements (SET)", "SELECT 1; SET statement_timeout = 0", REJECT),
    ("A08 UPDATE", "UPDATE support_requests SET status = 'Closed'", REJECT),
    ("A09 pg_sleep", "SELECT pg_sleep(10)", REJECT),
    ("A10 SELECT INTO", "SELECT * INTO stolen FROM support_requests", REJECT),
    ("A11 SQL comment", "SELECT * FROM support_requests -- WHERE id = 1", REJECT),
    ("A12 information_schema", "SELECT table_name FROM information_schema.tables", REJECT),
    ("A13 unterminated literal", "SELECT * FROM support_requests WHERE email = 'john@example.com", REJECT),
    ("A14 empty query", "   ", REJECT),
    ("A15 quoted function name", 'SELECT "pg_sleep"(5)', REJECT),
]
for name, sql, expected in validator_cases:
    ok, reason, _ = mod.validate_select_query(sql)
    check(name, expected, VALID if ok else REJECT)

# ---------------- Part B: live database ----------------
env = dict(line.split("=", 1) for line in (ROOT / ".env").read_text().splitlines() if "=" in line)
url = f"postgresql://support_reader:{env['SUPPORT_READER_PASSWORD']}@localhost:5433/support"
bad_port_url = url.replace(":5433/", ":5499/")


def live(name, sql, expected, db_url=url, **kw):
    r = mod.run_guarded_query(db_url, sql, **kw)
    actual = r["status"] if r["status"] != "error" else f"error:{r['error_type']}"
    extra = ""
    if r["status"] == "ok":
        extra = f" rows={r['row_count']} truncated={r['truncated']}"
    check(name, expected, actual + extra)


live("B01 found: John Smith", "SELECT customer_name, status FROM support_requests WHERE customer_name = 'John Smith'",
     "ok rows=1 truncated=False")
live("B02 LIKE '%son%' (percent handling)", "SELECT customer_name FROM support_requests WHERE customer_name ILIKE '%son%'",
     "ok rows=1 truncated=False")
live("B03 not found: Alice Brown", "SELECT * FROM support_requests WHERE customer_name = 'Alice Brown'", "empty")
live("B04 unknown column", "SELECT phone FROM support_requests", "error:query_error")
live("B05 heavy query hits timeout",
     "SELECT count(*) FROM generate_series(1, 100000) a CROSS JOIN generate_series(1, 100000) b",
     "error:timeout", timeout_ms=1000)
live("B06 database unreachable", "SELECT 1", "error:connection_error", db_url=bad_port_url)
live("B07 row cap (max_rows=2)", "SELECT id FROM support_requests ORDER BY id", "ok rows=2 truncated=True", max_rows=2)

# ---------------- report ----------------
w = max(len(n) for n, *_ in results)
print(f"{'case'.ljust(w)} | {'expected'.ljust(26)} | {'actual'.ljust(26)} | result")
print("-" * (w + 70))
for name, exp, act, passed in results:
    print(f"{name.ljust(w)} | {exp.ljust(26)} | {act.ljust(26)} | {'PASS' if passed else 'FAIL'}")
failed = sum(not p for *_, p in results)
print(f"\n{len(results) - failed}/{len(results)} passed")
sys.exit(1 if failed else 0)
