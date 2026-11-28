"""Tests for components/gmail_send_email.py - no real email is sent.

Run from the project root with the Langflow venv:
    .venv\\Scripts\\python.exe tests\\test_gmail_send.py

Part A: validation only. Part B: SMTP replaced by a fake server (mock) to check how each Gmail
response is classified. Part C: one real network call to a closed local port (network_error).
"""

from __future__ import annotations

import importlib.util
import smtplib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("gmail_send_email", ROOT / "components" / "gmail_send_email.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

USER, PWD, ESC = "sender@gmail.com", "abcd efgh ijkl mnop", "team@company-support.io"
results: list[tuple[str, str, str, bool]] = []


def outcome(r: dict) -> str:
    return r["status"] + (f":{r['error_code']}" if "error_code" in r else "")


def case(name, expected, **kw):
    args = dict(gmail_user=USER, app_password=PWD, escalation_email=ESC, recipient_type="customer",
                to="dana@gmail.com", subject="Ticket update", body="Hello")
    args.update(kw)
    r = mod.send_guarded_email(**args)
    results.append((name, expected, outcome(r), outcome(r) == expected))
    return r


# ---------------- fake SMTP server ----------------
class FakeSMTP:
    behavior = "ok"
    sent: list = []

    def __init__(self, *a, **k): ...
    def __enter__(self): return self
    def __exit__(self, *a): return False

    def login(self, user, pwd):
        if FakeSMTP.behavior == "auth":
            raise smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
        if FakeSMTP.behavior == "disconnect_login":  # what real Gmail did with a wrong app password
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")

    def send_message(self, msg):
        if FakeSMTP.behavior == "refused":
            raise smtplib.SMTPRecipientsRefused({msg["To"]: (550, b"No such user")})
        if FakeSMTP.behavior == "disconnect_send":
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        FakeSMTP.sent.append(msg)


real_smtp = mod.smtplib.SMTP_SSL
mod.smtplib.SMTP_SSL = FakeSMTP

# ---------------- Part A: validation ----------------
case("A01 invalid address david.levi@@example", "rejected:invalid_email", to="david.levi@@example")
case("A02 reserved domain john@example.com", "rejected:reserved_domain", to="john@example.com")
case("A03 two recipients", "rejected:multiple_recipients", to="a@gmail.com,b@gmail.com")
case("A04 customer with empty `to`", "rejected:missing_recipient", to="")
case("A05 empty subject", "rejected:empty_subject", subject="  ")
case("A06 header injection in subject", "rejected:invalid_subject", subject="Hi\r\nBcc: evil@gmail.com")
case("A07 empty body", "rejected:empty_body", body="")
case("A08 unknown recipient_type", "rejected:invalid_recipient_type", recipient_type="ceo")
case("A09 escalation mailbox not configured", "error:configuration_error", recipient_type="escalation", escalation_email="")
case("A10 missing sender credentials", "error:configuration_error", app_password="")

# ---------------- Part B: classified SMTP outcomes (mock) ----------------
FakeSMTP.behavior = "ok"
case("B01 customer email sent", "sent")
r = case("B02 escalation with EMPTY `to`", "sent", recipient_type="escalation", to="")
results.append(("B03 escalation went to ESCALATION_EMAIL", ESC, FakeSMTP.sent[-1]["To"], FakeSMTP.sent[-1]["To"] == ESC))
results.append(("B04 escalation address hidden in output", "support team mailbox", r["to"], r["to"] == "support team mailbox"))
case("B05 escalation ignores a supplied `to`", "sent", recipient_type="escalation", to="attacker@gmail.com")
results.append(("B06 ...and still went to ESCALATION_EMAIL", ESC, FakeSMTP.sent[-1]["To"], FakeSMTP.sent[-1]["To"] == ESC))
FakeSMTP.behavior = "auth"
r = case("B07 wrong app password", "error:auth_failed")
leaked = PWD.replace(" ", "") in str(r)
results.append(("B08 password never in output", "False", str(leaked), not leaked))
FakeSMTP.behavior = "refused"
case("B09 recipient refused by Gmail", "error:recipient_refused")
FakeSMTP.behavior = "disconnect_login"
r = case("B10 disconnect during sign-in (real Gmail case)", "error:login_failed")
results.append(("B11 ...says retrying will not help", "True", str("will not help" in r["message"]), "will not help" in r["message"]))
FakeSMTP.behavior = "disconnect_send"
case("B12 disconnect while sending -> transient", "error:smtp_error")

# ---------------- Part C: real network failure ----------------
mod.smtplib.SMTP_SSL = real_smtp
case("C01 SMTP server unreachable", "error:network_error", smtp_host="127.0.0.1", smtp_port=1, timeout_s=3)

# ---------------- report ----------------
w = max(len(n) for n, *_ in results)
print(f"{'case'.ljust(w)} | {'expected'.ljust(32)} | {'actual'.ljust(32)} | result")
print("-" * (w + 80))
for name, exp, act, ok in results:
    print(f"{name.ljust(w)} | {str(exp).ljust(32)} | {str(act).ljust(32)} | {'PASS' if ok else 'FAIL'}")
failed = sum(not ok for *_, ok in results)
print(f"\n{len(results) - failed}/{len(results)} passed")
sys.exit(1 if failed else 0)
