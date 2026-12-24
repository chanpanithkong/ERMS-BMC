"""Agreement rules: composing versions, approval routing, activation, amendments, cancellation (SRS 6.6, 8.3, WF-03, WF-12)."""
import hashlib
import json
import uuid
from datetime import date, timedelta
from decimal import ROUND_UP, Decimal
from typing import Any, Dict, Iterable, List, Optional
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, unprocessable
from app.models.agreement import (
    AgreementAmendment, AgreementTenant, AgreementUnit, AgreementVersion, RentalAgreement, RentalSchedule, RentalScheduleVersion, ScheduleChargeLine,
)
from app.models.auth import ApprovalHistory, ApprovalRequest, Notification, Role, UserPropertyAccess, UserRole
from app.models.base import utc_now
from app.models.billing import AdvanceRent, SecurityDeposit
from app.models.lease_end import MoveOut
from app.models.org import Branch, Company, Currency, ExchangeRate, FeeCode, TaxCode
from app.models.property import Property
from app.models.tenant import Tenant
from app.models.unit import RentableUnit, UnitType
from app.services import deposit_service as ds
from app.services import unit_service as us
from app.services.billing import CUSTOM, MONTHS, Bill, Line, bills, build_lines, overlapping, yearly
from app.services.common import assert_transition, audit, json_safe
from app.services.numbering import next_number
from app.services.options import option

TRANSITIONS = {
    "DRAFT": ["PENDING_APPROVAL", "CANCELLED"], "PENDING_APPROVAL": ["APPROVED", "DRAFT", "CANCELLED"], "APPROVED": ["AWAITING_SIGNATURE", "CANCELLED"],
    "AWAITING_SIGNATURE": ["SCHEDULED", "ACTIVE", "CANCELLED"], "SCHEDULED": ["ACTIVE", "CANCELLED"], "ACTIVE": ["RENEWED", "TERMINATED", "EXPIRED"],
    "RENEWED": [], "TERMINATED": [], "EXPIRED": [], "CANCELLED": [],
}
STANDARD_CHARGES = {"RENT": "Rent", "SERVICE": "Service charge", "PARKING": "Parking", "COMMON_AREA": "Common area charge", "INTERNET": "Internet", "OTHER": "Other charge"}
EXPIRY_ALERT_DAYS = 60
LONG_TERM_MONTHS = 36  # a longer fixed term goes to the General Manager
VERSION_FIELDS = ("agreement_type", "start_date", "end_date", "due_day", "grace_days", "notice_days", "proration_method", "billing_anchor", "deposit_required", "advance_rent",
                  "late_fee_rule", "terms", "units", "pricing")

# Agreement type -> what must be filled in before submission (SRS 6.6 "Agreement types and required fields").
REQUIRED = {
    "FIXED_TERM": ["end_date", "deposit_required", "renewal_terms"],
    "MONTH_TO_MONTH": ["deposit_required"],
    "SHORT_TERM": ["end_date"],
    "COMMERCIAL": ["end_date", "escalation_terms", "service_charges", "tax_treatment", "guarantor"],
}


# ------------------------------------------------------------------------------- composing a version
async def minor_units(db: AsyncSession, currency: str) -> int:
    return (await db.execute(select(Currency.minor_units).where(Currency.code == currency))).scalar_one()


def last_night(agreement_type: str, end: Optional[date]) -> Optional[date]:
    """A short-term guest leaves on the end date, so the unit is held up to the night before."""
    return end - timedelta(days=1) if end and agreement_type == "SHORT_TERM" else end


def _within(start: date, end: Optional[date], since: date, until: Optional[date], what: str) -> None:
    if end and end < start:
        raise unprocessable("INVALID_DATES", f"{what}: the end date is before the start date", "កាលបរិច្ឆេទបញ្ចប់មុនកាលបរិច្ឆេទចាប់ផ្តើម")
    if start < since or (until and (end is None or end > until)):
        raise unprocessable("OUTSIDE_TERM", f"{what}: the dates must lie within the agreement period", "កាលបរិច្ឆេទត្រូវនៅក្នុងរយៈពេលកិច្ចសន្យា")


async def check_charge_codes(db: AsyncSession, company_id: uuid.UUID, charges: Iterable[Dict[str, Any]]) -> None:
    known = set(STANDARD_CHARGES) | set((await db.execute(select(FeeCode.code).where(FeeCode.company_id == company_id, FeeCode.is_active.is_(True)))).scalars())
    for c in charges:
        if c["charge_code"] not in known:
            raise unprocessable("UNKNOWN_CHARGE", f"Unknown charge code: {c['charge_code']}")
        if c.get("tax_code_id"):  # BR-BILL-008
            q = select(TaxCode.id).where(TaxCode.id == uuid.UUID(str(c["tax_code_id"])), TaxCode.company_id == company_id, TaxCode.status == "ACTIVE")
            if not (await db.execute(q)).first():
                raise unprocessable("TAX_CODE_INACTIVE", "Only an active, verified tax code can be used", "អាចប្រើតែលេខកូដពន្ធដែលបានផ្ទៀងផ្ទាត់ និងសកម្មប៉ុណ្ណោះ")


async def compose(db: AsyncSession, company_id: uuid.UUID, v: Dict[str, Any], units_minor: int) -> tuple[Dict[str, Any], List[Line]]:
    """Fill in defaults and check the dates; returns the version fields and the schedule lines."""
    kind, start, end = v["agreement_type"], v["start_date"], v["end_date"]
    if kind == "MONTH_TO_MONTH" and end:
        raise unprocessable("END_DATE_NOT_ALLOWED", "A month-to-month agreement has no end date", "កិច្ចសន្យាប្រចាំខែគ្មានកាលបរិច្ឆេទបញ្ចប់ទេ")
    if end and (end < start or (kind == "SHORT_TERM" and end == start)):
        raise unprocessable("INVALID_DATES", "The end date must be after the start date", "កាលបរិច្ឆេទបញ្ចប់ត្រូវនៅក្រោយកាលបរិច្ឆេទចាប់ផ្តើម")
    until = last_night(kind, end)
    units: Dict[str, Dict[str, Any]] = {}
    for u in v["units"]:
        uid = str(u["unit_id"])
        if uid in units:
            raise unprocessable("DUPLICATE_UNIT", "A unit is listed twice")
        s = u.get("start") or start
        e = last_night(kind, u.get("end")) if u.get("end") else until
        _within(s, e, start, until, "Unit")
        units[uid] = {"unit_id": uid, "start": s.isoformat(), "end": e.isoformat() if e else None}

    def in_units(entry: Dict[str, Any]) -> Optional[str]:
        uid = str(entry["unit_id"]) if entry.get("unit_id") else None
        if uid and uid not in units:
            raise unprocessable("UNIT_NOT_IN_AGREEMENT", "A charge names a unit that is not part of the agreement")
        return uid

    charges = []
    for c in v["charges"]:
        uid = in_units(c)
        if c["charge_code"] == "RENT" and (uid is None or c["amount"] <= 0):
            raise unprocessable("RENT_REQUIRED", "Rent needs a unit and an amount above zero. Use a rent-free period for days without rent.", "ថ្លៃជួលត្រូវមានបន្ទប់ និងចំនួនធំជាងសូន្យ")
        if v["proration_method"] == "DAILY_RATE" and c["frequency"] in MONTHS and c.get("daily_rate") is None:
            raise unprocessable("DAILY_RATE_REQUIRED", "This proration method needs a daily rate on every charge")
        since, to = (date.fromisoformat(units[uid]["start"]), units[uid]["end"] and date.fromisoformat(units[uid]["end"])) if uid else (start, until)
        s, e = c.get("start") or since, last_night(kind, c["end"]) if c.get("end") else to
        _within(s, e, since, to, "Charge")
        charges.append(json_safe({**c, "unit_id": uid, "start": s, "end": e}))
    await check_charge_codes(db, company_id, charges)
    pricing = {"charges": charges, "escalations": [json_safe({**x, "unit_id": in_units(x)}) for x in v["escalations"]],
               "promotions": [json_safe({**x, "unit_id": in_units(x)}) for x in v["promotions"]], "rent_free": [json_safe({**x, "unit_id": in_units(x)}) for x in v["rent_free"]]}
    for x in pricing["escalations"]:
        _within(date.fromisoformat(x["effective_from"]), until, start, until, "Rent increase")
    for x in pricing["promotions"] + pricing["rent_free"]:
        _within(date.fromisoformat(x["start"]), date.fromisoformat(x["end"]), start, until, "Promotion or rent-free period")
    lines = build_lines(pricing, units_minor)
    if overlapping(lines):
        raise unprocessable("OVERLAPPING_CHARGES", "The same charge of a unit has two amounts for the same days", "ថ្លៃដដែលរបស់បន្ទប់មួយមានចំនួនពីរសម្រាប់ថ្ងៃដដែល")
    fields = {k: v[k] for k in VERSION_FIELDS if k not in ("units", "pricing")}
    return {**fields, "late_fee_rule": json_safe(v["late_fee_rule"]), "units": list(units.values()), "pricing": pricing}, lines


def fields_of(version: AgreementVersion) -> Dict[str, Any]:
    return {k: getattr(version, k) for k in VERSION_FIELDS}


def missing_fields(v: Dict[str, Any], parties: Iterable[Dict[str, Any]]) -> List[str]:
    """Names of what is still empty, in the words of the form."""
    roles = [p["role"] for p in parties]
    have = {
        "end_date": v["end_date"], "deposit_required": Decimal(v["deposit_required"]) > 0 or (v["terms"].get("no_deposit_reason") or "").strip(),
        "guarantor": "GUARANTOR" in roles, **{k: (v["terms"].get(k) or "").strip() for k in ("renewal_terms", "escalation_terms", "service_charges", "tax_treatment")},
    }
    gaps = [k for k in REQUIRED[v["agreement_type"]] if not have[k]]
    if roles.count("PRIMARY") != 1:
        gaps.insert(0, "primary_tenant")
    if not v["units"]:
        gaps.append("units")
    rented = {c["unit_id"] for c in v["pricing"]["charges"] if c["charge_code"] == "RENT"}
    gaps += ["rent"] if any(u["unit_id"] not in rented for u in v["units"]) else []
    return gaps


def held(v: Dict[str, Any]) -> Dict[uuid.UUID, tuple[date, Optional[date]]]:
    return {uuid.UUID(u["unit_id"]): (date.fromisoformat(u["start"]), date.fromisoformat(u["end"]) if u["end"] else None) for u in v["units"]}


# ------------------------------------------------------------------------------- approval routing (FR-AGR-006)
async def _convert(db: AsyncSession, company_id: uuid.UUID, amount: Decimal, source: str, target: str) -> Decimal:
    if source == target or not amount:
        return amount
    q = select(ExchangeRate).where(ExchangeRate.company_id == company_id, ExchangeRate.effective_date <= date.today(), or_(
        and_(ExchangeRate.from_currency == source, ExchangeRate.to_currency == target), and_(ExchangeRate.from_currency == target, ExchangeRate.to_currency == source)))
    rate = (await db.execute(q.order_by(ExchangeRate.effective_date.desc()).limit(1))).scalar_one_or_none()
    if rate is None:
        raise unprocessable("RATE_MISSING", f"Enter an exchange rate between {source} and {target} first", "សូមបញ្ចូលអត្រាប្តូរប្រាក់ជាមុនសិន")
    return amount * rate.rate if rate.from_currency == source else amount / rate.rate


def _pct_below(amount: Decimal, reference: Decimal) -> Decimal:
    if reference <= 0 or amount >= reference:
        return Decimal("0")
    return ((reference - amount) / reference * 100).quantize(Decimal("0.01"), rounding=ROUND_UP)


async def review(db: AsyncSession, company_id: uuid.UUID, currency: str, v: Dict[str, Any], lines: List[Line], tenant_ids: Iterable[uuid.UUID],
                 before: Optional[Dict[str, Any]] = None, before_lines: Iterable[Line] = (), since: Optional[date] = None) -> Dict[str, Any]:
    """The largest discount and the special conditions that need the General Manager. `before` is set for an amendment."""
    units = {str(u.id): u for u in (await db.execute(select(RentableUnit).where(RentableUnit.id.in_(held(v))))).scalars()}
    discount, reasons = Decimal("0"), []
    earlier = [x for x in before_lines if x.charge_code == "RENT"]
    for ln in lines:
        if ln.charge_code != "RENT" or ln.kind == "RENT_FREE" or (since and ln.end and ln.end < since):
            continue
        same = next((x for x in earlier if x.unit_id == ln.unit_id and x.start <= max(ln.start, since or ln.start) and (x.end is None or x.end >= max(ln.start, since or ln.start))), None)
        if same and same.amount == ln.amount and same.frequency == ln.frequency:
            continue  # this price was approved before
        u = units[ln.unit_id]
        base = yearly(await _convert(db, company_id, await us.price_on(db, u, date.today()), u.currency, currency), u.price_period)
        discount = max(discount, _pct_below(yearly(ln.amount, ln.frequency), base))
        if same and same.kind != "RENT_FREE":
            discount = max(discount, _pct_below(yearly(ln.amount, ln.frequency), yearly(same.amount, same.frequency)))
    usual = sum([await _convert(db, company_id, u.default_deposit, u.currency, currency) for u in units.values()], Decimal("0"))
    floor = min(usual, Decimal(before["deposit_required"])) if before else usual
    if Decimal(v["deposit_required"]) < floor:
        reasons.append("DEPOSIT_BELOW_DEFAULT")
    if v["pricing"]["rent_free"] and (not before or before["pricing"]["rent_free"] != v["pricing"]["rent_free"]):
        reasons.append("RENT_FREE_PERIOD")
    if v["end_date"] and (not before or v["end_date"] != before["end_date"]):
        s, e = v["start_date"], v["end_date"] + timedelta(days=1)
        if (e.year - s.year) * 12 + e.month - s.month - (e.day < s.day) > LONG_TERM_MONTHS:
            reasons.append("LONG_TERM")
    if (await db.execute(select(Tenant.id).where(Tenant.id.in_(list(tenant_ids)), Tenant.status == "FLAGGED").limit(1))).first():
        reasons.append("TENANT_FLAGGED")
    known = {(c["unit_id"], c["charge_code"], c["frequency"]) for c in before["pricing"]["charges"]} if before else set()
    if any(c["frequency"] in CUSTOM and (c["unit_id"], c["charge_code"], c["frequency"]) not in known for c in v["pricing"]["charges"]):
        reasons.append("CUSTOM_BILLING_PERIOD")
    return {"discount_pct": str(discount), "reasons": reasons, "approver_roles": ["GM", "OWNER"] if reasons else ["PROPMGR", "GM", "OWNER"]}


# ------------------------------------------------------------------------------- reading
async def version_of(db: AsyncSession, a: RentalAgreement) -> AgreementVersion:
    return (await db.execute(select(AgreementVersion).where(AgreementVersion.id == a.current_version_id))).scalar_one()


async def lines_of(db: AsyncSession, version: AgreementVersion, currency: str) -> List[Line]:
    return build_lines(version.pricing, await minor_units(db, currency))


async def preview(db: AsyncSession, a: RentalAgreement, count: int = 12) -> List[Bill]:
    """The next billing periods: from today for a running agreement, else from its start."""
    v = await version_of(db, a)
    executed = (await db.execute(select(AgreementVersion).where(AgreementVersion.agreement_id == a.id, AgreementVersion.version_status.in_(("EXECUTED", "SUPERSEDED"))).order_by(AgreementVersion.version_no))).scalars()
    due = [(x.effective_from, x.due_day) for x in executed] or [(v.effective_from, v.due_day)]
    return bills(await lines_of(db, v, a.currency), agreement_start=v.start_date, anchor=v.billing_anchor, method=v.proration_method, due_days=due,
                 minor_units=await minor_units(db, a.currency), from_date=max(date.today(), v.start_date) if a.status == "ACTIVE" else None, count=count)


async def received(db: AsyncSession, agreement_id: uuid.UUID) -> Dict[str, Decimal]:
    """What the deposit and advance rent ledgers hold for the agreement."""
    held_now = (await db.execute(select(func.sum(SecurityDeposit.balance)).where(SecurityDeposit.agreement_id == agreement_id))).scalar()
    advance = (await db.execute(select(func.sum(AdvanceRent.received - AdvanceRent.refunded)).where(AdvanceRent.agreement_id == agreement_id))).scalar()
    return {"DEPOSIT": held_now or Decimal("0"), "ADVANCE": advance or Decimal("0")}


def term_flag(a: RentalAgreement, today: Optional[date] = None) -> Optional[str]:
    """'Expiring' is only a flag (SRS 6.6); nothing ends by itself (BR-AGR-006)."""
    today = today or date.today()
    if a.status != "ACTIVE" or a.end_date is None:
        return None
    return "END_REACHED" if a.end_date < today else "EXPIRING" if a.end_date <= today + timedelta(days=EXPIRY_ALERT_DAYS) else None


async def notify_property(db: AsyncSession, prop: Property, roles: List[str], title: str, message: str, href: str, severity: str = "WARNING") -> None:
    """The manager of the property and the holders of the roles whose access covers it."""
    q = (select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).join(UserPropertyAccess, UserPropertyAccess.user_id == UserRole.user_id)
         .where(Role.code.in_(roles), UserRole.status == "ACTIVE", UserPropertyAccess.scope_id.in_([prop.id, prop.branch_id, prop.company_id])).distinct())
    users = set((await db.execute(q)).scalars())
    if prop.manager_user_id and "PROPMGR" in roles:
        users.add(prop.manager_user_id)
    for uid in users:
        db.add(Notification(user_id=uid, severity=severity, title=title[:300], message=message, href=href))


# ------------------------------------------------------------------------------- status changes
async def move(db: AsyncSession, cu: Any, a: RentalAgreement, target: str, action: str, reason: Optional[str] = None, **new: Any) -> None:
    assert_transition(TRANSITIONS, a.status, target, "Agreement")
    old, a.status = a.status, target
    a.row_version += 1
    await audit(db, cu, f"agreement.{action}", "Agreement", a.id, old={"status": old}, new={"status": target, "agreement_no": a.agreement_no, **new}, reason=reason)


async def unit_rows(db: AsyncSession, agreement_id: uuid.UUID) -> List[AgreementUnit]:
    return list((await db.execute(select(AgreementUnit).where(AgreementUnit.agreement_id == agreement_id).execution_options(populate_existing=True))).scalars())


async def set_unit_rows(db: AsyncSession, a: RentalAgreement, v: Dict[str, Any], blocking: bool, user_id: Optional[uuid.UUID]) -> None:
    """Make the unit rows match the version."""
    wanted, rows = held(v), {r.unit_id: r for r in await unit_rows(db, a.id)}
    shared = dict((await db.execute(select(RentableUnit.id, UnitType.capacity).join(UnitType, UnitType.id == RentableUnit.unit_type_id).where(RentableUnit.id.in_(wanted)))).tuples().all())
    for uid, r in rows.items():
        if uid not in wanted:
            await db.delete(r)
    left = set((await db.execute(select(MoveOut.unit_id).where(MoveOut.agreement_id == a.id))).scalars())
    for uid, (start, end) in wanted.items():
        r = rows.get(uid)
        if r is None:
            r = AgreementUnit(agreement_id=a.id, unit_id=uid, created_by=user_id)
            db.add(r)
        r.occupancy_start, r.occupancy_end, r.blocking, r.shared_capacity = start, end, blocking and uid not in left, shared[uid] > 1
    await db.flush()


async def submit(db: AsyncSession, cu: Any, a: RentalAgreement) -> Dict[str, Any]:
    """DRAFT -> PENDING_APPROVAL: checks, holds the units (BR-AGR-002) and returns the routing."""
    version = await version_of(db, a)
    v = fields_of(version)
    parties = [{"tenant_id": t.tenant_id, "role": t.role} for t in (await db.execute(select(AgreementTenant).where(AgreementTenant.agreement_id == a.id))).scalars()]
    gaps = missing_fields(v, parties)
    if gaps:
        raise unprocessable("REQUIRED_FIELDS", "Fill in before submitting: " + ", ".join(g.replace("_", " ") for g in gaps), "សូមបំពេញព័ត៌មានចាំបាច់ជាមុនសិន", {"missing": gaps})
    blocked = (await db.execute(select(Tenant.tenant_code).where(Tenant.id.in_([p["tenant_id"] for p in parties]), Tenant.status == "INACTIVE"))).scalars().all()
    if blocked:
        raise conflict("TENANT_INACTIVE", "Reactivate the tenant first: " + ", ".join(blocked), "អ្នកជួលអសកម្ម")
    wanted = held(v)
    units = await us.lock_units(db, wanted)
    await us.check_available(db, units, wanted, a.id)
    lines = await lines_of(db, version, a.currency)
    routing = await review(db, a.company_id, a.currency, v, lines, [p["tenant_id"] for p in parties])
    await set_unit_rows(db, a, v, True, cu.id)
    a.submitted_by = cu.id
    await move(db, cu, a, "PENDING_APPROVAL", "submitted", **routing)
    await us.hold(db, cu, units.values(), "Agreement submitted for approval")
    return routing


async def add_schedule(db: AsyncSession, a: RentalAgreement, version: AgreementVersion, approver: Optional[uuid.UUID]) -> None:
    """BR-PRC-001: one schedule version per agreement version."""
    s = (await db.execute(select(RentalSchedule).where(RentalSchedule.agreement_id == a.id))).scalar_one_or_none()
    if s is None:
        s = RentalSchedule(agreement_id=a.id, created_by=approver)
        db.add(s)
        await db.flush()
    sv = RentalScheduleVersion(schedule_id=s.id, agreement_version_id=version.id, version_no=version.version_no, effective_from=version.effective_from, reason=version.reason, approved_by=approver, created_by=approver)
    db.add(sv)
    await db.flush()
    for n, x in enumerate(await lines_of(db, version, a.currency), start=1):
        db.add(ScheduleChargeLine(schedule_version_id=sv.id, line_no=n, unit_id=uuid.UUID(x.unit_id) if x.unit_id else None, charge_code=x.charge_code, kind=x.kind,
                                  description=x.description or STANDARD_CHARGES.get(x.charge_code, x.charge_code), amount=x.amount, daily_rate=x.daily_rate, frequency=x.frequency,
                                  start_date=x.start, end_date=x.end, tax_code_id=uuid.UUID(x.tax_code_id) if x.tax_code_id else None))
    await db.flush()


async def approve(db: AsyncSession, cu: Any, a: RentalAgreement) -> None:
    version = await version_of(db, a)
    v = fields_of(version)
    wanted = held(v)
    units = await us.lock_units(db, wanted)
    await us.check_available(db, units, wanted, a.id)  # FR-AGR-005: again at approval
    company = await db.get(Company, a.company_id)
    prop = await db.get(Property, a.property_id)
    a.agreement_no = a.agreement_no or await next_number(db, "AGREEMENT", company, await db.get(Branch, prop.branch_id), prop.code)
    a.approved_at = utc_now()
    version.version_status, version.approved_by = "APPROVED", cu.id
    await add_schedule(db, a, version, cu.id)
    await move(db, cu, a, "APPROVED", "approved")
    await ds.request_money(db, cu, a)


async def free_units(db: AsyncSession, cu: Any, a: RentalAgreement, reason: str) -> None:
    units = await us.lock_units(db, [r.unit_id for r in await unit_rows(db, a.id)])
    for r in await unit_rows(db, a.id):
        r.blocking = False
    await us.release(db, cu, units.values(), reason)


async def withdraw_requests(db: AsyncSession, cu: Any, a: RentalAgreement, comment: str) -> None:
    for r in (await db.execute(select(ApprovalRequest).where(ApprovalRequest.entity_type == "Agreement", ApprovalRequest.entity_id == str(a.id), ApprovalRequest.status == "PENDING").with_for_update())).scalars():
        r.status, r.decided_by, r.decided_at = "CANCELLED", cu.id, utc_now()
        db.add(ApprovalHistory(request_id=r.id, user_id=cu.id, action="CANCELLED", comment=comment))


async def cancel(db: AsyncSession, cu: Any, a: RentalAgreement, reason: str) -> None:
    """FR-AGR-013. Money already received stays on record for the accountant to refund."""
    await free_units(db, cu, a, "Agreement cancelled")
    a.activation_block = None
    await ds.withdraw_requests(db, cu, a, f"Agreement cancelled: {reason}")
    funds = await received(db, a.id)
    await move(db, cu, a, "CANCELLED", "cancelled", reason, received=funds)
    if any(funds.values()):
        await notify_property(db, await db.get(Property, a.property_id), ["ACCT"], f"Cancelled agreement {a.agreement_no} has money to refund", f"Deposit {funds['DEPOSIT']}, advance {funds['ADVANCE']} {a.currency}", "/deposits")


def content_hash(version: AgreementVersion) -> str:
    return hashlib.sha256(json.dumps(json_safe(fields_of(version)), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def execute(version: AgreementVersion) -> None:
    version.content_hash, version.executed_at, version.version_status = content_hash(version), utc_now(), "EXECUTED"


async def try_activate(db: AsyncSession, cu: Any, a: RentalAgreement) -> Optional[str]:
    """SCHEDULED -> ACTIVE when the start date is here and the money arrived or was waived; else the reason why not (BR-AGR-004)."""
    v = await version_of(db, a)
    if v.start_date > date.today():
        a.activation_block = None
        return "ACTIVATION_BLOCKED_START_DATE"
    funds = await received(db, a.id)
    funds["DEPOSIT"] += await ds.carried(db, a)
    block = None
    if funds["DEPOSIT"] < v.deposit_required and not a.deposit_waived:
        block = "ACTIVATION_BLOCKED_DEPOSIT"
    elif funds["ADVANCE"] < v.advance_rent and not a.advance_waived:
        block = "ACTIVATION_BLOCKED_ADVANCE"
    if block:
        if a.activation_block != block:
            a.activation_block = block
            await audit(db, cu, "agreement.activation_blocked", "Agreement", a.id, new={"reason": block, "deposit_required": v.deposit_required, "advance_rent": v.advance_rent, **{k.lower(): x for k, x in funds.items()}})
            await notify_property(db, await db.get(Property, a.property_id), ["PROPMGR"], f"Agreement {a.agreement_no} cannot start", "The deposit has not been received" if "DEPOSIT" in block else "The advance rent has not been received", f"/agreements/{a.id}")
        return block
    a.activation_block, a.activated_at = None, utc_now()
    from app.services import lease_service as ls
    await ls.renewed(db, cu, a)
    await move(db, cu, a, "ACTIVE", "activated", start_date=v.start_date)
    await _tenants_active(db, cu, a)
    return None


async def _tenants_active(db: AsyncSession, cu: Any, a: RentalAgreement) -> None:
    q = select(Tenant).join(AgreementTenant, AgreementTenant.tenant_id == Tenant.id).where(AgreementTenant.agreement_id == a.id, AgreementTenant.role.in_(("PRIMARY", "CO_TENANT"))).with_for_update(of=Tenant)
    for t in (await db.execute(q)).scalars():
        if t.status == "FLAGGED":
            t.status_before_flag = "ACTIVE"
        elif t.status != "ACTIVE":
            old, t.status = t.status, "ACTIVE"
            t.row_version += 1
            await audit(db, cu, "tenant.status_changed", "Tenant", t.id, old={"status": old}, new={"status": "ACTIVE"}, reason=f"Agreement {a.agreement_no} is active")


# ------------------------------------------------------------------------------- amendments (FR-AGR-012, WF-12)
async def amended(db: AsyncSession, a: RentalAgreement, version: AgreementVersion, changes: Dict[str, Any], since: date) -> tuple[Dict[str, Any], List[Line]]:
    """The terms after the changes. Charges before `since` stay as they were, so the past is never rewritten."""
    old = fields_of(version)
    if since < old["start_date"] or (old["end_date"] and since > old["end_date"] and "end_date" not in changes and not changes.get("month_to_month")):
        raise unprocessable("INVALID_EFFECTIVE_DATE", "The change must start within the agreement period", "ការផ្លាស់ប្តូរត្រូវចាប់ផ្តើមក្នុងរយៈពេលកិច្ចសន្យា")
    v = json.loads(json.dumps(json_safe({"units": old["units"], "pricing": old["pricing"]})))
    v = {**old, **v, "terms": {**old["terms"], **{k: x for k, x in (changes.get("terms") or {}).items() if x is not None}}}
    for k in ("due_day", "grace_days", "notice_days", "deposit_required", "late_fee_rule"):
        if k in changes:
            v[k] = json_safe(changes[k]) if k == "late_fee_rule" else changes[k]
    kind = v["agreement_type"]
    before = last_night(kind, old["end_date"])
    if changes.get("month_to_month"):
        if kind == "SHORT_TERM":
            raise unprocessable("INVALID_CHANGE", "A short-term rental cannot become month-to-month")
        v["agreement_type"], v["end_date"] = "MONTH_TO_MONTH", None
    elif "end_date" in changes:
        if kind == "MONTH_TO_MONTH" or changes["end_date"] is None:
            raise unprocessable("INVALID_CHANGE", "Choose the conversion to month-to-month, or an end date for a fixed term")
        if changes["end_date"] < max(since, date.today()):
            raise unprocessable("INVALID_DATES", "The new end date is before the change starts. Ending an agreement early is a termination.", "ការបញ្ចប់មុនកំណត់គឺជាការបញ្ចប់កិច្ចសន្យា")
        v["end_date"] = changes["end_date"]
    after = last_night(kind, v["end_date"])

    def moved(d: Optional[str]) -> Optional[str]:
        """What ended with the agreement ends with it again; what would run past the new end is cut."""
        if d == (before.isoformat() if before else None):
            return after.isoformat() if after else None
        return min(d, after.isoformat()) if d and after else d

    if after != before:
        for x in v["units"] + v["pricing"]["charges"]:
            x["end"] = moved(x["end"])
            if x["end"] and x["start"] > x["end"]:
                raise unprocessable("INVALID_DATES", "A unit or charge would start after the new end date")

    # units
    moved_in = {str(r.unit_id) for r in await unit_rows(db, a.id) if r.moved_in_on}
    for uid in (str(x) for x in changes.get("remove_units") or []):
        entry = next((u for u in v["units"] if u["unit_id"] == uid), None)
        if entry is None:
            raise unprocessable("UNIT_NOT_IN_AGREEMENT", "The unit is not part of the agreement")
        if uid in moved_in:
            raise conflict("MOVE_OUT_INCOMPLETE", "The tenant has moved in. Complete the move-out of this unit first.", "ត្រូវបញ្ចប់ការប្រគល់បន្ទប់វិញជាមុនសិន")
        last = (since - timedelta(days=1)).isoformat()
        if entry["start"] > last:
            v["units"].remove(entry)
            v["pricing"]["charges"] = [c for c in v["pricing"]["charges"] if c["unit_id"] != uid]
        else:
            entry["end"] = last
            _close(v["pricing"], uid, None, last)
        for rules in ("escalations", "promotions", "rent_free"):
            v["pricing"][rules] = [r for r in v["pricing"][rules] if r.get("unit_id") != uid]
    for u in changes.get("add_units") or []:
        uid = str(u["unit_id"])
        if any(x["unit_id"] == uid for x in v["units"]):
            raise unprocessable("DUPLICATE_UNIT", "The unit is already part of the agreement")
        v["units"].append({"unit_id": uid, "start": since.isoformat(), "end": after.isoformat() if after else None})

    # charges
    known = {u["unit_id"]: u for u in v["units"]}
    new = [{"unit_id": None, "charge_code": "RENT", "amount": None, **json_safe(c)} for c in changes.get("charges") or []]
    await check_charge_codes(db, a.company_id, new)
    for c in new:
        uid = c.get("unit_id")
        if uid and uid not in known:
            raise unprocessable("UNIT_NOT_IN_AGREEMENT", "A charge names a unit that is not part of the agreement")
        if c["charge_code"] == "RENT" and (not uid or c["amount"] is None or Decimal(c["amount"]) <= 0):
            raise unprocessable("RENT_REQUIRED", "Rent needs a unit and an amount above zero", "ថ្លៃជួលត្រូវមានបន្ទប់ និងចំនួនធំជាងសូន្យ")
        current = next((x for x in v["pricing"]["charges"] if x["unit_id"] == uid and x["charge_code"] == c["charge_code"] and (x["end"] is None or x["end"] >= since.isoformat())), None)
        if current is None and c["amount"] is None:
            raise unprocessable("INVALID_CHANGE", "There is no such charge to end")
        _close(v["pricing"], uid, c["charge_code"], (since - timedelta(days=1)).isoformat())
        if c["amount"] is not None:
            merged = {**(current or {"description": None, "tax_code_id": None, "daily_rate": None, "frequency": "MONTHLY"}), **{k: x for k, x in c.items() if x is not None}}
            if v["proration_method"] == "DAILY_RATE" and c.get("daily_rate") is None and merged["frequency"] in MONTHS:
                raise unprocessable("DAILY_RATE_REQUIRED", "This proration method needs a daily rate on every charge")
            v["pricing"]["charges"].append({**merged, "unit_id": uid, "start": since.isoformat(), "end": known[uid]["end"] if uid else after.isoformat() if after else None})
    if any(u["unit_id"] not in {c["unit_id"] for c in v["pricing"]["charges"] if c["charge_code"] == "RENT"} for u in v["units"]):
        raise unprocessable("RENT_REQUIRED", "Every unit needs a rent", "បន្ទប់នីមួយៗត្រូវមានថ្លៃជួល")
    if json_safe(v) == json_safe(old):
        raise unprocessable("NO_CHANGES", "Nothing would change", "គ្មានអ្វីផ្លាស់ប្តូរទេ")
    lines = build_lines(v["pricing"], await minor_units(db, a.currency))
    if overlapping(lines):
        raise unprocessable("OVERLAPPING_CHARGES", "The same charge of a unit has two amounts for the same days", "ថ្លៃដដែលរបស់បន្ទប់មួយមានចំនួនពីរសម្រាប់ថ្ងៃដដែល")
    return v, lines


def _close(pricing: Dict[str, Any], unit_id: Optional[str], code: Optional[str], last: str) -> None:
    """End the matching charges on `last`; those that would start later disappear."""
    kept = []
    for c in pricing["charges"]:
        if c["unit_id"] == unit_id and code in (None, c["charge_code"]):
            if c["start"] > last:
                continue
            if c["end"] is None or c["end"] > last:
                c["end"] = last
        kept.append(c)
    pricing["charges"] = kept


async def impact(db: AsyncSession, a: RentalAgreement, version: AgreementVersion, v: Dict[str, Any], lines: List[Line], since: date) -> Dict[str, Any]:
    """What the next 12 periods cost before and after (WF-12 impact preview)."""
    units = await minor_units(db, a.currency)

    def upcoming(ls: List[Line], due_day: int) -> Dict[str, Decimal]:
        made = bills(ls, agreement_start=version.start_date, anchor=version.billing_anchor, method=version.proration_method, due_days=[(version.start_date, due_day)], minor_units=units, from_date=since)
        out: Dict[str, Decimal] = {}
        for b in made:
            out[b.period_end.isoformat()] = out.get(b.period_end.isoformat(), Decimal("0")) + b.total
        return out

    old, new = upcoming(await lines_of(db, version, a.currency), version.due_day), upcoming(lines, v["due_day"])
    ends = sorted(set(old) | set(new))[:12]
    return {"periods": [{"period_end": e, "before": str(old.get(e, Decimal("0"))), "after": str(new.get(e, Decimal("0")))} for e in ends],
            "before_total": str(sum((old.get(e, Decimal("0")) for e in ends), Decimal("0"))), "after_total": str(sum((new.get(e, Decimal("0")) for e in ends), Decimal("0"))),
            "deposit_before": str(version.deposit_required), "deposit_after": str(v["deposit_required"]), "retroactive": since < date.today()}


async def check_amended_units(db: AsyncSession, a: RentalAgreement, v: Dict[str, Any]) -> Dict[uuid.UUID, RentableUnit]:
    """Only new units and longer periods need room."""
    rows, wanted = {r.unit_id: r for r in await unit_rows(db, a.id)}, held(v)
    units = await us.lock_units(db, set(wanted) | set(rows))
    conflicts: List[Dict[str, Any]] = []
    for uid, (start, end) in wanted.items():
        r = rows.get(uid)
        if r is None:
            await us.check_available(db, units, {uid: (start, end)}, a.id)
        elif r.occupancy_end != end or r.occupancy_start != start:
            conflicts += await us.find_conflicts(db, units[uid], start, end, a.id)
    if conflicts:
        raise us.not_available(conflicts)
    return units


async def apply_amendment(db: AsyncSession, cu: Any, a: RentalAgreement, am: AgreementAmendment, changes: Dict[str, Any], requested_by: uuid.UUID) -> None:
    current = await version_of(db, a)
    if current.id != am.from_version_id:
        raise conflict("AMENDMENT_OUTDATED", "The agreement changed after this amendment was prepared", "កិច្ចសន្យាបានផ្លាស់ប្តូរក្រោយពេលរៀបចំវិសោធនកម្មនេះ")
    v, _ = await amended(db, a, current, changes, am.effective_from)
    units = await check_amended_units(db, a, v)
    gone = {r.unit_id for r in await unit_rows(db, a.id)} - set(held(v))
    new = AgreementVersion(agreement_id=a.id, version_no=current.version_no + 1, **v, effective_from=am.effective_from, reason=am.reason, approved_by=cu.id, sign_method="AMENDMENT",
                           signed_on=date.today(), signatory=current.signatory, created_by=requested_by)
    db.add(new)
    await db.flush()
    execute(new)
    current.version_status = "SUPERSEDED"
    await set_unit_rows(db, a, v, True, cu.id)
    a.current_version_id, a.agreement_type, a.start_date, a.end_date, a.term_alert = new.id, v["agreement_type"], v["start_date"], v["end_date"], None
    a.row_version += 1
    am.status, am.to_version_id = "APPROVED", new.id
    await add_schedule(db, a, new, cu.id)
    old = fields_of(current)
    changed = [k for k in VERSION_FIELDS if json_safe(old[k]) != json_safe(v[k])]
    await audit(db, cu, "agreement.amended", "Agreement", a.id, old={"version": current.version_no, **{k: old[k] for k in changed}},
                new={"version": new.version_no, "effective_from": am.effective_from, **{k: v[k] for k in changed}}, reason=am.reason)
    await us.hold(db, cu, [units[u] for u in held(v)], f"Agreement {a.agreement_no} amended")
    await us.release(db, cu, [units[u] for u in gone], f"Agreement {a.agreement_no} amended")
    await db.flush()
    await ds.request_money(db, cu, a)  # a higher deposit is asked for as a top-up


# ------------------------------------------------------------------------------- daily job
async def run_agreement_jobs(db: AsyncSession) -> Dict[str, int]:
    """Start agreements whose day has come and flag those near or past their end. Safe to run any number of times."""
    from app.services.messaging import raise_event
    done = {"activated": 0, "blocked": 0, "flagged": 0}
    ids = (await db.execute(select(RentalAgreement.id).where(RentalAgreement.status == "SCHEDULED", RentalAgreement.start_date <= date.today()))).scalars().all()
    for aid in ids:
        a = (await db.execute(select(RentalAgreement).where(RentalAgreement.id == aid).with_for_update())).scalar_one()
        if a.status == "SCHEDULED":
            done["blocked" if await try_activate(db, None, a) else "activated"] += 1
        await db.commit()
    steps = sorted({int(n) for n in await option(db, "renewal_alert_days")} | {EXPIRY_ALERT_DAYS})
    soon = date.today() + timedelta(days=steps[-1])
    for a in (await db.execute(select(RentalAgreement).where(RentalAgreement.status == "ACTIVE", RentalAgreement.end_date <= soon).with_for_update())).scalars().all():
        flag = "END_REACHED" if a.end_date < date.today() else next(f"DAYS_{n}" for n in steps if a.end_date <= date.today() + timedelta(days=n))
        if a.term_alert != flag:
            a.term_alert = flag
            prop = await db.get(Property, a.property_id)
            await raise_event(db, "AGREEMENT_EXPIRY", f"{a.id}:{a.end_date}:{flag}", {"number": a.agreement_no, "date": f"{a.end_date:%d/%m/%Y}", "property": (prop.name_en, prop.name_km)}, tenant_id=a.primary_tenant_id, prop=prop, href=f"/agreements/{a.id}", tenant_href="/portal", severity="WARNING")
            done["flagged"] += 1
    for u in (await db.execute(select(RentableUnit).where(RentableUnit.status == "RESERVED").with_for_update())).scalars().all():
        await us.release(db, None, [u], "No agreement holds this unit any more")
    await db.commit()
    return done

