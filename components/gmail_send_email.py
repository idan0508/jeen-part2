"""Gmail Send Email - a guarded email tool for Langflow agents (Langflow 1.13.x).

Sends one email through Gmail SMTP (smtp.gmail.com:465, SSL) using a Gmail App Password.

Design:
  * The agent fills only: recipient_type ('customer' | 'escalation'), to, subject, body.
    All four are required=False on purpose: missing values are validated here and returned as
    a structured JSON rejection, instead of a raw framework error before this code runs.
  * Credentials and the escalation mailbox come from Global Variables and are never visible
    to the agent: GMAIL_USER, GMAIL_APP_PASSWORD, ESCALATION_EMAIL.
  * recipient_type='escalation' always sends to ESCALATION_EMAIL and ignores `to` (it may be
    empty), so the agent cannot redirect an escalation; the output does not reveal that address.
  * Validation before any network call: a single recipient, a valid address format, reserved
    test domains blocked (RFC 2606 / RFC 6761: example.com, *.test, *.invalid ...), non-empty
    subject/body with length limits, and no line breaks in the subject (header injection).
  * The tool never raises. It always returns a JSON message:
        {"status": "sent" | "rejected" | "error", ...}
    and never includes the password in any output.

This file is self-contained on purpose: paste it into a Langflow "Custom Component".
"""

from __future__ import annotations

import json
import re
import smtplib
import socket
import ssl
from email.message import EmailMessage
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import DropdownInput, IntInput, MessageTextInput, MultilineInput, Output, SecretStrInput
from lfx.schema.message import Message

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
MAX_SUBJECT_CHARS = 200
MAX_BODY_CHARS = 10000
RECIPIENT_TYPES = ("customer", "escalation")

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
RESERVED_DOMAINS = ("example.com", "example.net", "example.org")
RESERVED_TLDS = ("example", "test", "invalid", "localhost")


# --------------------------------------------------------------------------------------------
# Validation (no network)
# --------------------------------------------------------------------------------------------

def _is_reserved_domain(address: str) -> bool:
    domain = address.rsplit("@", 1)[-1].lower()
    if domain in RESERVED_DOMAINS or any(domain.endswith("." + d) for d in RESERVED_DOMAINS):
        return True
    return domain.rsplit(".", 1)[-1] in RESERVED_TLDS


def _reject(code: str, message: str) -> dict[str, Any]:
    return {"status": "rejected", "error_code": code, "message": message}


def validate_email_request(
    recipient_type: str, to: str, subject: str, body: str, escalation_email: str
) -> tuple[dict[str, Any] | None, str]:
    """Return (rejection_payload_or_None, resolved_recipient_address)."""
    rtype = (recipient_type or "").strip().lower()
    if rtype not in RECIPIENT_TYPES:
        return _reject("invalid_recipient_type", "recipient_type must be 'customer' or 'escalation'."), ""

    if rtype == "escalation":
        # `to` is intentionally ignored: escalations always go to the configured team mailbox.
        resolved = (escalation_email or "").strip()
        if not resolved or not EMAIL_RE.match(resolved):
            return {
                "status": "error",
                "error_code": "configuration_error",
                "message": "The escalation mailbox is not configured.",
            }, ""
    else:
        resolved = (to or "").strip()
        if not resolved:
            return _reject("missing_recipient", "A customer email address is required."), ""
        if re.search(r"[,;\s]", resolved):
            return _reject("multiple_recipients", "Exactly one recipient address is allowed."), ""
        if not EMAIL_RE.match(resolved):
            return _reject("invalid_email", f"'{resolved}' is not a valid email address."), ""
        if _is_reserved_domain(resolved):
            return _reject(
                "reserved_domain",
                f"'{resolved}' uses a reserved test domain and cannot receive email.",
            ), ""

    subject = subject or ""
    if not subject.strip():
        return _reject("empty_subject", "The email subject is empty."), ""
    if "\r" in subject or "\n" in subject:
        return _reject("invalid_subject", "The subject must be a single line."), ""
    if len(subject) > MAX_SUBJECT_CHARS:
        return _reject("subject_too_long", f"The subject exceeds {MAX_SUBJECT_CHARS} characters."), ""

    if not (body or "").strip():
        return _reject("empty_body", "The email body is empty."), ""
    if len(body) > MAX_BODY_CHARS:
        return _reject("body_too_long", f"The email body exceeds {MAX_BODY_CHARS} characters."), ""

    return None, resolved


# --------------------------------------------------------------------------------------------
# Sending
# --------------------------------------------------------------------------------------------

def send_guarded_email(
    gmail_user: str,
    app_password: str,
    escalation_email: str,
    recipient_type: str,
    to: str,
    subject: str,
    body: str,
    timeout_s: int = 15,
    smtp_host: str = SMTP_HOST,
    smtp_port: int = SMTP_PORT,
) -> dict[str, Any]:
    """Validate and send one email. Never raises; always returns a JSON-serializable dict."""
    rejection, recipient = validate_email_request(recipient_type, to, subject, body, escalation_email)
    if rejection:
        return rejection

    sender = (gmail_user or "").strip()
    password = (app_password or "").replace(" ", "").strip()  # Google displays app passwords in groups
    if not sender or not password:
        return {
            "status": "error",
            "error_code": "configuration_error",
            "message": "The Gmail sender credentials are not configured.",
        }

    rtype = recipient_type.strip().lower()
    shown_recipient = "support team mailbox" if rtype == "escalation" else recipient

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject.strip()
    msg.set_content(body)

    def _error(code: str, message: str) -> dict[str, Any]:
        return {"status": "error", "error_code": code, "recipient_type": rtype, "to": shown_recipient,
                "message": message}

    # Stage 1 - connect. Failures here are transient network problems.
    try:
        smtp = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=timeout_s, context=ssl.create_default_context())
    except (socket.timeout, TimeoutError):
        return _error("timeout", "The connection to Gmail timed out. This is usually temporary.")
    except OSError as exc:
        return _error("network_error", f"Could not reach the Gmail server ({type(exc).__name__}). This is usually temporary.")

    with smtp:
        # Stage 2 - sign in. Gmail may reject a wrong password with 535 OR simply drop the
        # connection; either way it is a configuration problem, and retrying will not help.
        try:
            smtp.login(sender, password)
        except smtplib.SMTPAuthenticationError:
            return _error("auth_failed", "Gmail rejected the sender credentials. Check GMAIL_USER / "
                                         "GMAIL_APP_PASSWORD - retrying will not help.")
        except (socket.timeout, TimeoutError):
            return _error("timeout", "The connection to Gmail timed out during sign-in. This is usually temporary.")
        except (smtplib.SMTPException, OSError) as exc:
            return _error("login_failed", f"Gmail refused the sign-in ({type(exc).__name__}). Check GMAIL_USER / "
                                          "GMAIL_APP_PASSWORD - retrying will not help.")

        # Stage 3 - send.
        try:
            smtp.send_message(msg)
        except smtplib.SMTPRecipientsRefused:
            return _error("recipient_refused", "Gmail refused the recipient address.")
        except (smtplib.SMTPSenderRefused, smtplib.SMTPDataError):
            return _error("send_rejected", "Gmail rejected the message.")
        except (socket.timeout, TimeoutError):
            return _error("timeout", "Gmail timed out while sending; the email may or may not have been delivered.")
        except smtplib.SMTPException as exc:
            return _error("smtp_error", f"Gmail SMTP error while sending ({type(exc).__name__}). This is usually temporary.")
        except OSError as exc:
            return _error("network_error", f"Network error while sending ({type(exc).__name__}). This is usually temporary.")

    return {
        "status": "sent",
        "recipient_type": rtype,
        "to": shown_recipient,
        "subject": subject.strip(),
        "message": "The email was sent successfully.",
    }


# --------------------------------------------------------------------------------------------
# Langflow component
# --------------------------------------------------------------------------------------------

class GmailSendEmailComponent(Component):
    display_name = "Gmail Send Email"
    description = (
        "Send ONE email through Gmail. recipient_type='customer' sends to the single address in `to`; "
        "recipient_type='escalation' sends to the internal support-team mailbox (leave `to` empty). "
        "Returns JSON with status sent | rejected | error."
    )
    icon = "mail"
    name = "GmailSendEmail"

    inputs = [
        # Operator-configured secrets (Global Variables) - never filled by the agent.
        SecretStrInput(name="gmail_user", display_name="Gmail User", info="Select GMAIL_USER.", required=True),
        SecretStrInput(
            name="gmail_app_password", display_name="Gmail App Password", info="Select GMAIL_APP_PASSWORD.",
            required=True,
        ),
        SecretStrInput(
            name="escalation_email", display_name="Escalation Email", info="Select ESCALATION_EMAIL.",
            required=True,
        ),
        # Agent-filled fields - required=False on purpose; validated in code (structured rejection).
        DropdownInput(
            name="recipient_type",
            display_name="Recipient Type",
            options=list(RECIPIENT_TYPES),
            value="customer",
            info="'customer' = send to `to`; 'escalation' = send to the support-team mailbox.",
            tool_mode=True,
            required=False,
        ),
        MessageTextInput(
            name="to",
            display_name="To",
            info="Customer email address. Required for 'customer'; leave empty for 'escalation'.",
            tool_mode=True,
            required=False,
        ),
        MessageTextInput(
            name="subject", display_name="Subject", info="Single-line subject.", tool_mode=True, required=False
        ),
        MultilineInput(name="body", display_name="Body", info="Plain-text email body.", tool_mode=True, required=False),
        IntInput(name="timeout_s", display_name="Timeout (s)", value=15, advanced=True),
    ]

    outputs = [
        Output(display_name="Result", name="result", method="send_email"),
    ]

    @staticmethod
    def _secret(value: Any) -> str:
        return value.get_secret_value() if hasattr(value, "get_secret_value") else (value or "")

    def send_email(self) -> Message:
        payload = send_guarded_email(
            gmail_user=self._secret(self.gmail_user),
            app_password=self._secret(self.gmail_app_password),
            escalation_email=self._secret(self.escalation_email),
            recipient_type=self.recipient_type or "",
            to=self.to or "",
            subject=self.subject or "",
            body=self.body or "",
            timeout_s=min(max(int(self.timeout_s or 15), 3), 60),
        )
        self.status = payload
        return Message(text=json.dumps(payload, ensure_ascii=False))
