"""Online payment by provider adapter (DP-02).

The browser of the payer proves nothing: a payment is recorded only when the provider's own message arrives, is signed, and matches."""
import hashlib
import hmac
import json
import logging
import uuid
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Protocol, Sequence, Tuple
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import bad_request, conflict, unprocessable
from app.models.base import as_utc, utc_now
from app.models.billing import OPEN_INVOICE, Invoice
from app.models.portal import OnlinePayment, OnlinePaymentEvent, PortalAccount
from app.models.property import Property
from app.services import payment_service as ps
from app.services.approval_service import notify_roles
from app.services.common import audit
from app.services.options import option

logger = logging.getLogger("app.online")
LIFE = timedelta(hours=24)


class Provider(Protocol):
    name: str

    async def checkout(self, o: OnlinePayment) -> Tuple[Optional[str], str]:
        """Returns (reference of the provider, address of its payment page)."""


class Sandbox:
    """Simulator for tests and demonstrations. Refused in production by the configuration check."""
    name = "SANDBOX"

    async def checkout(self, o: OnlinePayment) -> Tuple[Optional[str], str]:
        return f"SB-{o.id.hex[:12]}", f"/portal/pay/{o.id}"


class Hosted:
    """A provider with its own payment page: POST {reference, amount, currency, return_url} -> {id, url}.
    Field names must be adapted and tested with the chosen provider."""
    name = "HOSTED"

    async def checkout(self, o: OnlinePayment) -> Tuple[Optional[str], str]:
        s = get_settings()
        async with httpx.AsyncClient(timeout=15) as http:
            r = await http.post(s.ONLINE_PAYMENT_URL, headers={"Authorization": f"Bearer {s.ONLINE_PAYMENT_KEY}", "Idempotency-Key": o.id.hex},
                                json={"reference": str(o.id), "amount": str(o.amount), "currency": o.currency, "return_url": f"{s.PUBLIC_APP_URL}/portal/pay/{o.id}"})
            r.raise_for_status()
            found = r.json()
        if not str(found["url"]).startswith("https://"):
            raise ValueError("The provider returned an address that is not https")
        return str(found["id"]), str(found["url"])


def provider() -> Optional[Provider]:
    return {"SANDBOX": Sandbox(), "HOSTED": Hosted()}.get(get_settings().ONLINE_PAYMENT_PROVIDER)  # type: ignore[return-value]


def secret() -> bytes:
    s = get_settings()
    return (s.ONLINE_PAYMENT_WEBHOOK_SECRET or f"sandbox:{s.JWT_SECRET_KEY}").encode()


def sign(body: bytes) -> str:
    return hmac.new(secret(), body, hashlib.sha256).hexdigest()


async def begin(db: AsyncSession, account: PortalAccount, invoice_ids: Sequence[uuid.UUID]) -> OnlinePayment:
    """Pay chosen invoices in full. Asking again for the same invoices returns the attempt that is still open."""
    p = provider()
    if p is None:
        raise conflict("ONLINE_PAYMENT_OFF", "Online payment is not available. Please pay at the office or by bank transfer.", "មិនទាន់អាចបង់តាមអនឡាញបានទេ។ សូមបង់នៅការិយាល័យ ឬតាមធនាគារ។")
    # The account row is the lock: a double click cannot open two attempts.
    await db.execute(select(PortalAccount.id).where(PortalAccount.id == account.id).with_for_update())
    rows = list((await db.execute(select(Invoice).where(Invoice.id.in_(set(invoice_ids)), Invoice.tenant_id == account.tenant_id, Invoice.status.in_(OPEN_INVOICE), Invoice.outstanding > 0).order_by(Invoice.due_date))).scalars())
    if not rows or len(rows) != len(set(invoice_ids)):
        raise unprocessable("INVALID_INVOICE", "Choose invoices that are still open", "សូមជ្រើសរើសវិក្កយបត្រដែលមិនទាន់បង់")
    if len({i.currency for i in rows}) > 1 or len({i.property_id for i in rows}) > 1:
        raise unprocessable("ONE_CURRENCY", "Pay invoices of one property and one currency together", "សូមបង់វិក្កយបត្រនៃអចលនទ្រព្យ និងរូបិយប័ណ្ណតែមួយក្នុងពេលតែមួយ")
    parts = [{"invoice_id": str(i.id), "invoice_no": i.invoice_no, "amount": str(i.outstanding)} for i in rows]
    ids = {i.id for i in rows}
    for old in (await db.execute(select(OnlinePayment).where(OnlinePayment.tenant_id == account.tenant_id, OnlinePayment.status == "PENDING", OnlinePayment.created_at > utc_now() - LIFE))).scalars().all():
        if old.checkout_url and old.invoices == parts and old.account_id == account.id:
            return old
        if ids & {uuid.UUID(x["invoice_id"]) for x in old.invoices}:
            old.status, old.note = "EXPIRED", "Replaced by a newer attempt"
    o = OnlinePayment(id=uuid.uuid4(), company_id=rows[0].company_id, property_id=rows[0].property_id, tenant_id=account.tenant_id, account_id=account.id, provider=p.name, currency=rows[0].currency, amount=sum((i.outstanding for i in rows), Decimal("0")), invoices=parts, status="PENDING")
    db.add(o)
    await db.commit()
    try:
        ref, url = await p.checkout(o)
    except Exception as exc:
        logger.error("Payment provider: %s", type(exc).__name__)
        o.status, o.note = "FAILED", f"The provider did not answer ({type(exc).__name__})"
        await db.commit()
        raise conflict("PROVIDER_UNAVAILABLE", "The payment provider does not answer. Nothing was paid. Please try again later.", "សេវាបង់ប្រាក់មិនឆ្លើយតប។ មិនមានប្រាក់ត្រូវបានបង់ទេ។ សូមព្យាយាមម្តងទៀតពេលក្រោយ។")
    o.provider_ref, o.checkout_url = ref, url
    await audit(db, None, "online_payment.started", "OnlinePayment", o.id, new={"amount": o.amount, "currency": o.currency, "invoices": [x["invoice_no"] for x in parts], "portal_account": str(account.id)})
    await db.commit()
    return o


def read_message(body: bytes, signature: str) -> Dict[str, Any]:
    if len(body) > 20_000 or not hmac.compare_digest(sign(body), (signature or "").strip().lower()):
        raise bad_request("INVALID_SIGNATURE", "The signature is not valid")
    try:
        m = json.loads(body)
        return {"event_id": str(m["event_id"])[:120], "reference": uuid.UUID(str(m["reference"])), "status": str(m["status"]).upper(), "amount": Decimal(str(m["amount"])), "currency": str(m["currency"]).upper(), "transaction": str(m.get("transaction") or m["event_id"])[:100]}
    except (ValueError, KeyError, TypeError, InvalidOperation):
        raise bad_request("INVALID_MESSAGE", "The message cannot be read")


async def receive(db: AsyncSession, m: Dict[str, Any]) -> str:
    """Handle one message of the provider. Repeating it changes nothing. Commits."""
    p = provider()
    name = p.name if p else "NONE"
    o = (await db.execute(select(OnlinePayment).where(OnlinePayment.id == m["reference"]).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if (await db.execute(select(OnlinePaymentEvent.id).where(OnlinePaymentEvent.provider == name, OnlinePaymentEvent.event_id == m["event_id"]))).first():
        return "REPEATED"
    seen = {**{k: str(v) for k, v in m.items()}}
    if o is None or o.provider != name:
        db.add(OnlinePaymentEvent(provider=name, event_id=m["event_id"], outcome="UNKNOWN", payload=seen))
        await notify_roles(db, ["ACCT"], "The payment provider reported an unknown payment", f"{m['amount']} {m['currency']}, {m['transaction']}", "/payments?tab=online", "ERROR")
        await db.commit()
        return "UNKNOWN"
    if m["status"] != "PAID":
        if o.status == "PENDING" and m["status"] in ("FAILED", "CANCELLED", "EXPIRED"):
            o.status, o.note = "FAILED", m["status"]
        outcome = o.status
    elif o.status in ("PAID", "REVIEW"):
        outcome = "SECOND_PAYMENT"
        o.status, o.note = "REVIEW", f"The provider reported a second payment: {m['transaction']}"
    elif m["amount"] != o.amount or m["currency"] != o.currency:
        outcome = "REVIEW"
        o.status, o.note = "REVIEW", f"The provider reported {m['amount']} {m['currency']} instead of {o.amount} {o.currency}"
    else:
        outcome = await _book(db, o, m["transaction"])
    db.add(OnlinePaymentEvent(provider=name, event_id=m["event_id"], online_payment_id=o.id, outcome=outcome, payload=seen))
    if o.status == "REVIEW":
        await notify_roles(db, ["ACCT"], "An online payment needs a check", f"{o.amount} {o.currency}: {o.note}", "/payments?tab=online", "ERROR")
    await audit(db, None, f"online_payment.{outcome.lower()}", "OnlinePayment", o.id, new={"amount": m["amount"], "currency": m["currency"], "transaction": m["transaction"], "payment_id": o.payment_id})
    await db.commit()
    return outcome


async def _book(db: AsyncSession, o: OnlinePayment, transaction: str) -> str:
    """Record the payment. An invoice paid in the meantime takes less; the rest becomes a credit of the tenant."""
    try:
        async with db.begin_nested():
            still = {i.id: i.outstanding for i in await ps.open_invoices(db, o.tenant_id, Invoice.company_id == o.company_id, o.currency, lock=True)}
            chosen: List[Tuple[uuid.UUID, Decimal]] = [(uuid.UUID(x["invoice_id"]), min(Decimal(x["amount"]), still.get(uuid.UUID(x["invoice_id"]), Decimal("0")))) for x in o.invoices]
            bank = await option(db, "online_payment_bank_account")
            p, _ = await ps.record(db, None, prop=await db.get(Property, o.property_id), tenant_id=o.tenant_id, payment_date=date.today(), method="E_PAYMENT", tendered=o.amount, tendered_currency=o.currency, currency=o.currency,
                                   reference=transaction, key=f"online:{o.id}", bank_account_id=uuid.UUID(bank) if bank else None, chosen=[(i, x) for i, x in chosen if x > 0], notes="Paid online")
    except Exception as exc:  # the money has arrived: keep it visible for the accountant instead of losing the message
        logger.exception("Online payment %s could not be recorded", o.id)
        o.status, o.note = "REVIEW", f"Paid, but not recorded: {getattr(exc, 'message', type(exc).__name__)}"[:500]
        return "REVIEW"
    o.status, o.payment_id, o.settled_at, o.note = "PAID", p.id, utc_now(), None
    return "PAID"


async def expire(db: AsyncSession) -> int:
    """A late message of the provider is still accepted; only the page stops waiting."""
    rows = [o for o in (await db.execute(select(OnlinePayment).where(OnlinePayment.status == "PENDING").with_for_update(skip_locked=True))).scalars() if as_utc(o.created_at) < utc_now() - LIFE]
    for o in rows:
        o.status, o.note = "EXPIRED", "Not paid within 24 hours"
    await db.commit()
    return len(rows)
