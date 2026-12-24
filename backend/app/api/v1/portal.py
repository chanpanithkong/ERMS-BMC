"""Tenant portal: a small API of its own (Phase 6). Every query is bound to the tenant of the signed-in account; no staff right applies here.

Staff side: invitations and the list of online payments. Provider side: the signed payment message."""
import uuid
from datetime import timedelta
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Cookie, Depends, Request, Response
from pydantic import Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import _rate_limit
from app.api.v1.finance_common import Reason, labels, pdf_response, scoped
from app.api.v1.tenants import scoped_tenant
from app.core import context
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import bad_request, conflict, forbidden, not_found, too_many, unauthorized, unprocessable
from app.core.security import hash_opaque_token, hash_password, new_opaque_token, validate_password_strength, verify_password
from app.models.agreement import AgreementTenant, AgreementUnit, RentalAgreement
from app.models.base import as_utc, utc_now
from app.models.billing import OPEN_INVOICE, Invoice, Payment, Receipt, SecurityDeposit, TenantCredit
from app.models.maintenance import MaintenanceCategory, MaintenanceRequest
from app.models.messaging import MessagePreference, NotificationDelivery
from app.models.org import Company
from app.models.portal import OnlinePayment, PortalAccount, PortalToken
from app.models.property import Property
from app.models.tenant import Tenant, TenantContact
from app.models.unit import RentableUnit
from app.schemas.common import StrictModel, ok
from app.services import maintenance_service as ms
from app.services import online_payment as online
from app.services.common import audit, paginate, row
from app.services.email_service import send_email
from app.services.finance_documents import invoice_pdf, receipt_pdf
from app.services.messaging import deliver_quietly
from app.services.options import option

router = APIRouter(tags=["Tenant portal"])
COOKIE, PATH = "portal_session", "/api/v1/portal"
_DUMMY = hash_password("timing-equaliser")
LOCK_AFTER, LOCK_FOR = 5, timedelta(minutes=15)
HIDDEN = ("DRAFT",)


# ------------------------------------------------------------------------------- the signed-in tenant
class Portal:
    def __init__(self, account: PortalAccount, tenant: Tenant, session: PortalToken):
        self.account, self.tenant, self.session, self.tenant_id = account, tenant, session, tenant.id


async def switched_on(db: AsyncSession) -> None:
    if not await option(db, "portal_enabled"):
        raise not_found("Page")


async def portal_user(request: Request, portal_session: Optional[str] = Cookie(default=None), db: AsyncSession = Depends(get_db)) -> Portal:
    ended = unauthorized("ERR_SESSION_ENDED", "Your session has ended. Please sign in again.")
    if not portal_session:
        raise ended
    await switched_on(db)
    # The cookie is SameSite=Strict; the header is the second lock against requests made by other sites.
    if request.method != "GET" and request.headers.get("X-Requested-With") != "ERMS-PORTAL":
        raise forbidden("The request did not come from the portal")
    now, idle = utc_now(), timedelta(minutes=get_settings().SESSION_IDLE_MINUTES)
    found = (await db.execute(select(PortalToken, PortalAccount, Tenant).join(PortalAccount, PortalAccount.id == PortalToken.account_id).join(Tenant, Tenant.id == PortalAccount.tenant_id)
                              .where(PortalToken.token_hash == hash_opaque_token(portal_session), PortalToken.purpose == "SESSION", PortalToken.ended_at.is_(None)))).first()
    if found is None or as_utc(found[0].expires_at) <= now or as_utc(found[0].last_seen_at) + idle <= now or found[1].status != "ACTIVE":
        raise ended
    t, account, tenant = found
    if now - as_utc(t.last_seen_at) > timedelta(minutes=1):
        t.last_seen_at = now
        await db.commit()
    return Portal(account, tenant, t)


async def end_sessions(db: AsyncSession, account_id: uuid.UUID) -> None:
    await db.execute(update(PortalToken).where(PortalToken.account_id == account_id, PortalToken.ended_at.is_(None)).values(ended_at=utc_now()).execution_options(synchronize_session=False))


async def _link(db: AsyncSession, a: PortalAccount, purpose: str) -> str:
    """A one-time link; an earlier one stops working. Commits."""
    s = get_settings()
    await db.execute(update(PortalToken).where(PortalToken.account_id == a.id, PortalToken.purpose == purpose, PortalToken.ended_at.is_(None)).values(ended_at=utc_now()).execution_options(synchronize_session=False))
    raw, digest = new_opaque_token()
    life = timedelta(minutes=s.RESET_TOKEN_MINUTES) if purpose == "RESET" else timedelta(hours=s.INVITE_TOKEN_HOURS)
    db.add(PortalToken(account_id=a.id, purpose=purpose, token_hash=digest, expires_at=utc_now() + life))
    await db.commit()
    link = f"{s.PUBLIC_APP_URL}/portal/activate?token={raw}"
    if purpose == "RESET":
        return await send_email(a.email, "Set a new password / កំណត់ពាក្យសម្ងាត់ថ្មី", f"Use this link within {s.RESET_TOKEN_MINUTES} minutes:\n{link}\n\nសូមប្រើតំណនេះក្នុងរយៈពេល {s.RESET_TOKEN_MINUTES} នាទី។\n\nIf you did not ask for this, ignore this message.")
    return await send_email(a.email, "Your tenant portal / គេហទំព័រសម្រាប់អ្នកជួល", f"You can now see your invoices and send repair requests online. Set your password within {s.INVITE_TOKEN_HOURS} hours:\n{link}\n\nឥឡូវនេះអ្នកអាចមើលវិក្កយបត្រ និងផ្ញើសំណើជួសជុលតាមអនឡាញ។ សូមកំណត់ពាក្យសម្ងាត់ក្នុងរយៈពេល {s.INVITE_TOKEN_HOURS} ម៉ោងតាមតំណខាងលើ។")


class Login(StrictModel):
    email: str = Field(..., min_length=3, max_length=150)
    password: str = Field(..., min_length=1, max_length=128)


@router.post("/portal/auth/login")
async def login(payload: Login, response: Response, db: AsyncSession = Depends(get_db)):
    await switched_on(db)
    s = get_settings()
    _rate_limit(f"portal:{context.client_ip.get()}", s.LOGIN_RATE_PER_MINUTE_IP)
    a = (await db.execute(select(PortalAccount).where(PortalAccount.email == payload.email.strip().lower()).with_for_update())).scalar_one_or_none()
    now = utc_now()
    good = verify_password(payload.password, a.password_hash if a and a.password_hash else _DUMMY) and a is not None and a.password_hash is not None
    locked = a is not None and a.locked_until is not None and as_utc(a.locked_until) > now
    if not good or locked or a.status != "ACTIVE":  # one answer for every case, so an address cannot be tested
        if a and not good and not locked:
            a.failures += 1
            if a.failures >= LOCK_AFTER:
                a.failures, a.locked_until = 0, now + LOCK_FOR
                await audit(db, None, "portal.locked", "PortalAccount", a.id)
        await db.commit()
        raise unauthorized("INVALID_CREDENTIALS", "Wrong e-mail or password. After 5 wrong attempts the account waits 15 minutes.")
    a.failures, a.locked_until, a.last_login_at = 0, None, now
    raw, digest = new_opaque_token()
    life = timedelta(hours=s.SESSION_ABSOLUTE_HOURS)
    db.add(PortalToken(account_id=a.id, purpose="SESSION", token_hash=digest, expires_at=now + life, last_seen_at=now))
    await audit(db, None, "portal.login", "PortalAccount", a.id)
    await db.commit()
    response.set_cookie(COOKIE, raw, httponly=True, samesite="strict", secure=s.COOKIE_SECURE, path=PATH, max_age=int(life.total_seconds()))
    return ok({"ok": True})


@router.post("/portal/auth/logout")
async def logout(response: Response, me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    me.session.ended_at = utc_now()
    await db.commit()
    response.delete_cookie(COOKIE, path=PATH)
    return ok({"ok": True})


class Forgot(StrictModel):
    email: str = Field(..., min_length=3, max_length=150)


@router.post("/portal/auth/forgot")
async def forgot(payload: Forgot, db: AsyncSession = Depends(get_db)):
    await switched_on(db)
    _rate_limit(f"portal-forgot:{context.client_ip.get()}", 5)
    a = (await db.execute(select(PortalAccount).where(PortalAccount.email == payload.email.strip().lower(), PortalAccount.status == "ACTIVE"))).scalar_one_or_none()
    if a:
        await _link(db, a, "RESET")
    return ok({"ok": True})  # the same answer for an unknown address


class NewPassword(StrictModel):
    token: str = Field(..., min_length=20, max_length=200)
    new_password: str = Field(..., max_length=128)


@router.post("/portal/auth/password")
async def set_password(payload: NewPassword, db: AsyncSession = Depends(get_db)):
    await switched_on(db)
    _rate_limit(f"portal-token:{context.client_ip.get()}", 10)
    t = (await db.execute(select(PortalToken).where(PortalToken.token_hash == hash_opaque_token(payload.token), PortalToken.purpose.in_(("INVITE", "RESET"))).with_for_update())).scalar_one_or_none()
    a = await db.get(PortalAccount, t.account_id) if t else None
    if t is None or t.ended_at is not None or as_utc(t.expires_at) <= utc_now() or a.status == "SUSPENDED":
        raise bad_request("INVALID_TOKEN", "The link is not valid any more. Ask for a new one.", "តំណនេះលែងមានសុពលភាពហើយ។ សូមស្នើសុំតំណថ្មី។")
    problem = validate_password_strength(payload.new_password, a.email.split("@")[0])
    if problem:
        raise unprocessable("PASSWORD_POLICY", problem, "ពាក្យសម្ងាត់មិនគោរពតាមគោលការណ៍")
    await end_sessions(db, a.id)
    a.password_hash, a.status, a.failures, a.locked_until = hash_password(payload.new_password), "ACTIVE", 0, None
    await audit(db, None, "portal.password_set", "PortalAccount", a.id)
    await db.commit()
    return ok({"ok": True})


# ------------------------------------------------------------------------------- what the tenant sees
@router.get("/portal/me")
async def me_(me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    """Who is signed in, what is open, and the current agreements."""
    t, company = me.tenant, await db.get(Company, me.tenant.company_id)
    owed = (await db.execute(select(Invoice.currency, func.sum(Invoice.outstanding), func.min(Invoice.due_date)).where(Invoice.tenant_id == t.id, Invoice.status.in_(OPEN_INVOICE), Invoice.outstanding > 0).group_by(Invoice.currency))).all()
    credit = (await db.execute(select(TenantCredit.currency, func.sum(TenantCredit.remaining)).where(TenantCredit.tenant_id == t.id, TenantCredit.remaining > 0).group_by(TenantCredit.currency))).all()
    q = (select(RentalAgreement, Property).join(Property, Property.id == RentalAgreement.property_id).join(AgreementTenant, AgreementTenant.agreement_id == RentalAgreement.id)
         .where(AgreementTenant.tenant_id == t.id, AgreementTenant.role.in_(("PRIMARY", "CO_TENANT")), RentalAgreement.status.in_(("SCHEDULED", "ACTIVE", "EXPIRED", "TERMINATED", "MOVED_OUT", "CLOSED"))).order_by(RentalAgreement.start_date.desc()))
    found = list(dict.fromkeys((await db.execute(q)).tuples().all()))
    ids = [a.id for a, _ in found]
    units: Dict[uuid.UUID, List[str]] = {}
    for aid, code in (await db.execute(select(AgreementUnit.agreement_id, RentableUnit.code).join(RentableUnit, RentableUnit.id == AgreementUnit.unit_id).where(AgreementUnit.agreement_id.in_(ids)))).all():
        units.setdefault(aid, []).append(code)
    held = {d.agreement_id: d for d in (await db.execute(select(SecurityDeposit).where(SecurityDeposit.agreement_id.in_(ids), SecurityDeposit.tenant_id == t.id))).scalars()}
    unread = await db.scalar(select(func.count(NotificationDelivery.id)).where(NotificationDelivery.tenant_id == t.id, NotificationDelivery.channel == "INAPP", NotificationDelivery.read_at.is_(None)))
    return ok({"name_en": t.name_en, "name_km": t.name_km, "tenant_code": t.tenant_code, "email": me.account.email, "language": "km" if t.preferred_lang == "km" else "en",
               "essential_only": bool((await db.execute(select(MessagePreference.essential_only).where(MessagePreference.tenant_id == t.id))).scalar()), "online_payment": online.provider() is not None,
               "company_en": company.trading_name_en or company.legal_name_en, "company_km": company.trading_name_km or company.legal_name_km, "unread": unread,
               "owed": [{"currency": c, "amount": str(x), "next_due": d.isoformat()} for c, x, d in owed], "credit": [{"currency": c, "amount": str(x)} for c, x in credit],
               "agreements": [{"id": str(a.id), "agreement_no": a.agreement_no, "status": a.status, "start_date": a.start_date.isoformat(), "end_date": a.end_date.isoformat() if a.end_date else None, "property_en": p.name_en, "property_km": p.name_km, "units": units.get(a.id, []),
                               "deposit": str(held[a.id].balance) if a.id in held else None, "currency": a.currency} for a, p in found]})


class Preferences(StrictModel):
    language: Literal["en", "km"] = Field(default=None)
    essential_only: bool = Field(default=None)


@router.patch("/portal/me")
async def preferences(payload: Preferences, me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    if payload.language:
        me.tenant.preferred_lang = payload.language
    if payload.essential_only is not None:
        p = (await db.execute(select(MessagePreference).where(MessagePreference.tenant_id == me.tenant_id))).scalar_one_or_none()
        if p is None:
            db.add(MessagePreference(tenant_id=me.tenant_id, essential_only=payload.essential_only))
        else:
            p.essential_only = payload.essential_only
    await audit(db, None, "portal.preferences", "Tenant", me.tenant_id, new=payload.model_dump(exclude_unset=True))
    await db.commit()
    return ok({"ok": True})


INVOICE_FIELDS = ("id", "invoice_no", "invoice_type", "status", "currency", "issue_date", "due_date", "period_start", "period_end", "total", "outstanding", "property_id")


@router.get("/portal/invoices")
async def my_invoices(open_only: bool = False, page: int = 1, page_size: int = 25, me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    q = select(Invoice).where(Invoice.tenant_id == me.tenant_id, Invoice.status.notin_(HIDDEN), Invoice.invoice_no.is_not(None)).order_by(Invoice.due_date.desc(), Invoice.invoice_no.desc())
    if open_only:
        q = q.where(Invoice.status.in_(OPEN_INVOICE), Invoice.outstanding > 0)
    rows, total, page, page_size = await paginate(db, q, page, page_size)
    return ok([{k: v for k, v in row(i).items() if k in INVOICE_FIELDS} for i in rows], page=page, page_size=page_size, total=total)


def _language(me: Portal, language: Optional[str]) -> str:
    return language or ("KM" if me.tenant.preferred_lang == "km" else "EN")


@router.get("/portal/invoices/{invoice_id}/pdf")
async def my_invoice(invoice_id: uuid.UUID, language: Optional[Literal["EN", "KM", "BILINGUAL"]] = None, me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    i = (await db.execute(select(Invoice).where(Invoice.id == invoice_id, Invoice.tenant_id == me.tenant_id, Invoice.status.notin_(HIDDEN)))).scalar_one_or_none()
    if i is None:
        raise not_found("Invoice")
    return pdf_response(await invoice_pdf(db, i, _language(me, language)), i.invoice_no)


@router.get("/portal/payments")
async def my_payments(page: int = 1, page_size: int = 25, me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    q = select(Payment, Receipt.receipt_no).join(Receipt, Receipt.payment_id == Payment.id).where(Payment.tenant_id == me.tenant_id).order_by(Payment.payment_date.desc(), Payment.created_at.desc())
    total = await db.scalar(select(func.count(Payment.id)).where(Payment.tenant_id == me.tenant_id))
    page, page_size = max(page, 1), min(max(page_size, 1), 100)
    rows = (await db.execute(q.offset((page - 1) * page_size).limit(page_size))).tuples().all()
    return ok([{"id": str(p.id), "receipt_no": no, "payment_date": p.payment_date.isoformat(), "method": p.method, "amount": str(p.amount), "currency": p.currency, "status": p.status} for p, no in rows], page=page, page_size=page_size, total=total)


@router.get("/portal/payments/{payment_id}/receipt")
async def my_receipt(payment_id: uuid.UUID, language: Optional[Literal["EN", "KM", "BILINGUAL"]] = None, me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    found = (await db.execute(select(Receipt, Payment).join(Payment, Payment.id == Receipt.payment_id).where(Payment.id == payment_id, Payment.tenant_id == me.tenant_id))).first()
    if found is None:
        raise not_found("Receipt")
    return pdf_response(await receipt_pdf(db, found[0], found[1], _language(me, language), "A4"), found[0].receipt_no)


@router.get("/portal/messages")
async def my_messages(me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(NotificationDelivery).where(NotificationDelivery.tenant_id == me.tenant_id, NotificationDelivery.channel == "INAPP").order_by(NotificationDelivery.created_at.desc()).limit(100))).scalars()
    return ok([{"id": str(d.id), "subject": d.subject, "body": d.body, "href": d.href, "created_at": as_utc(d.created_at).isoformat(), "is_read": d.read_at is not None} for d in rows])


@router.post("/portal/messages/read")
async def read_messages(me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    await db.execute(update(NotificationDelivery).where(NotificationDelivery.tenant_id == me.tenant_id, NotificationDelivery.channel == "INAPP", NotificationDelivery.read_at.is_(None)).values(read_at=utc_now()).execution_options(synchronize_session=False))
    await db.commit()
    return ok({"ok": True})


# ------------------------------------------------------------------------------- repairs
async def _homes(db: AsyncSession, tenant_id: uuid.UUID) -> Dict[uuid.UUID, RentableUnit]:
    """Units the tenant lives in now."""
    q = (select(RentableUnit).join(AgreementUnit, AgreementUnit.unit_id == RentableUnit.id).join(AgreementTenant, AgreementTenant.agreement_id == AgreementUnit.agreement_id)
         .where(AgreementTenant.tenant_id == tenant_id, AgreementTenant.role.in_(("PRIMARY", "CO_TENANT")), AgreementUnit.blocking.is_(True), AgreementUnit.moved_in_on.is_not(None)))
    return {u.id: u for u in (await db.execute(q)).scalars()}


@router.get("/portal/requests")
async def my_requests(me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    homes = await _homes(db, me.tenant_id)
    rows = (await db.execute(select(MaintenanceRequest, RentableUnit.code).outerjoin(RentableUnit, RentableUnit.id == MaintenanceRequest.unit_id).where(MaintenanceRequest.tenant_id == me.tenant_id).order_by(MaintenanceRequest.created_at.desc()).limit(200))).tuples().all()
    cats = (await db.execute(select(MaintenanceCategory).where(MaintenanceCategory.is_active.is_(True)).order_by(MaintenanceCategory.name_en))).scalars()
    return ok({"requests": [{"id": str(r.id), "request_no": r.request_no, "title": r.title, "description": r.description, "status": r.status, "unit_code": code, "created_at": as_utc(r.created_at).isoformat()} for r, code in rows],
               "units": [{"id": str(u.id), "code": u.code} for u in homes.values()], "categories": [{"id": str(c.id), "name_en": c.name_en, "name_km": c.name_km} for c in cats]})


class RepairBody(StrictModel):
    unit_id: uuid.UUID
    category_id: uuid.UUID
    title: str = Field(..., min_length=3, max_length=200)
    description: str = Field(..., min_length=3, max_length=4000)
    is_emergency: bool = False


@router.post("/portal/requests", status_code=201)
async def ask_repair(payload: RepairBody, me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    unit = (await _homes(db, me.tenant_id)).get(payload.unit_id)
    if unit is None:
        raise unprocessable("INVALID_UNIT", "Choose one of your units", "សូមជ្រើសរើសបន្ទប់របស់អ្នក")
    c = await db.get(MaintenanceCategory, payload.category_id)
    if c is None or not c.is_active:
        raise unprocessable("INVALID_CATEGORY", "Choose an active category", "សូមជ្រើសរើសប្រភេទសកម្ម")
    today = await db.scalar(select(func.count(MaintenanceRequest.id)).where(MaintenanceRequest.tenant_id == me.tenant_id, MaintenanceRequest.source == "TENANT", MaintenanceRequest.created_at > utc_now() - timedelta(days=1)))
    if today >= 20:
        raise too_many("TOO_MANY_REQUESTS", "Too many requests today. Please call the office.")
    # An emergency is only marked here; staff decide before money is spent.
    r = await ms.submit(db, None, await db.get(Property, unit.property_id), unit, category_id=c.id, title=payload.title, description=payload.description, priority="URGENT" if payload.is_emergency else "NORMAL", is_emergency=False, source="TENANT")
    r.tenant_id = me.tenant_id
    await ms.tell_tenant(db, r)
    await db.commit()
    await deliver_quietly()
    return ok({"id": str(r.id), "request_no": r.request_no, "status": r.status})


# ------------------------------------------------------------------------------- online payment
def _online(o: OnlinePayment) -> Dict[str, Any]:
    return {k: v for k, v in row(o).items() if k in ("id", "provider", "checkout_url", "amount", "currency", "status", "payment_id")} | {"invoices": [{"invoice_no": x["invoice_no"], "amount": x["amount"]} for x in o.invoices]}


class PayBody(StrictModel):
    invoice_ids: List[uuid.UUID] = Field(..., min_length=1, max_length=50)


@router.post("/portal/online-payments", status_code=201)
async def pay_online(payload: PayBody, me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    _rate_limit(f"online:{me.account.id}", 10)
    return ok(_online(await online.begin(db, me.account, payload.invoice_ids)))


async def _mine(db: AsyncSession, me: Portal, payment_id: uuid.UUID) -> OnlinePayment:
    o = (await db.execute(select(OnlinePayment).where(OnlinePayment.id == payment_id, OnlinePayment.tenant_id == me.tenant_id))).scalar_one_or_none()
    if o is None:
        raise not_found("Payment")
    return o


@router.get("/portal/online-payments/{payment_id}")
async def online_status(payment_id: uuid.UUID, me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    return ok(_online(await _mine(db, me, payment_id)))


class Simulate(StrictModel):
    outcome: Literal["PAID", "FAILED"]


@router.post("/portal/online-payments/{payment_id}/simulate")
async def simulate(payment_id: uuid.UUID, payload: Simulate, me: Portal = Depends(portal_user), db: AsyncSession = Depends(get_db)):
    """Only with the simulator: plays the message the provider would send, signature included."""
    p = online.provider()
    if p is None or p.name != "SANDBOX" or get_settings().ENVIRONMENT == "production":
        raise not_found("Page")
    import json
    o = await _mine(db, me, payment_id)
    body = json.dumps({"event_id": f"{o.id.hex}-{payload.outcome}", "reference": str(o.id), "status": payload.outcome, "amount": str(o.amount), "currency": o.currency, "transaction": o.provider_ref}).encode()
    outcome = await online.receive(db, online.read_message(body, online.sign(body)))
    await deliver_quietly()
    return ok({"outcome": outcome})


@router.post("/payments/online/webhook")
async def webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """Called by the payment provider. The signature over the exact bytes is the only proof; there is no session."""
    if online.provider() is None:
        raise not_found("Page")
    message = online.read_message(await request.body(), request.headers.get("X-Signature", ""))
    return ok({"outcome": await online.receive(db, message)})


@router.get("/online-payments")
async def list_online(status: Optional[str] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(require_permission("payments", "view")), db: AsyncSession = Depends(get_db)):
    q = select(OnlinePayment).join(Property, Property.id == OnlinePayment.property_id).where(cu.property_filter()).order_by(OnlinePayment.created_at.desc())
    if status:
        q = q.where(OnlinePayment.status == status)
    rows, total, page, page_size = await paginate(db, q, page, page_size)
    return ok([{**row(o, "checkout_url"), **n} for o, n in zip(rows, await labels(db, rows))], page=page, page_size=page_size, total=total)


class Checked(StrictModel):
    reason: Reason


@router.post("/online-payments/{payment_id}/checked")
async def checked(payment_id: uuid.UUID, payload: Checked, cu: CurrentUser = Depends(require_permission("payments", "process")), db: AsyncSession = Depends(get_db)):
    """The accountant has settled a doubtful one by hand (recorded, or returned by the provider)."""
    o = await scoped(db, cu, OnlinePayment, payment_id, "Payment", True)
    if o.status != "REVIEW":
        raise conflict("INVALID_STATE_TRANSITION", "This payment does not wait for a check", "ការបង់ប្រាក់នេះមិនរង់ចាំការពិនិត្យទេ")
    o.status, o.settled_at = "PAID" if o.payment_id else "CHECKED", utc_now()
    await audit(db, cu, "online_payment.checked", "OnlinePayment", o.id, old={"note": o.note}, reason=payload.reason)
    o.note = payload.reason[:500]
    await db.commit()
    return ok({"id": str(o.id), "status": o.status})


# ------------------------------------------------------------------------------- staff: who may sign in
class Invite(StrictModel):
    email: Optional[str] = Field(default=None, max_length=150, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _account(a: PortalAccount) -> Dict[str, Any]:
    return {k: v for k, v in row(a).items() if k in ("id", "email", "status", "last_login_at", "created_at")}


@router.get("/tenants/{tenant_id}/portal-accounts")
async def portal_accounts(tenant_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("tenants", "view")), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id)
    return ok({"enabled": bool(await option(db, "portal_enabled")), "accounts": [_account(a) for a in (await db.execute(select(PortalAccount).where(PortalAccount.tenant_id == t.id).order_by(PortalAccount.created_at))).scalars()]})


@router.post("/tenants/{tenant_id}/portal-accounts", status_code=201)
async def invite(tenant_id: uuid.UUID, payload: Invite, cu: CurrentUser = Depends(require_permission("tenants", "update")), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id)
    if not await option(db, "portal_enabled"):
        raise conflict("PORTAL_OFF", "Switch on the tenant portal in the settings first", "សូមបើកគេហទំព័រអ្នកជួលក្នុងការកំណត់ជាមុនសិន")
    known = {v.lower() for v in (await db.execute(select(TenantContact.value).where(TenantContact.tenant_id == t.id, TenantContact.contact_type == "EMAIL").order_by(TenantContact.is_primary.desc()))).scalars()}
    email = (payload.email or next(iter(known), "")).strip().lower()
    if not email or email not in known:  # nobody gets access to a tenant's records at an address that is not on file
        raise unprocessable("EMAIL_NOT_ON_FILE", "First add this e-mail address to the contacts of the tenant", "សូមបន្ថែមអ៊ីមែលនេះទៅក្នុងទំនាក់ទំនងរបស់អ្នកជួលជាមុនសិន")
    if (await db.execute(select(PortalAccount.id).where(PortalAccount.email == email))).first():
        raise conflict("EMAIL_IN_USE", "There is a portal account with this address already", "មានគណនីប្រើអ៊ីមែលនេះរួចហើយ")
    a = PortalAccount(id=uuid.uuid4(), tenant_id=t.id, email=email, status="INVITED", failures=0, created_by=cu.id)
    db.add(a)
    await audit(db, cu, "portal.invited", "Tenant", t.id, new={"email": email})
    return ok({**_account(a), "delivery": await _link(db, a, "INVITE")})


@router.post("/tenants/{tenant_id}/portal-accounts/{account_id}/{action}")
async def change_account(tenant_id: uuid.UUID, account_id: uuid.UUID, action: Literal["suspend", "resume", "resend"], cu: CurrentUser = Depends(require_permission("tenants", "update")), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id)
    a = (await db.execute(select(PortalAccount).where(PortalAccount.id == account_id, PortalAccount.tenant_id == t.id).with_for_update())).scalar_one_or_none()
    if a is None:
        raise not_found("Portal account")
    if {"suspend": a.status == "SUSPENDED", "resume": a.status != "SUSPENDED", "resend": a.status != "INVITED"}[action]:
        raise conflict("INVALID_STATE_TRANSITION", f"Not possible while the account is {a.status}", "មិនអាចធ្វើបានក្នុងស្ថានភាពនេះទេ")
    if action == "suspend":
        a.status = "SUSPENDED"
        await end_sessions(db, a.id)
    elif action == "resume":
        a.status = "ACTIVE" if a.password_hash else "INVITED"
    await audit(db, cu, f"portal.{action}", "Tenant", t.id, new={"email": a.email})
    if action == "resend":
        await _link(db, a, "INVITE")
    await db.commit()
    return ok(_account(a))
