"""Guarded SQL Query - a read-only SQL tool for Langflow agents (Langflow 1.13.x).

Why a custom tool instead of the built-in "SQL Database" component:
  * The built-in component executes whatever SQL the LLM writes. Database-side settings such as
    read-only mode or statement_timeout can be switched off by the caller with a plain `SET`.
  * Its SSRF guard blocks loopback hosts by default, so it cannot reach a local PostgreSQL.

Defense in depth (three layers):
  1. Tool-side validation (this file): exactly one SELECT / WITH...SELECT statement; keywords and
     system functions are checked only AFTER string literals are masked, so text values such as
     'Delete account' are never blocked. Anything ambiguous is rejected (fail closed).
  2. Tool-controlled execution: the connection itself is opened read-only with a statement timeout
     set at connection start-up. The LLM cannot change them because `SET` never passes layer 1.
  3. Database: the connecting role only has SELECT on support_requests (see db/init).

The tool never raises. It always returns a JSON message:
  {"status": "ok" | "empty" | "rejected" | "error", ...}
so the agent can reason about every outcome and the Langflow trace shows a readable Tool Output.

This file is self-contained on purpose: paste it into a Langflow "Custom Component".
"""

from __future__ import annotations

import json
import re
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import IntInput, MultilineInput, Output, SecretStrInput
from lfx.schema.message import Message

# --------------------------------------------------------------------------------------------
# Layer 1 - query validation
# --------------------------------------------------------------------------------------------

MAX_QUERY_CHARS = 4000
ALLOWED_FIRST_KEYWORDS = frozenset({"select", "with"})

# Checked as whole words, outside string literals.
FORBIDDEN_KEYWORDS = frozenset(
    {
        # data / schema modification
        "insert", "update", "delete", "merge", "upsert", "truncate",
        "drop", "alter", "create", "comment", "refresh", "reindex", "cluster", "vacuum", "analyze",
        "into",  # SELECT ... INTO creates a table
        # privileges, session and transaction control
        "grant", "revoke", "set", "reset", "discard",
        "begin", "start", "commit", "rollback", "savepoint", "release", "transaction",
        # procedural / dynamic execution
        "do", "call", "execute", "exec", "prepare", "deallocate",
        # file / server side effects and locking
        "copy", "import", "load", "lock", "share", "nowait", "listen", "notify", "unlisten", "checkpoint",
    }
)

# System functions and catalogs: pg_* (pg_sleep, pg_read_file, pg_catalog...), large objects,
# dblink, set_config, *_to_xml (can execute a nested query string), information_schema.
FORBIDDEN_IDENTIFIERS = re.compile(
    r"\b(pg_\w+|lo_\w+|dblink\w*|set_config|\w+_to_xml\w*|information_schema)\b",
    re.IGNORECASE,
)


def _mask_string_literals(sql: str) -> str:
    """Replace every single-quoted literal with '' so its content is never inspected.

    Handles the SQL-standard escape '' inside a literal. Raises ValueError on an unterminated
    literal. Backslash escapes (E'...') are deliberately not interpreted: a query that relies on
    them is cut differently and ends up rejected (fail closed), never accepted by mistake.
    """
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        if sql[i] != "'":
            out.append(sql[i])
            i += 1
            continue
        j = i + 1
        while True:
            if j >= n:
                msg = "unterminated string literal"
                raise ValueError(msg)
            if sql[j] == "'":
                if j + 1 < n and sql[j + 1] == "'":  # escaped quote ''
                    j += 2
                    continue
                break
            j += 1
        out.append("''")
        i = j + 1
    return "".join(out)


def validate_select_query(sql: str) -> tuple[bool, str, str]:
    """Return (is_valid, rejection_reason, query_to_execute)."""
    if not sql or not sql.strip():
        return False, "empty query", ""
    if len(sql) > MAX_QUERY_CHARS:
        return False, f"query longer than {MAX_QUERY_CHARS} characters", ""

    query = sql.strip()
    try:
        masked = _mask_string_literals(query)
    except ValueError as exc:
        return False, str(exc), ""

    if '"' in masked:
        return False, "double-quoted identifiers are not allowed", ""
    if "$" in masked:
        return False, "dollar-quoting and positional parameters are not allowed", ""
    if "--" in masked or "/*" in masked:
        return False, "SQL comments are not allowed", ""

    # A single optional trailing semicolon is tolerated; any other semicolon means 2+ statements.
    if masked.endswith(";"):
        masked = masked[:-1].rstrip()
        query = query[:-1].rstrip()
    if ";" in masked:
        return False, "only a single statement is allowed", ""

    first = re.match(r"\s*([A-Za-z_]\w*)", masked)
    if not first or first.group(1).lower() not in ALLOWED_FIRST_KEYWORDS:
        return False, "only SELECT queries (optionally starting with WITH) are allowed", ""

    words = {w.lower() for w in re.findall(r"[A-Za-z_]\w*", masked)}
    bad = sorted(words & FORBIDDEN_KEYWORDS)
    if bad:
        return False, "forbidden keyword(s): " + ", ".join(b.upper() for b in bad), ""

    hit = FORBIDDEN_IDENTIFIERS.search(masked)
    if hit:
        return False, f"forbidden function or catalog: {hit.group(0)}", ""

    return True, "", query


# --------------------------------------------------------------------------------------------
# Layer 2 - tool-controlled execution
# --------------------------------------------------------------------------------------------

def _first_line(text: str) -> str:
    return (text or "").strip().splitlines()[0] if (text or "").strip() else ""


def run_guarded_query(database_url: str, sql: str, max_rows: int = 50, timeout_ms: int = 5000) -> dict[str, Any]:
    """Validate and execute a query. Never raises; always returns a JSON-serializable dict."""
    ok, reason, query = validate_select_query(sql)
    if not ok:
        return {
            "status": "rejected",
            "reason": reason,
            "message": "The SQL guard rejected this query. Send exactly one read-only SELECT on "
            "support_requests, without comments, semicolons inside the query, or system functions.",
        }

    if not database_url or not database_url.startswith(("postgresql://", "postgres://")):
        return {
            "status": "error",
            "error_type": "configuration_error",
            "message": "The database connection is not configured (a PostgreSQL URL is required).",
        }

    try:
        import psycopg2
        import psycopg2.errors
    except ImportError:
        return {
            "status": "error",
            "error_type": "configuration_error",
            "message": "The PostgreSQL driver (psycopg2) is not installed in the Langflow environment.",
        }

    conn = None
    try:
        conn = psycopg2.connect(
            database_url,
            connect_timeout=5,
            application_name="langflow-guarded-sql",
            # Set by the tool at connection start-up - not changeable by the LLM's query.
            options=f"-c default_transaction_read_only=on -c statement_timeout={int(timeout_ms)}",
        )
        conn.set_session(readonly=True, autocommit=False)
        with conn.cursor() as cur:
            cur.execute(query)  # no parameters -> psycopg2 does not interpret '%' (LIKE '%x%' is safe)
            columns = [d.name for d in cur.description or []]
            rows = cur.fetchmany(max_rows + 1)
        conn.rollback()
    except psycopg2.errors.QueryCanceled:
        return {
            "status": "error",
            "error_type": "timeout",
            "message": f"The query exceeded the {int(timeout_ms)} ms time limit. Simplify or narrow it.",
        }
    except (psycopg2.errors.InsufficientPrivilege, psycopg2.errors.ReadOnlySqlTransaction) as exc:
        return {
            "status": "error",
            "error_type": "permission_denied",
            "message": "The database denied this operation: " + _first_line(exc.pgerror or str(exc)),
        }
    except psycopg2.OperationalError as exc:
        return {
            "status": "error",
            "error_type": "connection_error",
            "message": "The support database is unavailable right now. " + _first_line(str(exc)),
        }
    except psycopg2.Error as exc:
        return {
            "status": "error",
            "error_type": "query_error",
            "message": "The query is invalid: " + _first_line(exc.pgerror or str(exc)),
        }
    finally:
        if conn is not None:
            conn.close()

    truncated = len(rows) > max_rows
    records = [dict(zip(columns, row)) for row in rows[:max_rows]]
    if not records:
        return {
            "status": "empty",
            "row_count": 0,
            "columns": columns,
            "rows": [],
            "message": "The query ran successfully but matched no rows.",
        }
    return {
        "status": "ok",
        "row_count": len(records),
        "truncated": truncated,
        "columns": columns,
        "rows": records,
    }


# --------------------------------------------------------------------------------------------
# Langflow component
# --------------------------------------------------------------------------------------------

class GuardedSQLQueryComponent(Component):
    display_name = "Guarded SQL Query"
    description = (
        "Read-only SQL lookup on the support_requests table. Send exactly ONE PostgreSQL SELECT "
        "(WITH ... SELECT is allowed). Table support_requests columns: id, customer_name, email, "
        "category, priority ('High' | 'Medium' | 'Low'), status ('Open' | 'In Progress' | 'Closed'), "
        "created_at. Returns JSON with status ok | empty | rejected | error."
    )
    icon = "database"
    name = "GuardedSQLQuery"

    inputs = [
        SecretStrInput(
            name="database_url",
            display_name="Database URL",
            info="Select the SUPPORT_DB_URL global variable (read-only database role).",
            required=True,
        ),
        MultilineInput(
            name="query",
            display_name="SQL Query",
            info="A single read-only SELECT statement on support_requests.",
            tool_mode=True,
            required=True,
        ),
        IntInput(name="max_rows", display_name="Max Rows", value=50, advanced=True),
        IntInput(name="timeout_ms", display_name="Statement Timeout (ms)", value=5000, advanced=True),
    ]

    outputs = [
        Output(display_name="Result", name="result", method="run_query"),
    ]

    def run_query(self) -> Message:
        url = self.database_url
        url = url.get_secret_value() if hasattr(url, "get_secret_value") else (url or "")
        max_rows = min(max(int(self.max_rows or 50), 1), 200)
        timeout_ms = min(max(int(self.timeout_ms or 5000), 100), 30000)

        payload = run_guarded_query(url, self.query or "", max_rows=max_rows, timeout_ms=timeout_ms)
        self.status = payload
        return Message(text=json.dumps(payload, default=str, ensure_ascii=False))
