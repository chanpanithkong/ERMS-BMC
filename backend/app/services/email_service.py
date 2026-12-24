"""Outgoing e-mail. Without SMTP_HOST, messages are written to OUTBOX_DIR so local use works offline."""
import asyncio
import logging
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

from app.core.config import get_settings

logger = logging.getLogger("app.email")


def _smtp_send(to: str, subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.SMTP_FROM, to, subject
    msg.set_content(body)
    with smtplib.SMTP(s.SMTP_HOST, s.SMTP_PORT, timeout=15) as smtp:
        smtp.starttls()
        if s.SMTP_USERNAME:
            smtp.login(s.SMTP_USERNAME, s.SMTP_PASSWORD)
        smtp.send_message(msg)


def deliver_email(to: str, subject: str, body: str) -> str:
    """Sends one message or raises. Returns EMAIL, or OUTBOX when no mail server is set."""
    s = get_settings()
    if s.SMTP_HOST:
        _smtp_send(to, subject, body)
        return "EMAIL"
    folder = Path(s.OUTBOX_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f") + ".txt"
    (folder / name).write_text(f"To: {to}\nSubject: {subject}\n\n{body}\n", encoding="utf-8")
    return "OUTBOX"


async def send_email(to: str, subject: str, body: str) -> str:
    """Returns EMAIL, OUTBOX or FAILED. A mail problem never breaks the calling request."""
    try:
        return await asyncio.to_thread(deliver_email, to, subject, body)
    except Exception as exc:
        logger.error("E-mail delivery failed: %s", type(exc).__name__)
        return "FAILED"
