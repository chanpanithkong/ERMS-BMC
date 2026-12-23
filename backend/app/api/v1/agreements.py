"""Rental agreements (FR-AGR-001..015) with their rental schedules (FR-PRC-001..012, without invoices)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import AfterValidator, Field, model_validator
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.org import LateFeeRule, check_currency, effective_rental_defaults
from app.api.v1.properties import scoped_property
from app.api.v1.tenants import scoped_tenant
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, unprocessable
from app.models.agreement import (
    AgreementAmendment, AgreementFund, AgreementTenant, AgreementUnit, AgreementVersion, RentalAgreement, RentalSchedule, RentalScheduleVersion, ScheduleChargeLine,
)
from app.models.auth import ApprovalHistory, ApprovalRequest, User
from app.models.document import Attachment
from app.models.inspection import Inspection
from app.models.org import FeeCode, TaxCode
from app.models.property import Property
from app.models.tenant import Tenant
from app.models.unit import RentableUnit
from app.schemas.common import StrictModel, ok
from app.services import agreement_service as ag
from app.services import unit_service as us
from app.services.agreement_document import render_agreement
from app.services.approval_service import create_request, decide, on_decision
from app.services.billing import Bill, Line, bills
from app.services.common import apply_sort, audit, check_version, deny_as_missing, json_safe, like, paginate, row
from app.services.document_service import store_generated

router = APIRouter(tags=["Agreements"])

Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2), AfterValidator(lambda v: v.quantize(Decimal("0.01")))]
Frequency = Literal["DAILY", "WEEKLY", "MONTHLY", "QUARTERLY", "ANNUAL"]
ChargeCode = Annotated[str, Field(min_length=1, max_length=30, pattern=r"^[A-Z0-9][A-Z0-9._/-]*$")]
Text = Annotated[Optional[str], Field(max_length=4000)]
Reason = Annotated[str, Field(min_length=3, max_length=1000)]


# ------------------------------------------------------------------------------- request bodies
class Party(StrictModel):
    tenant_id: uuid.UUID
    role: Literal["PRIMARY", "CO_TENANT", "GUARANTOR", "AUTHORISED_CONTACT"]
    responsibilities: Optional[str] = Field(default=None, max_length=500)


class UnitIn(StrictModel):
    unit_id: uuid.UUID
    start: Optional[date] = None
    end: Optional[date] = None


class ChargeIn(StrictModel):
    unit_id: Optional[uuid.UUID] = None
    charge_code: ChargeCode
    amount: Money
    frequency: Frequency = "MONTHLY"
    start: Optional[date] = None
    end: Optional[date] = None
    daily_rate: Optional[Money] = None
    tax_code_id: Optional[uuid.UUID] = None
    description: Optional[str] = Field(default=None, max_length=200)


class RuleIn(StrictModel):
    unit_id: Optional[uuid.UUID] = None  # None = every unit
    charge_code: ChargeCode = "RENT"


class Priced(RuleIn):
    method: Literal["PERCENT", "FIXED", "NEW_AMOUNT"]
    value: Money

    @model_validator(mode="after")
    def _percent(self):
        if self.method == "PERCENT" and self.value > 100:
            raise ValueError("Use at most 100 percent")
        return self


class EscalationIn(Priced):
    effective_from: date


class PeriodIn(RuleIn):
    start: date
    end: date
    description: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _dates(self):
        if self.end < self.start:
            raise ValueError("The end date is before the start date")
        return self


class PromotionIn(PeriodIn, Priced):
    pass


class TermsIn(StrictModel):
    """Texts of the contract. The system stores them; whether they are lawful needs a legal review (V-01)."""

    renewal_terms: Text = None
    escalation_terms: Text = None
    utility_arrangements: Text = None
    maintenance_responsibilities: Text = None
    service_charges: Text = None
    tax_treatment: Text = None
    fit_out: Text = None
    no_deposit_reason: Text = None
    other_terms: Text = None


class AgreementBody(StrictModel):
    property_id: uuid.UUID
    agreement_type: Literal["FIXED_TERM", "MONTH_TO_MONTH", "SHORT_TERM", "COMMERCIAL"]
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    parties: List[Party] = Field(default_factory=list, max_length=30)
    units: List[UnitIn] = Field(..., min_length=1, max_length=100)
    start_date: date
    end_date: Optional[date] = None
    due_day: Optional[int] = Field(default=None, ge=1, le=31)
    grace_days: Optional[int] = Field(default=None, ge=0, le=60)
    notice_days: Optional[int] = Field(default=None, ge=0, le=365)
    proration_method: Optional[Literal["ACTUAL_DAYS", "DAYS_30", "DAILY_RATE"]] = None
    billing_anchor: Optional[Literal["CALENDAR", "ANNIVERSARY"]] = None
    deposit_required: Money = Decimal("0.00")
    advance_rent: Money = Decimal("0.00")
    late_fee_rule: Optional[LateFeeRule] = None
    terms: TermsIn = Field(default_factory=TermsIn)
    charges: List[ChargeIn] = Field(default_factory=list, max_length=300)
    escalations: List[EscalationIn] = Field(default_factory=list, max_length=100)
    promotions: List[PromotionIn] = Field(default_factory=list, max_length=100)
    rent_free: List[PeriodIn] = Field(default_factory=list, max_length=100)
    internal_notes: Optional[str] = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def _parties(self):
        seen = {p.tenant_id for p in self.parties}
        if len(seen) != len(self.parties):
            raise ValueError("A tenant is listed twice")
        if sum(p.role == "PRIMARY" for p in self.parties) > 1:
            raise ValueError("Only one primary tenant is allowed")
        return self


class CommentBody(StrictModel):
    comment: Optional[str] = Field(default=None, max_length=1000)


class DecisionBody(StrictModel):
    decision: Literal["APPROVE", "RETURN"]
    comment: Optional[str] = Field(default=None, max_length=1000)


class DocumentBody(StrictModel):
    language: Literal["EN", "KM", "BILINGUAL"]


class SignBody(StrictModel):
    method: Literal["SIGNED_COPY", "ACKNOWLEDGEMENT"]
    signed_on: date
    signatory: str = Field(..., min_length=2, max_length=150)
    attachment_id: Optional[uuid.UUID] = None


class FundBody(StrictModel):
    kind: Literal["DEPOSIT", "ADVANCE"]
    amount: Money
    received_on: date
    reference: str = Field(..., min_length=2, max_length=80)


class ReasonBody(StrictModel):
    reason: Reason


class WaiverBody(ReasonBody):
    deposit: bool = False
    advance: bool = False


class AmendCharge(StrictModel):
    """The new amount of a charge from the effective date; no amount ends the charge."""

    unit_id: Optional[uuid.UUID] = None
    charge_code: ChargeCode = "RENT"
    amount: Optional[Money] = None
    frequency: Optional[Frequency] = None
    daily_rate: Optional[Money] = None
    tax_code_id: Optional[uuid.UUID] = None
    description: Optional[str] = Field(default=None, max_length=200)


class AmendUnit(StrictModel):
    unit_id: uuid.UUID


class Changes(StrictModel):
    charges: List[AmendCharge] = Field(default_factory=list, max_length=300)
    end_date: Optional[date] = None
    month_to_month: bool = False
    due_day: int = Field(default=None, ge=1, le=31)
    grace_days: int = Field(default=None, ge=0, le=60)
    notice_days: int = Field(default=None, ge=0, le=365)
    deposit_required: Money = None  # type: ignore[assignment]
    late_fee_rule: Optional[LateFeeRule] = None
    terms: Optional[TermsIn] = None
    add_units: List[AmendUnit] = Field(default_factory=list, max_length=50)
    remove_units: List[uuid.UUID] = Field(default_factory=list, max_length=50)


class AmendBody(ReasonBody):
    changes: Changes
    effective_from: date
    retroactive: bool = False  # must be set when the change starts in the past (BR-PRC-004)


# ------------------------------------------------------------------------------- helpers
async def scoped_agreement(db: AsyncSession, cu: CurrentUser, agreement_id: uuid.UUID, lock: bool = False) -> RentalAgreement:
    stmt = select(RentalAgreement).where(RentalAgreement.id == agreement_id, RentalAgreement.property_id.in_(select(Property.id).where(cu.property_filter())))
    a = (await db.execute(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)).scalar_one_or_none()
    if a is None:
        raise await deny_as_missing(db, cu, "Agreement", agreement_id, "Agreement")
    return a


def _state(a: RentalAgreement, *allowed: str) -> None:
    if a.status not in allowed:
        raise conflict("INVALID_STATE_TRANSITION", f"This is not possible while the agreement is {a.status}", "មិនអាចធ្វើបានក្នុងស្ថានភាពបច្ចុប្បន្ននៃកិច្ចសន្យា",
                       {"current": a.status, "allowed_from": list(allowed)})


def _line(x: Line) -> Dict[str, Any]:
    return json_safe({"unit_id": x.unit_id, "charge_code": x.charge_code, "kind": x.kind, "description": x.description or ag.STANDARD_CHARGES.get(x.charge_code, x.charge_code), "amount": x.amount,
                      "frequency": x.frequency, "start_date": x.start, "end_date": x.end})


def _bill(b: Bill) -> Dict[str, Any]:
    return json_safe({"period_start": b.period_start, "period_end": b.period_end, "due_date": b.due_date, "total": b.total,
                      "items": [{**_line(i.line), "amount": i.amount, "full_amount": i.line.amount, "from": i.period_start, "to": i.period_end, "days": i.days, "prorated": i.prorated} for i in b.items]})


async def _values(db: AsyncSession, cu: CurrentUser, p: AgreementBody) -> tuple[Property, Dict[str, Any], List[Line]]:
    """Check the references of a draft and compose its version."""
    prop = await scoped_property(db, cu, p.property_id)
    if prop.status != "ACTIVE":
        raise unprocessable("PROPERTY_INACTIVE", "The property is not active")
    await check_currency(db, p.currency)
    ids = {u.unit_id for u in p.units}
    found = set((await db.execute(select(RentableUnit.id).where(RentableUnit.id.in_(ids), RentableUnit.property_id == prop.id, RentableUnit.status != "RETIRED"))).scalars())
    if ids - found:
        raise unprocessable("INVALID_UNIT", "Choose units of this property", "សូមជ្រើសរើសបន្ទប់របស់អចលនទ្រព្យនេះ")
    for party in p.parties:
        t = await scoped_tenant(db, cu, party.tenant_id)
        if t.company_id != prop.company_id:
            raise unprocessable("OTHER_COMPANY", "The tenant belongs to another company")
    d = await effective_rental_defaults(db, prop.company_id, prop.id)
    v = p.model_dump()
    v["terms"] = p.terms.model_dump(exclude_none=True)
    for key, fallback in (("due_day", 5), ("grace_days", 5), ("notice_days", 30), ("proration_method", "ACTUAL_DAYS")):
        if v[key] is None:
            v[key] = getattr(d, key) if d else fallback
    v["billing_anchor"] = v["billing_anchor"] or ("ANNIVERSARY" if p.agreement_type == "SHORT_TERM" else "CALENDAR")  # D-02 default
    if "late_fee_rule" not in p.model_fields_set and d:
        v["late_fee_rule"] = d.late_fee_rule
    if not p.charges:
        v["charges"] = []
    fields, lines = await ag.compose(db, prop.company_id, v, await ag.minor_units(db, p.currency))
    return prop, fields, lines


async def _save_draft(db: AsyncSession, cu: CurrentUser, a: RentalAgreement, version: AgreementVersion, p: AgreementBody, fields: Dict[str, Any]) -> None:
    for k, x in fields.items():
        setattr(version, k, x)
    version.effective_from = fields["start_date"]
    a.agreement_type, a.currency, a.start_date, a.end_date, a.internal_notes, a.property_id = p.agreement_type, p.currency, p.start_date, p.end_date, p.internal_notes, p.property_id
    a.primary_tenant_id = next((x.tenant_id for x in p.parties if x.role == "PRIMARY"), None)
    await db.flush()
    await ag.set_unit_rows(db, a, fields, False, cu.id)
    for t in (await db.execute(select(AgreementTenant).where(AgreementTenant.agreement_id == a.id))).scalars():
        await db.delete(t)
    await db.flush()
    db.add_all(AgreementTenant(agreement_id=a.id, created_by=cu.id, **x.model_dump()) for x in p.parties)
    await db.flush()


async def _list_rows(db: AsyncSession, rows: List[RentalAgreement]) -> List[Dict[str, Any]]:
    ids = [r.id for r in rows]
    tenants = {t.id: t for t in (await db.execute(select(Tenant).where(Tenant.id.in_({r.primary_tenant_id for r in rows if r.primary_tenant_id})))).scalars()}
    props = {p.id: p for p in (await db.execute(select(Property).where(Property.id.in_({r.property_id for r in rows})))).scalars()}
    units: Dict[uuid.UUID, List[str]] = {}
    for aid, code in (await db.execute(select(AgreementUnit.agreement_id, RentableUnit.code).join(RentableUnit, RentableUnit.id == AgreementUnit.unit_id).where(AgreementUnit.agreement_id.in_(ids)).order_by(RentableUnit.code))).all():
        units.setdefault(aid, []).append(code)
    out = []
    for r in rows:
        t = tenants.get(r.primary_tenant_id)
        out.append({**row(r, "internal_notes", "submitted_by"), "tenant_code": t.tenant_code if t else None, "tenant_en": t.name_en if t else None, "tenant_km": t.name_km if t else None,
                    "property_code": props[r.property_id].code, "property_name_en": props[r.property_id].name_en, "property_name_km": props[r.property_id].name_km,
                    "units": units.get(r.id, []), "term_flag": ag.term_flag(r)})
    return out


# ------------------------------------------------------------------------------- list, preview, draft
@router.get("/agreements")
async def list_agreements(
    q: Optional[str] = None, status: Optional[str] = None, agreement_type: Optional[str] = None, branch_id: Optional[uuid.UUID] = None, property_id: Optional[uuid.UUID] = None,
    tenant_id: Optional[uuid.UUID] = None, unit_id: Optional[uuid.UUID] = None, flag: Optional[Literal["EXPIRING", "END_REACHED", "BLOCKED"]] = None, sort: Optional[str] = None, page: int = 1, page_size: int = 25,
    cu: CurrentUser = Depends(require_permission("agreements", "view")), db: AsyncSession = Depends(get_db),
):
    stmt = select(RentalAgreement).where(RentalAgreement.property_id.in_(select(Property.id).where(cu.property_filter(), Property.branch_id == branch_id if branch_id else True)))
    if q:
        text = like(q)
        stmt = stmt.where(or_(
            RentalAgreement.agreement_no.ilike(text, escape="\\"),
            exists().where(AgreementTenant.agreement_id == RentalAgreement.id, Tenant.id == AgreementTenant.tenant_id, or_(*(c.ilike(text, escape="\\") for c in (Tenant.tenant_code, Tenant.name_en, Tenant.name_km)))),
            exists().where(AgreementUnit.agreement_id == RentalAgreement.id, RentableUnit.id == AgreementUnit.unit_id, RentableUnit.code.ilike(text, escape="\\"))))
    for column, value in ((RentalAgreement.status, status), (RentalAgreement.agreement_type, agreement_type), (RentalAgreement.property_id, property_id)):
        if value:
            stmt = stmt.where(column == value)
    if tenant_id:
        stmt = stmt.where(exists().where(AgreementTenant.agreement_id == RentalAgreement.id, AgreementTenant.tenant_id == tenant_id))
    if unit_id:
        stmt = stmt.where(exists().where(AgreementUnit.agreement_id == RentalAgreement.id, AgreementUnit.unit_id == unit_id))
    if flag == "BLOCKED":
        stmt = stmt.where(RentalAgreement.activation_block.is_not(None))
    elif flag:
        stmt = stmt.where(expiring_filter() if flag == "EXPIRING" else and_(RentalAgreement.status == "ACTIVE", RentalAgreement.end_date < date.today()))
    stmt = apply_sort(stmt, RentalAgreement, sort, ("agreement_no", "status", "start_date", "end_date", "created_at"))
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok(await _list_rows(db, rows), page=page, page_size=page_size, total=total)


def expiring_filter():
    return and_(RentalAgreement.status == "ACTIVE", RentalAgreement.end_date >= date.today(), RentalAgreement.end_date <= date.today() + timedelta(days=ag.EXPIRY_ALERT_DAYS))


@router.get("/agreements/options")
async def agreement_options(property_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("agreements", "create")), db: AsyncSession = Depends(get_db)):
    """What the form needs: rental defaults, charge codes and active tax codes of the company."""
    prop = await scoped_property(db, cu, property_id)
    d = await effective_rental_defaults(db, prop.company_id, prop.id)
    fees = (await db.execute(select(FeeCode).where(FeeCode.company_id == prop.company_id, FeeCode.is_active.is_(True)).order_by(FeeCode.code))).scalars()
    taxes = (await db.execute(select(TaxCode).where(TaxCode.company_id == prop.company_id, TaxCode.status == "ACTIVE").order_by(TaxCode.code))).scalars()
    return ok({"defaults": row(d) if d else None, "charges": [{"code": c, "name_en": n, "name_km": None} for c, n in ag.STANDARD_CHARGES.items()] + [{"code": f.code, "name_en": f.name_en, "name_km": f.name_km} for f in fees],
               "tax_codes": [{"id": str(t.id), "code": t.code, "name_en": t.name_en, "name_km": t.name_km} for t in taxes]})


async def _assess(db: AsyncSession, cu: CurrentUser, prop: Property, currency: str, v: Dict[str, Any], lines: List[Line], parties: List[Dict[str, Any]], exclude: Optional[uuid.UUID]) -> Dict[str, Any]:
    conflicts = []
    units = {u.id: u for u in (await db.execute(select(RentableUnit).where(RentableUnit.id.in_(ag.held(v))))).scalars()}
    for uid, (start, end) in ag.held(v).items():
        if units[uid].status in ("UNAVAILABLE", "UNDER_MAINTENANCE", "RETIRED"):
            conflicts.append({"unit_code": units[uid].code, "agreement_id": None, "agreement_no": None, "status": units[uid].status, "start": start.isoformat(), "end": None})
        for c in await us.find_conflicts(db, units[uid], start, end, exclude):
            conflicts.append(c)
    return {"missing": ag.missing_fields(v, parties), "conflicts": conflicts, **await ag.review(db, prop.company_id, currency, v, lines, [p["tenant_id"] for p in parties])}


@router.post("/agreements/preview")
async def preview_draft(payload: AgreementBody, agreement_id: Optional[uuid.UUID] = None, cu: CurrentUser = Depends(require_permission("agreements", "create")), db: AsyncSession = Depends(get_db)):
    """FR-PRC-012: next 12 billing periods, availability and what the approver will look at. Saves nothing."""
    prop, v, lines = await _values(db, cu, payload)
    made = bills(lines, agreement_start=v["start_date"], anchor=v["billing_anchor"], method=v["proration_method"], due_days=[(v["start_date"], v["due_day"])], minor_units=await ag.minor_units(db, payload.currency)) if lines else []
    return ok({"lines": [_line(x) for x in lines], "bills": [_bill(b) for b in made], **await _assess(db, cu, prop, payload.currency, v, lines, [p.model_dump() for p in payload.parties], agreement_id)})


@router.post("/agreements", status_code=201)
async def create_agreement(payload: AgreementBody, cu: CurrentUser = Depends(require_permission("agreements", "create")), db: AsyncSession = Depends(get_db)):
    """A draft holds no units (D-05); it may still have gaps, which block only the submission."""
    prop, fields, lines = await _values(db, cu, payload)
    aid = uuid.uuid4()
    a = RentalAgreement(id=aid, family_id=aid, company_id=prop.company_id, property_id=prop.id, agreement_type=payload.agreement_type, currency=payload.currency, start_date=payload.start_date, end_date=payload.end_date, status="DRAFT", row_version=1, created_by=cu.id)
    db.add(a)
    await db.flush()
    version = AgreementVersion(agreement_id=a.id, version_no=1, effective_from=payload.start_date, version_status="DRAFT", created_by=cu.id, **fields)
    db.add(version)
    a.current_version_id = version.id
    await _save_draft(db, cu, a, version, payload, fields)
    await audit(db, cu, "agreement.created", "Agreement", a.id, new=payload.model_dump(exclude={"internal_notes"}))
    warnings = await _assess(db, cu, prop, payload.currency, fields, lines, [p.model_dump() for p in payload.parties], a.id)
    await db.commit()
    return ok({"id": str(a.id), "status": a.status, "row_version": a.row_version, **warnings})


@router.patch("/agreements/{agreement_id}")
async def update_draft(agreement_id: uuid.UUID, payload: AgreementBody, request: Request, cu: CurrentUser = Depends(require_permission("agreements", "update")), db: AsyncSession = Depends(get_db)):
    """AT-AGR-01: only a draft can be edited. Everything later needs an amendment."""
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    if a.status != "DRAFT":
        await audit(db, cu, "agreement.edit_refused", "Agreement", a.id, new={"status": a.status, "fields": sorted(payload.model_fields_set)})
        await db.commit()
        raise unprocessable("READ_ONLY_FIELD", "The terms can only be changed while the agreement is a draft. Create an amendment instead.", "លក្ខខណ្ឌអាចកែបានតែពេលជាសេចក្តីព្រាង។ សូមបង្កើតវិសោធនកម្មជំនួសវិញ", {"status": a.status})
    check_version(request, a)
    prop, fields, lines = await _values(db, cu, payload)
    if prop.company_id != a.company_id:
        raise unprocessable("OTHER_COMPANY", "The agreement cannot move to another company")
    version = await ag.version_of(db, a)
    old = json_safe(ag.fields_of(version))
    await _save_draft(db, cu, a, version, payload, fields)
    new = json_safe(ag.fields_of(version))
    await audit(db, cu, "agreement.updated", "Agreement", a.id, old={k: x for k, x in old.items() if new[k] != x}, new={k: x for k, x in new.items() if old[k] != x})
    warnings = await _assess(db, cu, prop, payload.currency, fields, lines, [p.model_dump() for p in payload.parties], a.id)
    await db.commit()
    return ok({"id": str(a.id), "status": a.status, "row_version": a.row_version, **warnings})


# ------------------------------------------------------------------------------- deposits and advance rent (until payments exist, Phase 3)
@router.get("/agreements/funds")
async def list_funds(page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(require_permission("deposits", "create")), db: AsyncSession = Depends(get_db)):
    """Agreements that wait for money, for the accountant. Shows no contract terms."""
    stmt = (select(RentalAgreement).join(AgreementVersion, AgreementVersion.id == RentalAgreement.current_version_id)
            .where(RentalAgreement.property_id.in_(select(Property.id).where(cu.property_filter())), RentalAgreement.status.in_(("APPROVED", "AWAITING_SIGNATURE", "SCHEDULED", "ACTIVE")) | (
                (RentalAgreement.status == "CANCELLED") & exists().where(AgreementFund.agreement_id == RentalAgreement.id, AgreementFund.voided.is_(False))),
                or_(AgreementVersion.deposit_required > 0, AgreementVersion.advance_rent > 0)).order_by(RentalAgreement.start_date.desc(), RentalAgreement.id))
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    versions = {v.id: v for v in (await db.execute(select(AgreementVersion).where(AgreementVersion.id.in_([r.current_version_id for r in rows])))).scalars()}
    funds: Dict[uuid.UUID, list] = {}
    for f in (await db.execute(select(AgreementFund).where(AgreementFund.agreement_id.in_([r.id for r in rows])).order_by(AgreementFund.received_on))).scalars():
        funds.setdefault(f.agreement_id, []).append(row(f))
    out = []
    for base, r in zip(await _list_rows(db, rows), rows):
        got = await ag.received(db, r.id)
        out.append({**{k: base[k] for k in ("id", "agreement_no", "status", "start_date", "currency", "tenant_code", "tenant_en", "tenant_km", "property_code", "units", "deposit_waived", "advance_waived", "activation_block")},
                    "deposit_required": str(versions[r.current_version_id].deposit_required), "advance_rent": str(versions[r.current_version_id].advance_rent),
                    "deposit_received": str(got["DEPOSIT"]), "advance_received": str(got["ADVANCE"]), "funds": funds.get(r.id, [])})
    return ok(out, page=page, page_size=page_size, total=total)


@router.post("/agreements/{agreement_id}/funds", status_code=201)
async def record_fund(agreement_id: uuid.UUID, payload: FundBody, cu: CurrentUser = Depends(require_permission("deposits", "create")), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _state(a, "APPROVED", "AWAITING_SIGNATURE", "SCHEDULED", "ACTIVE")
    if payload.received_on > date.today():
        raise unprocessable("INVALID_DATE", "The date is in the future", "កាលបរិច្ឆេទស្ថិតនៅពេលអនាគត")
    v = await ag.version_of(db, a)
    due = (v.deposit_required if payload.kind == "DEPOSIT" else v.advance_rent) - (await ag.received(db, a.id))[payload.kind]
    if payload.amount <= 0 or payload.amount > due:
        raise unprocessable("INVALID_AMOUNT", f"Enter an amount up to {max(due, Decimal('0.00'))} {a.currency}", f"សូមបញ្ចូលចំនួនមិនលើសពី {max(due, Decimal('0.00'))} {a.currency}", {"outstanding": str(due)})
    f = AgreementFund(agreement_id=a.id, created_by=cu.id, **payload.model_dump())
    db.add(f)
    await audit(db, cu, "agreement.fund_received", "Agreement", a.id, new=payload.model_dump())
    if a.status == "SCHEDULED":
        await ag.try_activate(db, cu, a)
    await db.commit()
    return ok({"id": str(f.id), "status": a.status, "activation_block": a.activation_block})


@router.post("/agreements/{agreement_id}/funds/{fund_id}/void")
async def void_fund(agreement_id: uuid.UUID, fund_id: uuid.UUID, payload: ReasonBody, cu: CurrentUser = Depends(require_permission("deposits", "update")), db: AsyncSession = Depends(get_db)):
    """For an entry made by mistake. Not possible once the agreement started on it."""
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    f = (await db.execute(select(AgreementFund).where(AgreementFund.id == fund_id, AgreementFund.agreement_id == a.id).with_for_update())).scalar_one_or_none()
    if f is None:
        raise await deny_as_missing(db, cu, "AgreementFund", fund_id, "Receipt entry")
    if f.voided or a.status == "ACTIVE":
        raise conflict("INVALID_STATE_TRANSITION", "This entry cannot be cancelled any more")
    f.voided, f.void_reason = True, payload.reason
    await audit(db, cu, "agreement.fund_voided", "Agreement", a.id, old={"kind": f.kind, "amount": f.amount, "reference": f.reference}, reason=payload.reason)
    await db.commit()
    return ok({"id": str(f.id), "voided": True})


# ------------------------------------------------------------------------------- one agreement
@router.get("/agreements/{agreement_id}")
async def get_agreement(agreement_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("agreements", "view")), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id)
    names = dict((await db.execute(select(User.id, User.username))).tuples().all())
    versions = (await db.execute(select(AgreementVersion).where(AgreementVersion.agreement_id == a.id).order_by(AgreementVersion.version_no.desc()))).scalars().all()
    current = next(v for v in versions if v.id == a.current_version_id)
    units = (await db.execute(select(AgreementUnit, RentableUnit).join(RentableUnit, RentableUnit.id == AgreementUnit.unit_id).where(AgreementUnit.agreement_id == a.id).order_by(RentableUnit.code))).all()
    parties = (await db.execute(select(AgreementTenant, Tenant).join(Tenant, Tenant.id == AgreementTenant.tenant_id).where(AgreementTenant.agreement_id == a.id).order_by(AgreementTenant.created_at))).all()
    requests = (await db.execute(select(ApprovalRequest).where(ApprovalRequest.entity_type == "Agreement", ApprovalRequest.entity_id == str(a.id)).order_by(ApprovalRequest.created_at.desc()))).scalars().all()
    history: Dict[uuid.UUID, list] = {}
    for h in (await db.execute(select(ApprovalHistory).where(ApprovalHistory.request_id.in_([r.id for r in requests])).order_by(ApprovalHistory.created_at))).scalars():
        history.setdefault(h.request_id, []).append({"action": h.action, "username": names.get(h.user_id), "comment": h.comment, "created_at": h.created_at.isoformat()})
    pending = next((r for r in requests if r.status == "PENDING"), None)
    funds = await ag.received(db, a.id)
    out = (await _list_rows(db, [a]))[0]
    out |= {
        "internal_notes": a.internal_notes, "submitted_by": names.get(a.submitted_by), "created_by": names.get(a.created_by), "current": row(current),
        "versions": [{**row(v, "terms", "units", "pricing"), "approved_by": names.get(v.approved_by)} for v in versions],
        "unit_rows": [{**row(au, "created_by"), "code": u.code, "unit_status": u.status, "floor": u.floor, "size": str(u.size), "size_unit": u.size_unit} for au, u in units],
        "parties": [{"tenant_id": str(t.id), "tenant_code": t.tenant_code, "name_en": t.name_en, "name_km": t.name_km, "tenant_status": t.status, "role": p.role, "responsibilities": p.responsibilities} for p, t in parties],
        "amendments": [{**row(x), "created_by": names.get(x.created_by)} for x in (await db.execute(select(AgreementAmendment).where(AgreementAmendment.agreement_id == a.id).order_by(AgreementAmendment.amendment_no.desc()))).scalars()],
        "requests": [{"id": str(r.id), "request_type": r.request_type, "title": r.title, "status": r.status, "reason": r.reason, "amount": str(r.amount) if r.amount is not None else None, "payload": r.payload, "approver_roles": r.approver_roles,
                      "requested_by": names.get(r.requested_by), "created_at": r.created_at.isoformat(), "history": history.get(r.id, [])} for r in requests],
        "pending_request": {"id": str(pending.id), "request_type": pending.request_type,
                            "can_decide": cu.has_permission("agreements", "approve") and bool(set(pending.approver_roles) & set(cu.role_codes)) and pending.requested_by != cu.id} if pending else None,
        "deposit_received": str(funds["DEPOSIT"]), "advance_received": str(funds["ADVANCE"]),
        "inspections": [{**row(i, "remarks"), "unit_code": next((u.code for _, u in units if u.id == i.unit_id), None)} for i in (await db.execute(select(Inspection).where(Inspection.agreement_id == a.id).order_by(Inspection.scheduled_on))).scalars()]
        if cu.has_permission("inspections", "view") else [],
    }
    return ok(out)


async def _schedule(db: AsyncSession, a: RentalAgreement) -> Dict[str, Any]:
    names = dict((await db.execute(select(User.id, User.username))).tuples().all())
    versions = (await db.execute(select(RentalScheduleVersion).join(RentalSchedule, RentalSchedule.id == RentalScheduleVersion.schedule_id).where(RentalSchedule.agreement_id == a.id).order_by(RentalScheduleVersion.version_no.desc()))).scalars().all()
    lines: Dict[uuid.UUID, list] = {}
    for x in (await db.execute(select(ScheduleChargeLine).where(ScheduleChargeLine.schedule_version_id.in_([v.id for v in versions])).order_by(ScheduleChargeLine.line_no))).scalars():
        lines.setdefault(x.schedule_version_id, []).append(row(x))
    codes = {str(i): c for i, c in (await db.execute(select(RentableUnit.id, RentableUnit.code).join(AgreementUnit, AgreementUnit.unit_id == RentableUnit.id).where(AgreementUnit.agreement_id == a.id))).all()}
    draft = [_line(x) for x in await ag.lines_of(db, await ag.version_of(db, a), a.currency)] if not versions else []
    return {"schedule_id": str(versions[0].schedule_id) if versions else None, "currency": a.currency, "unit_codes": codes, "draft_lines": draft,
            "versions": [{**row(v), "approved_by": names.get(v.approved_by), "lines": lines.get(v.id, [])} for v in versions], "preview": [_bill(b) for b in await ag.preview(db, a)]}


@router.get("/agreements/{agreement_id}/schedule")
async def agreement_schedule(agreement_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("rent_schedules", "view")), db: AsyncSession = Depends(get_db)):
    return ok(await _schedule(db, await scoped_agreement(db, cu, agreement_id)))


@router.get("/rental-schedules/{schedule_id}/versions")
async def schedule_versions(schedule_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("rent_schedules", "view")), db: AsyncSession = Depends(get_db)):
    s = await db.get(RentalSchedule, schedule_id)
    if s is None:
        raise await deny_as_missing(db, cu, "RentalSchedule", schedule_id, "Rental schedule")
    return ok(await _schedule(db, await scoped_agreement(db, cu, s.agreement_id)))


# ------------------------------------------------------------------------------- submission and approval
@router.post("/agreements/{agreement_id}/submit")
async def submit_agreement(agreement_id: uuid.UUID, payload: CommentBody, cu: CurrentUser = Depends(require_permission("agreements", "update")), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    ag.assert_transition(ag.TRANSITIONS, a.status, "PENDING_APPROVAL", "Agreement")
    routing = await ag.submit(db, cu, a)
    tenant = await db.get(Tenant, a.primary_tenant_id)
    codes = (await _list_rows(db, [a]))[0]["units"]
    await create_request(db, cu, request_type="AGREEMENT", title=f"Agreement for {', '.join(codes)[:120]}: {tenant.name_en}", entity_type="Agreement", entity_id=a.id, approver_roles=routing["approver_roles"],
                         payload=routing, reason=payload.comment, limit_type="RENT_DISCOUNT_PCT", amount=Decimal(routing["discount_pct"]), property_id=a.property_id)
    await db.commit()
    return ok({"id": str(a.id), "status": a.status, **routing})


@on_decision("AGREEMENT")
async def _submission_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    a = (await db.execute(select(RentalAgreement).where(RentalAgreement.id == uuid.UUID(req.entity_id)).with_for_update().execution_options(populate_existing=True))).scalar_one()
    if approved:
        await ag.approve(db, cu, a)
    else:
        await ag.free_units(db, cu, a, "Agreement returned for correction")
        await ag.move(db, cu, a, "DRAFT", "returned", "Returned for correction")


@router.post("/agreements/{agreement_id}/approve")
async def approve_agreement(agreement_id: uuid.UUID, payload: DecisionBody, cu: CurrentUser = Depends(require_permission("agreements", "approve")), db: AsyncSession = Depends(get_db)):
    """Decides whatever request of this agreement is open: submission, amendment, waiver or cancellation."""
    a = await scoped_agreement(db, cu, agreement_id)
    req = (await db.execute(select(ApprovalRequest.id).where(ApprovalRequest.entity_type == "Agreement", ApprovalRequest.entity_id == str(a.id), ApprovalRequest.status == "PENDING").order_by(ApprovalRequest.created_at).limit(1))).scalar_one_or_none()
    if req is None:
        raise conflict("INVALID_STATE_TRANSITION", "Nothing is waiting for approval", "គ្មានអ្វីកំពុងរង់ចាំការអនុម័តទេ", {"current": a.status})
    if payload.decision == "RETURN" and len((payload.comment or "").strip()) < 3:
        raise unprocessable("REASON_REQUIRED", "Say what has to be corrected", "សូមបញ្ជាក់អ្វីដែលត្រូវកែ")
    result = await decide(db, cu, req, payload.decision == "APPROVE", payload.comment)
    await db.commit()
    await db.refresh(a)
    return ok({**result, "agreement_status": a.status, "agreement_no": a.agreement_no})


# ------------------------------------------------------------------------------- document and signature (FR-AGR-007, FR-AGR-008)
@router.get("/agreements/{agreement_id}/document")
async def view_document(agreement_id: uuid.UUID, language: Literal["EN", "KM", "BILINGUAL"] = "EN", cu: CurrentUser = Depends(require_permission("agreements", "view")), db: AsyncSession = Depends(get_db)):
    """The document with today's data. Before approval it is marked as a draft. Nothing is stored."""
    a = await scoped_agreement(db, cu, agreement_id)
    pdf, _ = await render_agreement(db, a, language)
    await audit(db, cu, "agreement.document_viewed", "Agreement", a.id, new={"language": language})
    await db.commit()
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{a.agreement_no or "agreement-draft"}-{language}.pdf"'})


@router.post("/agreements/{agreement_id}/document")
async def issue_document(agreement_id: uuid.UUID, payload: DocumentBody, cu: CurrentUser = Depends(require_permission("agreements", "update")), db: AsyncSession = Depends(get_db)):
    """Store the document to be signed; the agreement then waits for the signature."""
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _state(a, "APPROVED", "AWAITING_SIGNATURE")
    pdf, template = await render_agreement(db, a, payload.language)
    v = await ag.version_of(db, a)
    doc = await store_generated(db, cu, entity_type="AGREEMENT", entity_id=a.id, category="AGREEMENT", title=f"Agreement {a.agreement_no} ({payload.language})", file_name=f"{a.agreement_no}-v{v.version_no}-{payload.language}.pdf", data=pdf)
    v.document_attachment_id, v.template_ref = doc.id, template
    if a.status == "APPROVED":
        await ag.move(db, cu, a, "AWAITING_SIGNATURE", "document_issued", language=payload.language, template=template)
    else:
        await audit(db, cu, "agreement.document_issued", "Agreement", a.id, new={"language": payload.language, "template": template})
    await db.commit()
    return ok({"id": str(a.id), "status": a.status, "attachment_id": str(doc.id)})


@router.post("/agreements/{agreement_id}/sign")
async def sign_agreement(agreement_id: uuid.UUID, payload: SignBody, cu: CurrentUser = Depends(require_permission("agreements", "update")), db: AsyncSession = Depends(get_db)):
    """From here on the version is executed and can never change (BR-AGR-001)."""
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _state(a, "AWAITING_SIGNATURE")
    if payload.signed_on > date.today():
        raise unprocessable("INVALID_DATE", "The date is in the future", "កាលបរិច្ឆេទស្ថិតនៅពេលអនាគត")
    if payload.method == "SIGNED_COPY":
        doc = await db.get(Attachment, payload.attachment_id) if payload.attachment_id else None
        if doc is None or (doc.entity_type, doc.entity_id) != ("AGREEMENT", a.id) or doc.deleted_at:
            raise unprocessable("SIGNED_COPY_REQUIRED", "Upload the signed copy to this agreement first", "សូមបញ្ចូលច្បាប់ចម្លងដែលបានចុះហត្ថលេខាជាមុនសិន")
    elif payload.attachment_id:
        raise unprocessable("INVALID_FILE", "An acknowledgement has no signed copy")
    v = await ag.version_of(db, a)
    v.signed_on, v.signatory, v.sign_method, v.signed_attachment_id = payload.signed_on, payload.signatory, payload.method, payload.attachment_id
    ag.execute(v)
    await ag.move(db, cu, a, "SCHEDULED", "signed", signatory=payload.signatory, signed_on=payload.signed_on, method=payload.method, content_hash=v.content_hash)
    await ag.try_activate(db, cu, a)
    await db.commit()
    return ok({"id": str(a.id), "status": a.status, "activation_block": a.activation_block})


# ------------------------------------------------------------------------------- activation (FR-AGR-009)
BLOCK_TEXT = {
    "ACTIVATION_BLOCKED_START_DATE": ("The start date has not come yet", "មិនទាន់ដល់កាលបរិច្ឆេទចាប់ផ្តើម"),
    "ACTIVATION_BLOCKED_DEPOSIT": ("The deposit has not been received. Record it or ask for a waiver.", "មិនទាន់ទទួលបានប្រាក់កក់"),
    "ACTIVATION_BLOCKED_ADVANCE": ("The advance rent has not been received. Record it or ask for a waiver.", "មិនទាន់ទទួលបានប្រាក់បង់មុន"),
}


@router.post("/agreements/{agreement_id}/activate")
async def activate_agreement(agreement_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("agreements", "approve")), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    if a.status == "AWAITING_SIGNATURE":
        raise conflict("ACTIVATION_BLOCKED_SIGNATURE", "The agreement has not been signed", "កិច្ចសន្យាមិនទាន់បានចុះហត្ថលេខា")
    ag.assert_transition(ag.TRANSITIONS, a.status, "ACTIVE", "Agreement")
    block = await ag.try_activate(db, cu, a)
    await db.commit()  # keeps the reason and the notification
    if block:
        raise conflict(block, *BLOCK_TEXT[block])
    return ok({"id": str(a.id), "status": a.status})


@router.post("/agreements/{agreement_id}/waiver")
async def waive_conditions(agreement_id: uuid.UUID, payload: WaiverBody, cu: CurrentUser = Depends(require_permission("agreements", "update")), db: AsyncSession = Depends(get_db)):
    """Start without the deposit or advance rent: always a decision of the General Manager or Owner."""
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _state(a, "APPROVED", "AWAITING_SIGNATURE", "SCHEDULED")
    if not (payload.deposit or payload.advance):
        raise unprocessable("NOTHING_TO_WAIVE", "Choose the deposit, the advance rent, or both")
    await _nothing_pending(db, a)
    req = await create_request(db, cu, request_type="AGREEMENT_WAIVER", title=f"Start {a.agreement_no} without " + " and ".join(n for n, on in (("deposit", payload.deposit), ("advance rent", payload.advance)) if on), entity_type="Agreement",
                               entity_id=a.id, approver_roles=["GM", "OWNER"], payload={"deposit": payload.deposit, "advance": payload.advance}, reason=payload.reason, property_id=a.property_id)
    await db.commit()
    return ok({"id": str(a.id), "approval_request_id": str(req.id)})


async def _nothing_pending(db: AsyncSession, a: RentalAgreement) -> None:
    if (await db.execute(select(ApprovalRequest.id).where(ApprovalRequest.entity_type == "Agreement", ApprovalRequest.entity_id == str(a.id), ApprovalRequest.status == "PENDING").limit(1))).first():
        raise conflict("REQUEST_PENDING", "Another request of this agreement is waiting for approval", "សំណើផ្សេងរបស់កិច្ចសន្យានេះកំពុងរង់ចាំការអនុម័ត")


@on_decision("AGREEMENT_WAIVER")
async def _waiver_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    if not approved:
        return
    a = (await db.execute(select(RentalAgreement).where(RentalAgreement.id == uuid.UUID(req.entity_id)).with_for_update().execution_options(populate_existing=True))).scalar_one()
    a.deposit_waived, a.advance_waived = a.deposit_waived or req.payload["deposit"], a.advance_waived or req.payload["advance"]
    a.row_version += 1
    await audit(db, cu, "agreement.conditions_waived", "Agreement", a.id, new=req.payload, reason=req.reason)
    if a.status == "SCHEDULED":
        await ag.try_activate(db, cu, a)


# ------------------------------------------------------------------------------- amendment (FR-AGR-012)
def _changes(c: Changes) -> Dict[str, Any]:
    return {k: x for k, x in c.model_dump(exclude_unset=True).items() if not (x is False or x == [])}


@router.post("/agreements/{agreement_id}/amend", status_code=201)
async def amend_agreement(agreement_id: uuid.UUID, payload: AmendBody, dry_run: bool = False, cu: CurrentUser = Depends(require_permission("agreements", "update")), db: AsyncSession = Depends(get_db)):
    """dry_run shows the impact without saving. The new version exists only after approval."""
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _state(a, "SCHEDULED", "ACTIVE")
    if payload.effective_from < date.today() and not payload.retroactive:
        raise unprocessable("RETROACTIVE", "The change starts in the past. Confirm that this is intended.", "ការផ្លាស់ប្តូរចាប់ផ្តើមក្នុងអតីតកាល។ សូមបញ្ជាក់")
    changes = _changes(payload.changes)
    for uid in changes.get("add_units", []):
        if not (await db.execute(select(RentableUnit.id).where(RentableUnit.id == uid["unit_id"], RentableUnit.property_id == a.property_id))).first():
            raise unprocessable("INVALID_UNIT", "Choose units of this property", "សូមជ្រើសរើសបន្ទប់របស់អចលនទ្រព្យនេះ")
    current = await ag.version_of(db, a)
    v, lines = await ag.amended(db, a, current, changes, payload.effective_from)
    await ag.check_amended_units(db, a, v)
    parties = (await db.execute(select(AgreementTenant.tenant_id).where(AgreementTenant.agreement_id == a.id))).scalars().all()
    routing = await ag.review(db, a.company_id, a.currency, v, lines, parties, ag.fields_of(current), await ag.lines_of(db, current, a.currency), payload.effective_from)
    effect = await ag.impact(db, a, current, v, lines, payload.effective_from)
    if dry_run:
        await db.rollback()
        return ok({"id": None, "impact": effect, **routing})
    await _nothing_pending(db, a)
    number = ((await db.execute(select(func.max(AgreementAmendment.amendment_no)).where(AgreementAmendment.agreement_id == a.id))).scalar() or 0) + 1
    am = AgreementAmendment(agreement_id=a.id, amendment_no=number, from_version_id=current.id, changes=json_safe(changes), impact=effect, effective_from=payload.effective_from, reason=payload.reason, status="PENDING", created_by=cu.id)
    db.add(am)
    await audit(db, cu, "agreement.amendment_requested", "Agreement", a.id, new={"amendment_no": number, "effective_from": payload.effective_from, "changes": changes}, reason=payload.reason)
    await create_request(db, cu, request_type="AGREEMENT_AMENDMENT", title=f"Amendment {number} of {a.agreement_no} from {payload.effective_from:%d/%m/%Y}", entity_type="Agreement", entity_id=a.id, approver_roles=routing["approver_roles"],
                         payload={"amendment_id": str(am.id), "discount_pct": routing["discount_pct"], "reasons": routing["reasons"]}, reason=payload.reason, limit_type="RENT_DISCOUNT_PCT", amount=Decimal(routing["discount_pct"]), property_id=a.property_id)
    await db.commit()
    return ok({"id": str(am.id), "amendment_no": number, "status": am.status, "impact": effect, **routing})


@on_decision("AGREEMENT_AMENDMENT")
async def _amendment_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    a = (await db.execute(select(RentalAgreement).where(RentalAgreement.id == uuid.UUID(req.entity_id)).with_for_update().execution_options(populate_existing=True))).scalar_one()
    am = (await db.execute(select(AgreementAmendment).where(AgreementAmendment.id == uuid.UUID(req.payload["amendment_id"])).with_for_update())).scalar_one()
    if not approved:
        am.status = "REJECTED"
        await audit(db, cu, "agreement.amendment_rejected", "Agreement", a.id, new={"amendment_no": am.amendment_no})
        return
    _state(a, "SCHEDULED", "ACTIVE")
    await ag.apply_amendment(db, cu, a, am, _changes(Changes.model_validate(am.changes)), req.requested_by)


# ------------------------------------------------------------------------------- cancellation (FR-AGR-013)
@router.post("/agreements/{agreement_id}/cancel")
async def cancel_agreement(agreement_id: uuid.UUID, payload: ReasonBody, cu: CurrentUser = Depends(require_permission("agreements", "update")), db: AsyncSession = Depends(get_db)):
    """Before it starts. Drafts and submissions are withdrawn at once; an approved agreement needs a manager."""
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    ag.assert_transition(ag.TRANSITIONS, a.status, "CANCELLED", "Agreement")
    if a.status in ("DRAFT", "PENDING_APPROVAL") or cu.has_permission("agreements", "approve"):
        await ag.withdraw_requests(db, cu, a, payload.reason)
        await ag.cancel(db, cu, a, payload.reason)
        request_id = None
    else:
        await _nothing_pending(db, a)
        req = await create_request(db, cu, request_type="AGREEMENT_CANCEL", title=f"Cancel agreement {a.agreement_no}", entity_type="Agreement", entity_id=a.id, approver_roles=["PROPMGR", "GM", "OWNER"], reason=payload.reason, property_id=a.property_id)
        request_id = str(req.id)
    await db.commit()
    return ok({"id": str(a.id), "status": a.status, "approval_request_id": request_id})


@on_decision("AGREEMENT_CANCEL")
async def _cancel_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    if approved:
        a = (await db.execute(select(RentalAgreement).where(RentalAgreement.id == uuid.UUID(req.entity_id)).with_for_update().execution_options(populate_existing=True))).scalar_one()
        await ag.cancel(db, cu, a, req.reason or "Cancelled")
