"""Ways to send a message. A channel without settings is not offered (FR-NTF-008).

SMS and Telegram are adapters: they speak a plain HTTP interface and still have to be tested with the chosen provider (DP-04)."""
import asyncio
from typing import Awaitable, Callable, Dict, Optional
import httpx

from app.core.config import get_settings
from app.services.email_service import deliver_email


async def _email(address: str, subject: str, body: str) -> Optional[str]:
    await asyncio.to_thread(deliver_email, address, subject, body)
    return None


async def _sms(address: str, subject: str, body: str) -> Optional[str]:
    s = get_settings()
    async with httpx.AsyncClient(timeout=15) as http:
        r = await http.post(s.SMS_GATEWAY_URL, json={"to": address, "from": s.SMS_SENDER, "text": body}, headers={"Authorization": f"Bearer {s.SMS_GATEWAY_TOKEN}"})
        r.raise_for_status()
        return str((r.json() if "json" in r.headers.get("content-type", "") else {}).get("id") or "") or None


async def _telegram(address: str, subject: str, body: str) -> Optional[str]:
    async with httpx.AsyncClient(timeout=15) as http:
        r = await http.post(f"https://api.telegram.org/bot{get_settings().TELEGRAM_BOT_TOKEN}/sendMessage", json={"chat_id": address, "text": f"{subject}\n\n{body}"})
        r.raise_for_status()
        return str(r.json()["result"]["message_id"])


SENDERS: Dict[str, Callable[[str, str, str], Awaitable[Optional[str]]]] = {"EMAIL": _email, "SMS": _sms, "TELEGRAM": _telegram}
CONTACT = {"EMAIL": "EMAIL", "SMS": "PHONE", "TELEGRAM": "MESSAGING"}  # which tenant contact holds the address


def configured(channel: str) -> bool:
    s = get_settings()
    return {"INAPP": True, "EMAIL": True, "SMS": bool(s.SMS_GATEWAY_URL), "TELEGRAM": bool(s.TELEGRAM_BOT_TOKEN)}[channel]
