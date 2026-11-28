"""Tests for components/final_answer_extractor.py.

Run from the project root with the Langflow venv:
    .venv\\Scripts\\python.exe tests\\test_final_answer_extractor.py

Case R01 uses the REAL polluted Orchestrator message stored by Langflow (read-only from its DB),
so the fix is verified against the exact problem observed in Stage 6.
"""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("final_answer_extractor", ROOT / "components" / "final_answer_extractor.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

DB = ROOT / ".venv" / "Lib" / "site-packages" / "langflow" / "langflow.db"
results: list[tuple[str, str, str, bool]] = []


def check(name: str, expected: str, actual: str) -> None:
    results.append((name, expected, actual, expected == actual))


def summary(reply: str) -> str:
    return f"json={'{' in reply} answers={reply.count('Answer:')} starts={reply[:12]!r}"


# Real polluted text: the latest stored AI message containing the Analysis JSON.
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
row = con.execute(
    "SELECT text FROM message WHERE sender='Machine' AND text LIKE '{%' AND text LIKE '%Answer:%' "
    "ORDER BY timestamp DESC LIMIT 1"
).fetchone()
real = row[0] if row else None

if real:
    reply, method = mod.extract_final_answer(real)
    check("R01 real polluted text, no marker -> method", "fallback_last_answer", method)
    check("R02 real polluted text, no marker -> clean", "json=False answers=1", summary(reply)[:len("json=False answers=1")])

    tail = real[real.rfind("Answer:"):]
    reply, method = mod.extract_final_answer(real.replace(tail, "FINAL_ANSWER:\n" + tail))
    check("R03 real text WITH marker -> method", "marker", method)
    check("R04 real text WITH marker -> clean", "json=False answers=1", summary(reply)[:len("json=False answers=1")])
else:
    check("R00 real polluted message found in DB", "found", "not found")

# Synthetic cases
reply, method = mod.extract_final_answer("FINAL_ANSWER:\nHello! I can look up tickets.")
check("S01 Depth 1 with marker", "marker|Hello! I can look up tickets.", f"{method}|{reply}")

reply, method = mod.extract_final_answer("Hello! How can I help?")
check("S02 Depth 1 without marker (unchanged)", "passthrough|Hello! How can I help?", f"{method}|{reply}")

reply, method = mod.extract_final_answer('{"a": 1} {"b": [2]} **Answer:** x\n**Next step:** y')
check("S03 several JSON objects, one answer", "fallback_json_stripped|**Answer:** x\n**Next step:** y", f"{method}|{reply}")

reply, method = mod.extract_final_answer("FINAL_ANSWER:   \n\n  **Answer:** done  ")
check("S04 marker with surrounding whitespace", "marker|**Answer:** done", f"{method}|{reply}")

reply, method = mod.extract_final_answer("")
check("S05 empty input -> polite fallback", "empty", method)

reply, method = mod.extract_final_answer("FINAL_ANSWER: first FINAL_ANSWER: second")
check("S06 two markers -> last wins", "marker|second", f"{method}|{reply}")

# Report
w = max(len(n) for n, *_ in results)
for name, exp, act, ok in results:
    print(f"{name.ljust(w)} | {'PASS' if ok else 'FAIL'} | expected={exp!r} actual={act!r}")
failed = sum(not ok for *_, ok in results)
print(f"\n{len(results) - failed}/{len(results)} passed")
sys.exit(1 if failed else 0)
