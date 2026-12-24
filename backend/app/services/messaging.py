"""Notification engine (SRS module NTF): an event finds its rule, the recipients, the text in their language, and is sent with retries."""
import logging
import re
import uuid
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.models.agreement import AgreementUnit, RentalAgreement
from app.models.auth import ApprovalRequest, Notification, Role, User, UserPropertyAccess, UserRole
from app.models.base import as_utc, utc_now
from app.models.billing import OPEN_INVOICE, Invoice
from app.models.inspection import Inspection
from app.models.lease_end import TerminationRequest
from app.models.messaging import MessagePreference, NotificationDelivery, NotificationRule, NotificationTemplate
from app.models.portal import PortalAccount
from app.models.property import Property
from app.models.tenant import Tenant, TenantContact
from app.models.unit import RentableUnit
from app.services.channels import CONTACT, SENDERS, configured
from app.services.message_texts import EVENTS

logger = logging.getLogger("app.messages")
MAX_ATTEMPTS = 3  # AT-NTF-02
BACKOFF = [timedelta(minutes=2), timedelta(minutes=15)]
CATCH_UP = 3  # days: after a stop of the server a missed reminder is still sent
Bi = Tuple[Any, Any]  # a value in English and Khmer


async def ensure_rules(db: AsyncSession) -> None:
    rules = set((await db.execute(select(NotificationRule.event))).scalars())
    texts = set((await db.execute(select(NotificationTemplate.event))).scalars())
    for event, e in EVENTS.items():
        if event not in rules:
            db.add(NotificationRule(event=event, offsets=e["offsets"], channels=["INAPP", "EMAIL"] if e["to_tenant"] else ["INAPP"], to_tenant=e["to_tenant"], staff_roles=e["roles"], is_active=e.get("active", True)))
        if event not in texts:
            db.add(NotificationTemplate(event=event, subject_en=e["subject"][0], subject_km=e["subject"][1], body_en=e["body"][0], body_km=e["body"][1]))


def merge_fields(text: str) -> Set[str]:
    return set(re.findall(r"\{(\w+)\}", text))


def render(text: str, fields: Dict[str, Any], km: bool) -> str:
    """Only plain {names} are replaced; nothing in a template can run. A line whose only field is empty is left out."""
    def value(name: str) -> str:
        v = fields.get(name, "")
        return str((v[1] or v[0]) if isinstance(v, tuple) and km else v[0] if isinstance(v, tuple) else v if v is not None else "")

    lines = [ln for ln in text.split("\n") if not (merge_fields(ln) and all(value(n) == "" for n in merge_fields(ln)))]
    return re.sub(r"\{(\w+)\}", lambda m: value(m.group(1)), "\n".join(lines)).strip()


async def staff_of(db: AsyncSession, roles: Sequence[str], prop: Optional[Property]) -> List[User]:
    """Holders of the roles whose access covers the property, and its own manager."""
    if not roles:
        return []
    q = select(User.id).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id).where(Role.code.in_(roles), UserRole.status == "ACTIVE")
    if prop:
        q = q.join(UserPropertyAccess, UserPropertyAccess.user_id == User.id).where(UserPropertyAccess.scope_id.in_([prop.id, prop.branch_id, prop.company_id]))
    ids = set((await db.execute(q)).scalars())
    if prop and prop.manager_user_id and "PROPMGR" in roles:
        ids.add(prop.manager_user_id)
    return list((await db.execute(select(User).where(User.id.in_(ids), User.status == "ACTIVE"))).scalars())


async def _queue(db: AsyncSession, **values: Any) -> bool:
    """One message per key, also when two workers run the same job."""
    if (await db.execute(select(NotificationDelivery.id).where(NotificationDelivery.dedupe_key == values["dedupe_key"]))).first():
        return False
    db.add(NotificationDelivery(id=uuid.uuid4(), **values))
    return True


async def raise_event(db: AsyncSession, event: str, key: Any, fields: Dict[str, Any], *, tenant_id: Optional[uuid.UUID] = None, prop: Optional[Property] = None, href: Optional[str] = None, tenant_href: Optional[str] = None,
                      severity: str = "INFO", roles: Optional[Iterable[str]] = None) -> int:
    """Queue the messages of an event in the caller's transaction. `key` makes the event unique."""
    rule = (await db.execute(select(NotificationRule).where(NotificationRule.event == event))).scalar_one_or_none()
    if rule is None or not rule.is_active:
        return 0
    text = (await db.execute(select(NotificationTemplate).where(NotificationTemplate.event == event))).scalar_one()
    n, once = 0, f"{event}:{key}"
    channels = [c for c in rule.channels if configured(c)]
    if rule.to_tenant and tenant_id:
        tenant = await db.get(Tenant, tenant_id)
        refused = (await db.execute(select(MessagePreference.essential_only).where(MessagePreference.tenant_id == tenant_id))).scalar()
        if not refused or EVENTS[event].get("essential"):
            km = tenant.preferred_lang == "km"
            f = {**fields, "tenant": (tenant.name_en, tenant.name_km)}
            subject, body = (render(getattr(text, f"{part}_{'km' if km else 'en'}"), f, km) for part in ("subject", "body"))
            base = {"event": event, "tenant_id": tenant.id, "property_id": prop.id if prop else None, "language": "km" if km else "en", "subject": subject[:300], "body": body, "href": tenant_href}
            for c in channels:
                if c == "INAPP":  # the tenant's inbox is the portal
                    if (await db.execute(select(PortalAccount.id).where(PortalAccount.tenant_id == tenant.id, PortalAccount.status == "ACTIVE").limit(1))).first():
                        n += await _queue(db, **base, channel=c, dedupe_key=f"{once}:{c}:{tenant.id}"[:200], status="SENT", attempts=1, sent_at=utc_now())
                    continue
                q = select(TenantContact.value).where(TenantContact.tenant_id == tenant.id, TenantContact.contact_type == CONTACT[c]).order_by(TenantContact.is_primary.desc(), TenantContact.created_at).limit(1)
                if address := (await db.execute(q)).scalar_one_or_none():
                    n += await _queue(db, **base, channel=c, dedupe_key=f"{once}:{c}:{tenant.id}"[:200], address=address, next_attempt_at=utc_now())
    for u in await staff_of(db, list(roles) if roles is not None else rule.staff_roles, prop):
        km = u.preferred_lang == "km"
        f = fields if "tenant" in fields or tenant_id is None else {**fields, "tenant": await _name(db, tenant_id)}
        subject, body = (render(getattr(text, f"{part}_{'km' if km else 'en'}"), f, km) for part in ("subject", "body"))
        base = {"event": event, "user_id": u.id, "property_id": prop.id if prop else None, "language": "km" if km else "en", "subject": subject[:300], "body": body, "href": href}
        if "INAPP" in channels and await _queue(db, **base, channel="INAPP", dedupe_key=f"{once}:INAPP:{u.id}"[:200], status="SENT", attempts=1, sent_at=utc_now()):
            db.add(Notification(user_id=u.id, severity=severity, title=subject[:300], message=body, href=href))
            n += 1
        if "EMAIL" in channels and u.email:
            n += await _queue(db, **base, channel="EMAIL", dedupe_key=f"{once}:EMAIL:{u.id}"[:200], address=u.email, next_attempt_at=utc_now())
    await db.flush()
    return n


async def _name(db: AsyncSession, tenant_id: uuid.UUID) -> Bi:
    t = await db.get(Tenant, tenant_id)
    return (t.name_en, t.name_km)


async def deliver(limit: int = 200) -> Dict[str, int]:
    """Send what is due, one message per transaction, in its own session. Never raises."""
    done = {"sent": 0, "retry": 0, "failed": 0}
    async with AsyncSessionLocal() as db:
        due = (NotificationDelivery.status == "QUEUED", NotificationDelivery.next_attempt_at <= utc_now())
        for did in (await db.execute(select(NotificationDelivery.id).where(*due).order_by(NotificationDelivery.next_attempt_at).limit(limit))).scalars().all():
            d = (await db.execute(select(NotificationDelivery).where(NotificationDelivery.id == did, *due).with_for_update(skip_locked=True).execution_options(populate_existing=True))).scalar_one_or_none()
            if d is None:
                continue  # another worker has it
            d.attempts += 1
            # Counted before sending: a crash in between can cost an attempt, never an endless repeat.
            d.next_attempt_at = utc_now() + BACKOFF[min(d.attempts, len(BACKOFF)) - 1]
            address, subject, body, channel, attempts = d.address, d.subject, d.body, d.channel, d.attempts
            await db.commit()
            ref, error = None, None
            try:
                ref = await SENDERS[channel](address, subject, body)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:300]
                logger.warning("Message %s by %s failed, attempt %s: %s", did, channel, attempts, type(exc).__name__)
            d = (await db.execute(select(NotificationDelivery).where(NotificationDelivery.id == did).with_for_update().execution_options(populate_existing=True))).scalar_one()
            if error is None:
                d.status, d.sent_at, d.provider_ref, d.last_error = "SENT", utc_now(), ref, None
                done["sent"] += 1
            else:
                d.last_error = error
                if attempts >= MAX_ATTEMPTS:
                    d.status, d.next_attempt_at = "FAILED", None
                done["failed" if attempts >= MAX_ATTEMPTS else "retry"] += 1
            await db.commit()
    return done


async def deliver_quietly() -> None:
    """After a request: a problem here must not turn a finished request into an error."""
    try:
        await deliver()
    except Exception as exc:  # pragma: no cover
        logger.warning("Messages wait for the next round: %s", type(exc).__name__)


# ------------------------------------------------------------------------------- reminders by date
def _step(offsets: Sequence[int], when: date, today: date) -> Optional[int]:
    """The newest reminder whose day has come, at most a few days late. None when there is nothing to send."""
    ready = [n for n in offsets if when + timedelta(days=n) <= today <= when + timedelta(days=n + CATCH_UP)]
    return max(ready) if ready else None


def _day(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _span(offsets: Sequence[int], today: date) -> Tuple[date, date]:
    return today - timedelta(days=max(offsets) + CATCH_UP), today - timedelta(days=min(offsets))


async def _rules(db: AsyncSession) -> Dict[str, NotificationRule]:
    return {r.event: r for r in (await db.execute(select(NotificationRule).where(NotificationRule.is_active.is_(True)))).scalars()}


async def run_reminders(db: AsyncSession, today: Optional[date] = None) -> int:
    """FR-NTF-001, 002, 004..007. Safe to run any number of times a day. Commits."""
    today, rules, n = today or date.today(), await _rules(db), 0
    props = {p.id: p for p in (await db.execute(select(Property))).scalars()}
    for event, kinds in (("RENT_DUE", False), ("RENT_OVERDUE", False), ("UTILITY_DUE", True)):
        r = rules.get(event)
        if not r or not r.offsets:
            continue
        since, until = _span(r.offsets, today)
        same = Invoice.invoice_type == "UTILITY" if kinds else Invoice.invoice_type != "UTILITY"
        for i in (await db.execute(select(Invoice).where(Invoice.status.in_(OPEN_INVOICE), Invoice.outstanding > 0, same, Invoice.due_date >= since, Invoice.due_date <= until))).scalars().all():
            step = _step(r.offsets, i.due_date, today)
            if step is None or (i.issue_date and i.issue_date > today):
                continue
            p = props[i.property_id]
            n += await raise_event(db, event, f"{i.id}:{step}", {"number": i.invoice_no, "amount": f"{i.outstanding:,.0f}" if i.currency == "KHR" else f"{i.outstanding:,.2f}", "currency": i.currency, "date": _day(i.due_date), "property": (p.name_en, p.name_km), "days": max((today - i.due_date).days, 0)},
                                   tenant_id=i.tenant_id, prop=p, href=f"/invoices/{i.id}", tenant_href="/portal/invoices", severity="WARNING" if event == "RENT_OVERDUE" else "INFO")
        await db.commit()
    if (r := rules.get("INSPECTION")) and r.offsets:
        from app.api.v1.inspections import KIND
        since, until = _span(r.offsets, today)
        q = select(Inspection, RentalAgreement, RentableUnit).join(RentalAgreement, RentalAgreement.id == Inspection.agreement_id).join(RentableUnit, RentableUnit.id == Inspection.unit_id).where(Inspection.status == "SCHEDULED", Inspection.scheduled_on >= max(since, today), Inspection.scheduled_on <= until)
        for i, a, u in (await db.execute(q)).tuples().all():
            step = _step(r.offsets, i.scheduled_on, today)
            if step is not None:
                n += await tell_inspection(db, i, a.primary_tenant_id, u, props[i.property_id], KIND[i.inspection_type], f"remind:{step}")
        await db.commit()
    if (r := rules.get("MOVE_IN")) and r.offsets:
        since, until = _span(r.offsets, today)
        q = (select(RentalAgreement, RentableUnit).join(AgreementUnit, AgreementUnit.agreement_id == RentalAgreement.id).join(RentableUnit, RentableUnit.id == AgreementUnit.unit_id)
             .where(RentalAgreement.status.in_(("SCHEDULED", "ACTIVE")), AgreementUnit.moved_in_on.is_(None), RentalAgreement.start_date >= max(since, today), RentalAgreement.start_date <= until))
        for a, u in (await db.execute(q)).tuples().all():
            n += await _move(db, "MOVE_IN", a, u, a.start_date, _step(r.offsets, a.start_date, today), props)
        await db.commit()
    if (r := rules.get("MOVE_OUT")) and r.offsets:
        since, until = _span(r.offsets, today)
        q = (select(RentalAgreement, RentableUnit, TerminationRequest.end_date).join(TerminationRequest, TerminationRequest.agreement_id == RentalAgreement.id).join(AgreementUnit, AgreementUnit.agreement_id == RentalAgreement.id).join(RentableUnit, RentableUnit.id == AgreementUnit.unit_id)
             .where(TerminationRequest.status == "APPROVED", RentalAgreement.status == "ACTIVE", AgreementUnit.moved_in_on.is_not(None), TerminationRequest.end_date >= max(since, today), TerminationRequest.end_date <= until))
        for a, u, day in (await db.execute(q)).tuples().all():
            n += await _move(db, "MOVE_OUT", a, u, day, _step(r.offsets, day, today), props)
        await db.commit()
    n += await _late_approvals(db, rules.get("APPROVAL_PENDING"), props)
    n += await _digest(db, rules.get("DAILY_DIGEST"), today)
    await db.commit()
    return n


async def _move(db: AsyncSession, event: str, a: RentalAgreement, u: RentableUnit, day: date, step: Optional[int], props: Dict[uuid.UUID, Property]) -> int:
    if step is None:
        return 0
    p = props[a.property_id]
    return await raise_event(db, event, f"{a.id}:{u.id}:{day}:{step}", {"number": a.agreement_no, "unit": u.code, "property": (p.name_en, p.name_km), "date": _day(day)}, tenant_id=a.primary_tenant_id, prop=p, href=f"/agreements/{a.id}", tenant_href="/portal")


async def tell_inspection(db: AsyncSession, i: Inspection, tenant_id: Optional[uuid.UUID], unit: RentableUnit, prop: Property, kind: Bi, key: str) -> int:
    when = f"{_day(i.scheduled_on)} {i.scheduled_time or ''}".strip()
    return await raise_event(db, "INSPECTION", f"{i.id}:{when}:{key}", {"kind": kind, "unit": unit.code, "property": (prop.name_en, prop.name_km), "date": when}, tenant_id=tenant_id, prop=prop, href=f"/inspections/{i.id}", tenant_href="/portal")


async def _late_approvals(db: AsyncSession, r: Optional[NotificationRule], props: Dict[uuid.UUID, Property]) -> int:
    """FR-NTF-006: remind the approvers and tell the next level."""
    n = 0
    if not r or not r.offsets:
        return 0
    for q in (await db.execute(select(ApprovalRequest).where(ApprovalRequest.status == "PENDING", ApprovalRequest.created_at <= utc_now() - timedelta(hours=min(r.offsets))))).scalars().all():
        hours = int((utc_now() - as_utc(q.created_at)).total_seconds() // 3600)
        step = max(x for x in r.offsets if x <= hours)
        n += await raise_event(db, "APPROVAL_PENDING", f"{q.id}:{step}", {"title": q.title, "hours": hours}, prop=props.get(q.property_id), href="/approvals", severity="WARNING", roles={*q.approver_roles, *r.staff_roles})
    return n


async def _digest(db: AsyncSession, r: Optional[NotificationRule], today: date) -> int:
    """Alternative A2: one summary a day for managers, each within their own scope."""
    if not r or utc_now().astimezone().hour < 7:
        return 0
    from sqlalchemy import func
    from app.core.deps import load_current_user
    from app.models.maintenance import MaintenanceRequest
    n = 0
    for u in await staff_of(db, r.staff_roles, None):
        key = f"{today}:{u.id}"
        if (await db.execute(select(NotificationDelivery.id).where(NotificationDelivery.dedupe_key.like(f"DAILY_DIGEST:{key}:%")).limit(1))).first():
            continue
        cu = await load_current_user(db, u.id)
        mine = select(Property.id).where(cu.property_filter())
        count = lambda model, *where: db.scalar(select(func.count(model.id)).where(*where))  # noqa: E731
        fields = {"date": _day(today), "overdue": await count(Invoice, Invoice.property_id.in_(mine), Invoice.status.in_(OPEN_INVOICE), Invoice.due_date < today),
                  "approvals": await count(ApprovalRequest, ApprovalRequest.status == "PENDING", or_(ApprovalRequest.property_id.is_(None), ApprovalRequest.property_id.in_(mine))),
                  "repairs": await count(MaintenanceRequest, MaintenanceRequest.property_id.in_(mine), MaintenanceRequest.status.notin_(("VERIFIED", "REJECTED", "CANCELLED"))),
                  "expiring": await count(RentalAgreement, RentalAgreement.property_id.in_(mine), RentalAgreement.status == "ACTIVE", RentalAgreement.end_date.between(today, today + timedelta(days=60)))}
        text = (await db.execute(select(NotificationTemplate).where(NotificationTemplate.event == "DAILY_DIGEST"))).scalar_one()
        km = u.preferred_lang == "km"
        subject, body = (render(getattr(text, f"{part}_{'km' if km else 'en'}"), fields, km) for part in ("subject", "body"))
        base = {"event": "DAILY_DIGEST", "user_id": u.id, "language": "km" if km else "en", "subject": subject, "body": body, "href": "/"}
        if "INAPP" in r.channels and await _queue(db, **base, channel="INAPP", dedupe_key=f"DAILY_DIGEST:{key}:INAPP", status="SENT", attempts=1, sent_at=utc_now()):
            db.add(Notification(user_id=u.id, title=subject, message=body, href="/"))
            n += 1
        if "EMAIL" in r.channels and u.email:
            n += await _queue(db, **base, channel="EMAIL", dedupe_key=f"DAILY_DIGEST:{key}:EMAIL", address=u.email, next_attempt_at=utc_now())
    return n
