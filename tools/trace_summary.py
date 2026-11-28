"""Readable summary of Langflow traces (read-only), for debugging and for preparing the demo.

Reads the `trace` and `span` tables of Langflow's internal SQLite DB and prints, per run:
the user input, total latency/tokens, and a tree of the meaningful steps only - agents,
agents-as-tools, tools and LLM calls - with each tool's Input and Output.

Notes:
  * "Chain" wrapper spans are hidden (their children are shown one level up).
  * In Langflow 1.13 nested agent runs are also recorded a second time directly under the outer
    agent; such duplicate spans (same name, start time and latency) are shown once.
    The trace's total_tokens may therefore over-count nested agents.

Usage (from the project root):
    .venv\\Scripts\\python.exe tools\\trace_summary.py --last 7
    .venv\\Scripts\\python.exe tools\\trace_summary.py --trace 2d56a038 --full
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parents[1] / ".venv" / "Lib" / "site-packages" / "langflow" / "langflow.db"
HIDDEN = {"Chain"}


def _load(value):
    if value is None:
        return None
    try:
        return json.loads(value) if isinstance(value, str) else value
    except json.JSONDecodeError:
        return value


_LC_CONTENT = re.compile(r"^content=(['\"])(.*)\1 name=", re.DOTALL)


def _unwrap(obj):
    """Return the most readable part of a span input/output."""
    obj = _load(obj)
    if isinstance(obj, dict):
        if "input_value" in obj:
            return _unwrap(obj["input_value"])
        if len(obj) == 1:  # e.g. {"final_answer": {...message...}}
            inner = next(iter(obj.values()))
            if isinstance(inner, dict) and isinstance(inner.get("data"), dict) and "text" in inner["data"]:
                return inner["data"]["text"]
        for key in ("query", "input", "input_str", "output", "text"):
            if key in obj and len(obj) <= 3:
                return _unwrap(obj[key])
    if isinstance(obj, str):
        m = _LC_CONTENT.match(obj)  # LangChain ToolMessage repr -> its content
        if m:
            return m.group(2).replace("\\'", "'")
    return obj


def _fmt(obj, width: int | None) -> str:
    obj = _unwrap(obj)
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    text = text.replace("\n", "\\n")
    return text if width is None or len(text) <= width else text[:width] + " ..."


def summarize(con: sqlite3.Connection, trace_row, width: int | None) -> None:
    tid, name, start, latency, tokens = trace_row
    spans = con.execute(
        "SELECT id, parent_span_id, name, span_type, latency_ms, start_time, inputs, outputs, error "
        "FROM span WHERE trace_id=? ORDER BY start_time",
        (tid,),
    ).fetchall()
    ids = {s[0] for s in spans}
    children: dict = {}
    for s in spans:
        children.setdefault(s[1] if s[1] in ids else None, []).append(s)

    first_input = ""
    for s in spans:
        if s[2] == "Chat Input":
            first_input = _fmt(s[6], 120)
            break
    print("=" * 100)
    print(f"[{str(start)[11:19]} UTC] {first_input}   | {tokens} tokens (may double-count nested agents) | {latency / 1000:.2f}s")
    print(f"trace {tid}")

    # Spans already shown inside an agent-as-tool, as (name, latency) - used to hide the
    # duplicate copies Langflow records again directly under the outer agent.
    shown_in_tool: list[tuple[str, int]] = []

    def is_duplicate(name: str, lat: int) -> bool:
        return any(n == name and abs(l - lat) <= 3 for n, l in shown_in_tool)

    def walk(parent, depth, inside_tool):
        for s in children.get(parent, []):
            sid, _, sname, stype, lat, st, inp, out, err = s
            if sname in HIDDEN:
                walk(sid, depth, inside_tool)
                continue
            if lat == 0:
                continue  # components only built as tools (not executed in this run)
            if not inside_tool and is_duplicate(sname, lat):
                continue
            if inside_tool:
                shown_in_tool.append((sname, lat))
            pad = "  " * depth
            print(f"{pad}- {sname} [{stype}] {lat} ms" + (f"  ERROR: {err}" if err else ""))
            if stype == "tool" or sname == "Final Answer Extractor":
                print(f"{pad}    input : {_fmt(inp, width)}")
                print(f"{pad}    output: {_fmt(out, width)}")
            walk(sid, depth + 1, inside_tool or stype == "tool")

    walk(None, 1, False)


def main() -> int:
    ap = argparse.ArgumentParser(description="Summarize Langflow traces (read-only).")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--last", type=int, default=1, help="number of most recent runs")
    ap.add_argument("--trace", help="trace id prefix (dashes optional)")
    ap.add_argument("--full", action="store_true", help="do not truncate inputs/outputs")
    ap.add_argument("--width", type=int, default=400)
    args = ap.parse_args()

    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    sql = "SELECT id, name, start_time, total_latency_ms, total_tokens FROM trace"
    if args.trace:
        rows = con.execute(sql + " WHERE replace(id,'-','') LIKE ? ORDER BY start_time",
                           (args.trace.replace("-", "") + "%",)).fetchall()
    else:
        rows = con.execute(sql + " ORDER BY start_time DESC LIMIT ?", (args.last,)).fetchall()[::-1]
    if not rows:
        print("no matching traces")
        return 1
    for row in rows:
        summarize(con, row, None if args.full else args.width)
    return 0


if __name__ == "__main__":
    sys.exit(main())
