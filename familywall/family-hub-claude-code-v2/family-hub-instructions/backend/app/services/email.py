"""Outgoing email. Backend chosen by EMAIL_BACKEND:

- ""      : not configured. Callers must check `delivery_configured()` and refuse to start a flow.
- "smtp"  : real delivery via SMTP_* settings (STARTTLS or implicit TLS). Nothing is sent unless an
            operator configures it.
- "file"  : write each message as a JSON file into EMAIL_FILE_DIR (integration/E2E testing only).
- "memory": append to OUTBOX in this process (automated tests only).

Message bodies (which contain verification codes) are never logged.
"""

import json
import logging
import os
import secrets
import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import get_settings

log = logging.getLogger(__name__)
OUTBOX: list[dict[str, str]] = []


class EmailDeliveryError(RuntimeError):
    pass


def delivery_configured() -> bool:
    s = get_settings()
    if s.email_backend == "smtp":
        return bool(s.smtp_host and s.email_from)
    return s.email_backend in ("file", "memory")


def send_email(to: str, subject: str, body: str) -> None:
    s = get_settings()
    if not delivery_configured():
        raise EmailDeliveryError("email delivery is not configured")
    if s.email_backend == "memory":
        OUTBOX.append({"to": to, "subject": subject, "body": body})
        return
    if s.email_backend == "file":
        os.makedirs(s.email_file_dir, exist_ok=True)
        path = os.path.join(s.email_file_dir, f"{secrets.token_hex(8)}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"to": to, "subject": subject, "body": body}, f, ensure_ascii=False)
        return

    msg = EmailMessage()
    msg["From"] = s.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        if s.smtp_ssl:
            server: smtplib.SMTP = smtplib.SMTP_SSL(
                s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds, context=ssl.create_default_context()
            )
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds)
        with server:
            if not s.smtp_ssl and s.smtp_starttls:
                server.starttls(context=ssl.create_default_context())
            if s.smtp_username:
                server.login(s.smtp_username, s.smtp_password)
            server.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:
        # log the failure class only: no addresses, codes or credentials
        log.warning("SMTP delivery failed: %s", type(e).__name__)
        raise EmailDeliveryError("smtp delivery failed") from None
