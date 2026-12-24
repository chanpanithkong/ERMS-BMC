"""Invoices, billing runs, credit notes, late fees (FR-BILL-001..016)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.finance_common import Amount, Currency3, Money, Reason, in_scope, labels, nothing_pending, pdf_response, pending_request, request_view, scoped, usernames
from app.api.v1.agreements import scoped_agreement
from app.api.v1.org import scoped_company
from app.api.v1.properties import scoped_property
from app.api.v1.tenants import scoped_tenant
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, unprocessable
from app.models.agreement import AgreementTenant, RentalAgreement
from app.models.auth import ApprovalRequest
from app.models.base import utc_now
from app.models.billing import NON_POSTING, OPEN_INVOICE, BillingRun, CreditNote, Invoice, Payment, PaymentAllocation
from app.models.property import Property
from app.models.tenant import Tenant
from app.models.unit import RentableUnit
from app.schemas.common import StrictModel, ok
from app.services import billing_service as bs
from app.services import posting
from app.services.approval_service import create_request, limit_for, on_decision
from app.services.charges import charge_names
from app.services.common import apply_sort, audit, check_version, json_safe, like, paginate, row
from app.services.finance_documents import credit_note_pdf, invoice_pdf
from app.services.idempotency import Once, once

router = APIRouter(tags=["Billing"])
Language = Literal["EN", "KM", "BILINGUAL"]


# ------------------------------------------------------------------------------- charge codes
@router.get("/charge-codes")
async def list_charge_codes(cu: CurrentUser = Depends(require_permission("properties", "view")), db: AsyncSession = Depends(get_db)):
    company_id = (await db.execute(select(Property.company_id).where(cu.property_filter()).limit(1))).scalar()
    return ok([{"code": c, "name_en": en, "name_km": km, "category": cat} for c, (en, km, cat) in (await charge_names(db, company_id)).items()])


# ------------------------------------------------------------------------------- register
def _view(inv: Invoice, names: Dict[str, Any]) -> Dict[str, Any]:
    return {**row(inv), **names, "overdue": bs.overdue(inv), "days_overdue": max((date.today() - inv.due_date).days, 0) if inv.status in OPEN_INVOICE and inv.outstanding > 0 else 0}


@router.get("/invoices")
async def list_invoices(
    q: Optional[str] = None, status: Optional[str] = None, invoice_type: Optional[str] = None, tenant_id: Optional[uuid.UUID] = None, property_id: Optional[uuid.UUID] = None, agreement_id: Optional[uuid.UUID] = None,
    branch_id: Optional[uuid.UUID] = None, overdue: bool = False, date_from: Optional[date] = None, date_to: Optional[date] = None, sort: Optional[str] = None, page: int = 1, page_size: int = 25,
    cu: CurrentUser = Depends(require_permission("invoices", "view")), db: AsyncSession = Depends(get_db),
):
    stmt = select(Invoice).join(Property, Property.id == Invoice.property_id).join(Tenant, Tenant.id == Invoice.tenant_id).where(cu.property_filter())
    if q:
        stmt = stmt.where(or_(Invoice.invoice_no.ilike(like(q), escape="\\"), Tenant.name_en.ilike(like(q), escape="\\"), Tenant.name_km.ilike(like(q), escape="\\"), Tenant.tenant_code.ilike(like(q), escape="\\")))
    for column, value in ((Invoice.status, status), (Invoice.invoice_type, invoice_type), (Invoice.tenant_id, tenant_id), (Invoice.property_id, property_id), (Invoice.agreement_id, agreement_id), (Property.branch_id, branch_id)):
        if value:
            stmt = stmt.where(column == value)
    if date_from:
        stmt = stmt.where(func.coalesce(Invoice.issue_date, Invoice.due_date) >= date_from)
    if date_to:
        stmt = stmt.where(func.coalesce(Invoice.issue_date, Invoice.due_date) <= date_to)
    if overdue:  # the grace period differs by invoice, so the last test is made in Python
        rows = [i.id for i in (await db.execute(stmt.where(Invoice.status.in_(OPEN_INVOICE), Invoice.due_date < date.today()))).scalars() if bs.overdue(i)]
        stmt = stmt.where(Invoice.id.in_(rows))
    totals = (await db.execute(select(Invoice.currency, func.sum(Invoice.total), func.sum(Invoice.outstanding)).where(Invoice.id.in_(stmt.with_only_columns(Invoice.id).order_by(None)), Invoice.status.notin_(("DRAFT", "CANCELLED"))).group_by(Invoice.currency))).all()
    stmt = apply_sort(stmt, Invoice, sort, ("created_at", "invoice_no", "issue_date", "due_date", "total", "outstanding", "status"))
    found, total, page, page_size = await paginate(db, stmt, page, page_size)
    out = ok([_view(i, n) for i, n in zip(found, await labels(db, found))], page=page, page_size=page_size, total=total)
    out["meta"]["totals"] = [{"currency": c, "total": str(t or 0), "outstanding": str(o or 0)} for c, t, o in totals]
    return out


class LineIn(StrictModel):
    charge_code: str = Field(..., min_length=1, max_length=30)
    description: Optional[str] = Field(default=None, max_length=280)
    quantity: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=4)] = Decimal("1")
    unit_price: Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=4)]
    discount: Money = Decimal("0.00")
    unit_id: Optional[uuid.UUID] = None
    tax_code_id: Optional[uuid.UUID] = None


class InvoiceBody(StrictModel):
    tenant_id: uuid.UUID
    property_id: Optional[uuid.UUID] = None
    agreement_id: Optional[uuid.UUID] = None
    related_invoice_id: Optional[uuid.UUID] = None
    currency: Currency3 = "USD"
    due_date: date
    lines: List[LineIn] = Field(..., min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=2000)


class InvoiceEdit(StrictModel):
    due_date: date
    lines: List[LineIn] = Field(..., min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=2000)


async def _lines(db: AsyncSession, company_id: uuid.UUID, property_id: uuid.UUID, currency: str, lines: List[LineIn]) -> List[Dict[str, Any]]:
    names, units, out = await charge_names(db, company_id), await bs.minor_units(db, currency), []
    allowed = set((await db.execute(select(RentableUnit.id).where(RentableUnit.property_id == property_id))).scalars())
    for x in lines:
        name = names.get(x.charge_code)
        if name is None or name[2] in ("DEPOSIT", "ADVANCE"):  # those come from the agreement
            raise unprocessable("UNKNOWN_CHARGE", f"This charge cannot be used here: {x.charge_code}", "មិនអាចប្រើថ្លៃនេះទីនេះបានទេ")
        if x.unit_id and x.unit_id not in allowed:
            raise unprocessable("INVALID_UNIT", "Choose units of this property", "សូមជ្រើសរើសបន្ទប់របស់អចលនទ្រព្យនេះ")
        out.append({**x.model_dump(), "description": x.description or name[0], "amount": bs.money(x.quantity * x.unit_price, units)})
    return out


@router.post("/invoices", status_code=201)
async def create_invoice(payload: InvoiceBody, cu: CurrentUser = Depends(require_permission("invoices", "create")), db: AsyncSession = Depends(get_db)):
    tenant = await scoped_tenant(db, cu, payload.tenant_id)
    grace = 0
    if payload.agreement_id:
        a = await scoped_agreement(db, cu, payload.agreement_id)
        if not (await db.execute(select(AgreementTenant.id).where(AgreementTenant.agreement_id == a.id, AgreementTenant.tenant_id == tenant.id))).first():
            raise unprocessable("TENANT_NOT_IN_AGREEMENT", "The tenant is not part of this agreement", "អ្នកជួលមិនមែនជាភាគីនៃកិច្ចសន្យានេះទេ")
        property_id = a.property_id
        from app.services.agreement_service import version_of
        grace = (await version_of(db, a)).grace_days
        if payload.currency != a.currency:
            raise unprocessable("WRONG_CURRENCY", f"This agreement is billed in {a.currency}")
    elif payload.property_id:
        property_id = payload.property_id
    else:
        raise unprocessable("PROPERTY_REQUIRED", "Choose the agreement or the property", "សូមជ្រើសរើសកិច្ចសន្យា ឬអចលនទ្រព្យ")
    prop = await scoped_property(db, cu, property_id)
    if tenant.company_id != prop.company_id:
        raise unprocessable("OTHER_COMPANY", "The tenant belongs to another company")
    if payload.related_invoice_id:
        await scoped(db, cu, Invoice, payload.related_invoice_id, "Invoice")
    inv = await bs.draft(db, company_id=prop.company_id, property_id=prop.id, tenant_id=tenant.id, agreement_id=payload.agreement_id, currency=payload.currency, due_date=payload.due_date, grace_days=grace, notes=payload.notes,
                         related_id=payload.related_invoice_id, lines=await _lines(db, prop.company_id, prop.id, payload.currency, payload.lines), user_id=cu.id)
    await audit(db, cu, "invoice.drafted", "Invoice", inv.id, new={"total": inv.total, "tenant": tenant.tenant_code})
    await db.commit()
    return ok({"id": str(inv.id), "status": inv.status, "total": str(inv.total)})


@router.get("/invoices/agreements")
async def agreements_to_bill(tenant_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("invoices", "create")), db: AsyncSession = Depends(get_db)):
    """The tenant's agreements, to link a manual invoice to."""
    q = (select(RentalAgreement, Property.code).join(Property, Property.id == RentalAgreement.property_id).join(AgreementTenant, AgreementTenant.agreement_id == RentalAgreement.id)
         .where(AgreementTenant.tenant_id == tenant_id, RentalAgreement.agreement_no.is_not(None), cu.property_filter()).order_by(RentalAgreement.start_date.desc()))
    return ok([{"id": str(a.id), "agreement_no": a.agreement_no, "status": a.status, "currency": a.currency, "property_id": str(a.property_id), "property_code": code} for a, code in (await db.execute(q)).all()])


@router.get("/invoices/{invoice_id}")
async def get_invoice(invoice_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("invoices", "view")), db: AsyncSession = Depends(get_db)):
    inv = await scoped(db, cu, Invoice, invoice_id, "Invoice")
    users = await usernames(db)
    units = dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.property_id == inv.property_id))).tuples().all())
    allocations = (await db.execute(select(PaymentAllocation, Payment).outerjoin(Payment, Payment.id == PaymentAllocation.payment_id).where(PaymentAllocation.invoice_id == inv.id).order_by(PaymentAllocation.created_at))).all()
    notes = (await db.execute(select(CreditNote).where(CreditNote.invoice_id == inv.id).order_by(CreditNote.created_at))).scalars().all()
    related = (await db.execute(select(Invoice).where(or_(Invoice.related_invoice_id == inv.id, Invoice.id == inv.related_invoice_id)))).scalars().all()
    return ok({
        **_view(inv, (await labels(db, [inv]))[0]), "issued_by_name": users.get(inv.issued_by), "lines": [{**row(ln), "unit_code": units.get(ln.unit_id)} for ln in await bs.lines_of(db, inv.id)],
        "allocations": [{"id": str(a.id), "source": a.source, "amount": str(a.amount), "allocated_on": a.allocated_on.isoformat(), "payment_id": str(p.id) if p else None, "payment_no": p.payment_no if p else None, "method": p.method if p else None} for a, p in allocations],
        "credit_notes": [row(n) for n in notes], "related": [{"id": str(r.id), "invoice_no": r.invoice_no, "invoice_type": r.invoice_type, "status": r.status, "total": str(r.total)} for r in related],
        "journals": [{"id": str(e.id), "entry_no": e.entry_no, "entry_date": e.entry_date.isoformat(), "description": e.description} for e in await posting.entries_of(db, "INVOICE", inv.id)] if cu.has_permission("journals", "view") else [],
        "pending_request": request_view(cu, await pending_request(db, "Invoice", inv.id)),
    })


@router.put("/invoices/{invoice_id}")
async def edit_draft(invoice_id: uuid.UUID, payload: InvoiceEdit, request: Request, cu: CurrentUser = Depends(require_permission("invoices", "update")), db: AsyncSession = Depends(get_db)):
    """Only a draft made by hand can be edited; an issued invoice never (BR-BILL-004)."""
    inv = await scoped(db, cu, Invoice, invoice_id, "Invoice", lock=True)
    if inv.status != "DRAFT":
        raise conflict("INVOICE_ISSUED", "An issued invoice cannot be changed. Use a credit note or a new invoice.", "វិក្កយបត្រដែលបានចេញមិនអាចកែបានទេ")
    if any(x.source != "MANUAL" or x.dedupe_key for x in await bs.lines_of(db, inv.id)):
        raise conflict("SYSTEM_INVOICE", "This draft was calculated by the system. Issue it or discard it.", "សេចក្តីព្រាងនេះគណនាដោយប្រព័ន្ធ")
    check_version(request, inv)
    inv.due_date, inv.notes = payload.due_date, payload.notes
    old = inv.total
    lines = await _lines(db, inv.company_id, inv.property_id, inv.currency, payload.lines)
    inv.invoice_type = bs.invoice_type({x["charge_code"] for x in lines})
    await bs.fill(db, inv, lines, await bs.minor_units(db, inv.currency))
    await audit(db, cu, "invoice.updated", "Invoice", inv.id, old={"total": old}, new={"total": inv.total})
    await db.commit()
    return ok({"id": str(inv.id), "total": str(inv.total), "row_version": inv.row_version})


@router.post("/invoices/{invoice_id}/issue")
async def issue_invoice(invoice_id: uuid.UUID, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("invoices", "process")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    inv = await scoped(db, cu, Invoice, invoice_id, "Invoice", lock=True)
    await bs.issue(db, cu, inv)
    return await o.finish(ok({"id": str(inv.id), "invoice_no": inv.invoice_no, "status": inv.status, "outstanding": str(inv.outstanding)}))


class ReasonBody(StrictModel):
    reason: Reason


@router.post("/invoices/{invoice_id}/cancel")
async def cancel_invoice(invoice_id: uuid.UUID, payload: ReasonBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("invoices", "cancel")), db: AsyncSession = Depends(get_db)):
    """A draft is discarded at once, unless it is a late fee: waiving it, like cancelling an issued invoice, needs an approval."""
    if again := await o.start():
        return again
    inv = await scoped(db, cu, Invoice, invoice_id, "Invoice", lock=True)
    await bs.cancellable(db, inv)
    limit = await limit_for(db, cu, "CREDIT_NOTE")
    if inv.status == "DRAFT" and (inv.invoice_type != "LATE_FEE" or limit is None or inv.total <= limit):
        await bs.cancel(db, cu, inv, payload.reason)
        request_id = None
    else:
        await nothing_pending(db, "Invoice", inv.id)
        what = f"Cancel invoice {inv.invoice_no}" if inv.invoice_no else "Waive a late fee"
        req = await create_request(db, cu, request_type="INVOICE_CANCEL", title=f"{what}: {inv.total} {inv.currency}", entity_type="Invoice", entity_id=inv.id, approver_roles=["PROPMGR", "GM", "OWNER"], reason=payload.reason,
                                   limit_type="CREDIT_NOTE", amount=await posting.in_usd(db, inv.company_id, inv.total, inv.currency), property_id=inv.property_id)
        request_id = str(req.id)
    return await o.finish(ok({"id": str(inv.id), "status": inv.status, "approval_request_id": request_id}))


@on_decision("INVOICE_CANCEL")
async def _cancel_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    if approved:
        await bs.cancel(db, cu, await bs.lock_invoice(db, uuid.UUID(req.entity_id)), req.reason or "Cancelled")


@router.get("/invoices/{invoice_id}/pdf")
async def print_invoice(invoice_id: uuid.UUID, language: Language = "BILINGUAL", cu: CurrentUser = Depends(require_permission("invoices", "view")), db: AsyncSession = Depends(get_db)):
    """The first print is the original; later ones say COPY (FR-BILL-010)."""
    inv = await scoped(db, cu, Invoice, invoice_id, "Invoice", lock=True)
    pdf = await invoice_pdf(db, inv, language)
    if inv.status != "DRAFT":
        inv.print_count += 1
        await audit(db, cu, "invoice.printed", "Invoice", inv.id, new={"language": language, "copy": inv.print_count > 1})
        await db.commit()
    return pdf_response(pdf, inv.invoice_no or "invoice-draft")


# ------------------------------------------------------------------------------- credit notes and write-offs
class CreditLine(StrictModel):
    invoice_line_id: uuid.UUID
    amount: Amount


class CreditBody(ReasonBody):
    invoice_id: uuid.UUID
    lines: List[CreditLine] = Field(..., min_length=1, max_length=100)


@router.post("/credit-notes", status_code=201)
async def create_credit_note(payload: CreditBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("credit_notes", "create")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    inv = await scoped(db, cu, Invoice, payload.invoice_id, "Invoice", lock=True)
    if inv.status in ("DRAFT", "CANCELLED") or inv.invoice_type in NON_POSTING:
        raise conflict("INVALID_STATE_TRANSITION", "Only an issued invoice can be credited", "អាចឥណទានបានតែវិក្កយបត្រដែលបានចេញ")
    lines = await bs.credit_lines(db, inv, [(x.invoice_line_id, x.amount) for x in payload.lines])
    tax = sum((x.tax_amount for x in lines), Decimal("0"))
    cn = await bs.propose_credit(db, cu, inv, sum((x.amount for x in lines), Decimal("0")) + tax, tax, payload.reason, "CREDIT", lines)
    return await o.finish(ok({"id": str(cn.id), "status": cn.status, "credit_note_no": cn.credit_note_no, "total": str(cn.total)}))


@on_decision("CREDIT_NOTE")
async def _credit_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    cn = (await db.execute(select(CreditNote).where(CreditNote.id == uuid.UUID(req.entity_id)).with_for_update())).scalar_one()
    if approved:
        await bs.issue_credit(db, cu, cn)
    else:
        cn.status = "REJECTED"
        from app.models.utility import UtilityBillLine
        for x in (await db.execute(select(UtilityBillLine).where(UtilityBillLine.invoice_id == cn.invoice_id, UtilityBillLine.adjusts_id.is_not(None), UtilityBillLine.amount == cn.tax_total - cn.total))).scalars():
            x.amount = Decimal("0")  # the correction of the meter reading is not settled after all


class WriteOffBody(ReasonBody):
    amount: Amount


@router.post("/invoices/{invoice_id}/write-off", status_code=201)
async def write_off(invoice_id: uuid.UUID, payload: WriteOffBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("credit_notes", "create")), db: AsyncSession = Depends(get_db)):
    """FR-ACC-014: always decided by someone else; posts to bad debt expense."""
    if again := await o.start():
        return again
    inv = await scoped(db, cu, Invoice, invoice_id, "Invoice", lock=True)
    if inv.status not in OPEN_INVOICE or inv.invoice_type in NON_POSTING or not inv.due_date < date.today():
        raise conflict("INVALID_STATE_TRANSITION", "Only an unpaid invoice past its due date can be written off", "អាចលុបបំណុលបានតែវិក្កយបត្រហួសកំណត់")
    if payload.amount > inv.outstanding:
        raise unprocessable("CREDIT_TOO_HIGH", f"At most {inv.outstanding} is owed", f"នៅជំពាក់ច្រើនបំផុត {inv.outstanding}")
    cn = await bs.propose_credit(db, cu, inv, payload.amount, Decimal("0"), payload.reason, "WRITE_OFF", [])
    return await o.finish(ok({"id": str(cn.id), "status": cn.status}))


@router.get("/credit-notes")
async def list_credit_notes(status: Optional[str] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(require_permission("credit_notes", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(CreditNote).where(in_scope(cu, CreditNote.property_id)).order_by(CreditNote.created_at.desc(), CreditNote.id)
    if status:
        stmt = stmt.where(CreditNote.status == status)
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    numbers = dict((await db.execute(select(Invoice.id, Invoice.invoice_no).where(Invoice.id.in_([r.invoice_id for r in rows])))).tuples().all())
    return ok([{**row(r), **n, "invoice_no": numbers.get(r.invoice_id)} for r, n in zip(rows, await labels(db, rows))], page=page, page_size=page_size, total=total)


@router.get("/credit-notes/{credit_note_id}/pdf")
async def print_credit_note(credit_note_id: uuid.UUID, language: Language = "BILINGUAL", cu: CurrentUser = Depends(require_permission("credit_notes", "view")), db: AsyncSession = Depends(get_db)):
    cn = await scoped(db, cu, CreditNote, credit_note_id, "Credit note")
    if cn.status != "ISSUED" or cn.kind != "CREDIT":
        raise conflict("INVALID_STATE_TRANSITION", "The credit note is not issued", "កំណត់ឥណទានមិនទាន់ចេញទេ")
    return pdf_response(await credit_note_pdf(db, cn, language), cn.credit_note_no)


# ------------------------------------------------------------------------------- billing runs (FR-BILL-001/002, E1-E8)
class RunBody(StrictModel):
    period: date  # any day of the month
    company_id: uuid.UUID
    property_id: Optional[uuid.UUID] = None
    kind: Literal["RENT", "UTILITY"] = "RENT"


def _preview(found: Dict[str, Any], names: Dict[uuid.UUID, str]) -> Dict[str, Any]:
    totals: Dict[str, Decimal] = {}
    for c in found["ready"]:
        totals[c["agreement"].currency] = totals.get(c["agreement"].currency, Decimal("0")) + c["total"]
    return json_safe({
        "candidates": [{"id": f"{c['agreement'].id}:{c['due_date']}", "agreement_id": c["agreement"].id, "agreement_no": c["agreement"].agreement_no, "tenant": names.get(c["agreement"].primary_tenant_id), "currency": c["agreement"].currency, "due_date": c["due_date"],
                        "period_start": c["period"][0], "period_end": c["period"][1], "total": c["total"], "lines": [{k: x[k] for k in ("description", "charge_code", "amount", "prorated")} for x in c["lines"]]} for c in found["ready"]],
        "excluded": found["excluded"], "warnings": found["warnings"], "totals": totals, "count": len(found["ready"])})


async def _find(db: AsyncSession, cu: CurrentUser, company_id: uuid.UUID, property_id: Optional[uuid.UUID], period: date, only: Optional[List[uuid.UUID]] = None, kind: str = "RENT") -> Dict[str, Any]:
    scope = and_(cu.property_filter(), Property.id == property_id if property_id else True)
    return await bs.candidates(db, company_id, scope, period, only, kind)


@router.post("/billing-runs", status_code=201)
async def preview_run(payload: RunBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("invoices", "process")), db: AsyncSession = Depends(get_db)):
    """The preview: lists what would be invoiced, what not and why. It creates no invoice."""
    if again := await o.start():
        return again
    await _company(db, cu, payload.company_id)
    if payload.property_id:
        await scoped_property(db, cu, payload.property_id)
    first = payload.period.replace(day=1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    await posting.period_for(db, payload.company_id, date.today())
    found = await _find(db, cu, payload.company_id, payload.property_id, first, kind=payload.kind)
    names = dict((await db.execute(select(Tenant.id, Tenant.name_en).where(Tenant.id.in_([c["agreement"].primary_tenant_id for c in found["ready"]])))).tuples().all())
    shown = _preview(found, names)
    run = BillingRun(company_id=payload.company_id, kind=payload.kind, property_id=payload.property_id, period_start=first, period_end=last, status="PREVIEW", totals=shown["totals"], result={}, created_by=cu.id)
    db.add(run)
    await audit(db, cu, "billing_run.previewed", "BillingRun", run.id, new={"period": first, "candidates": shown["count"]})
    return await o.finish(ok({"id": str(run.id), "status": run.status, "period_start": str(first), "period_end": str(last), **shown}))


async def _company(db: AsyncSession, cu: CurrentUser, company_id: uuid.UUID) -> None:
    if not (await db.execute(select(Property.id).where(Property.company_id == company_id, cu.property_filter()).limit(1))).first():
        await scoped_company(db, cu, company_id)


class CommitBody(StrictModel):
    exclude_agreements: List[uuid.UUID] = Field(default_factory=list, max_length=2000)


@router.post("/billing-runs/{run_id}/commit")
async def commit_run(run_id: uuid.UUID, payload: CommitBody, cu: CurrentUser = Depends(require_permission("invoices", "process")), db: AsyncSession = Depends(get_db)):
    """One transaction per agreement: an error stops only that agreement. Running it again creates only what is missing (BR-BILL-001)."""
    run = (await db.execute(select(BillingRun).where(BillingRun.id == run_id).with_for_update())).scalar_one_or_none()
    if run is None or (run.created_by != cu.id and not cu.scopes["COMPANY"]):
        from app.services.common import deny_as_missing
        raise await deny_as_missing(db, cu, "BillingRun", run_id, "Billing run")
    company_id, property_id, period, kind = run.company_id, run.property_id, run.period_start, run.kind
    await posting.period_for(db, company_id, date.today())
    todo = [c["agreement"].id for c in (await _find(db, cu, company_id, property_id, period, kind=kind))["ready"] if c["agreement"].id not in payload.exclude_agreements]
    created, failed = [], []
    for aid in dict.fromkeys(todo):
        try:
            a = (await db.execute(select(RentalAgreement).where(RentalAgreement.id == aid).with_for_update().execution_options(populate_existing=True))).scalar_one()  # two runs meet here
            for c in (await _find(db, cu, company_id, property_id, period, [a.id], kind))["ready"]:
                inv = await bs.create_recurring(db, cu, c, run_id)
                created.append({"id": str(inv.id), "invoice_no": inv.invoice_no, "total": str(inv.total), "currency": inv.currency})
            await db.commit()
        except Exception as exc:
            await db.rollback()
            detail = getattr(exc, "code", type(exc).__name__)
            failed.append({"agreement_id": str(aid), "code": detail, "message": getattr(exc, "message", "Could not be created")})
            cu = await _again(db, cu)
    run = (await db.execute(select(BillingRun).where(BillingRun.id == run_id).with_for_update().execution_options(populate_existing=True))).scalar_one()
    run.status, run.committed_at = "PARTIAL" if failed else "COMMITTED", utc_now()
    run.invoice_count += len(created)
    run.result = {"created": [*run.result.get("created", []), *created], "failed": failed}
    await audit(db, cu, "billing_run.committed", "BillingRun", run.id, new={"created": len(created), "failed": failed})
    await db.commit()
    return ok({"id": str(run_id), "status": run.status, "created": created, "failed": failed})


async def _again(db: AsyncSession, cu: CurrentUser) -> CurrentUser:
    """A rollback expires the loaded user; load it again for the rest of the run."""
    from app.core.deps import load_current_user
    return await load_current_user(db, cu.id, cu.session_id) or cu


@router.get("/billing-runs")
async def list_runs(page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(require_permission("invoices", "view")), db: AsyncSession = Depends(get_db)):
    companies = select(Property.company_id).where(cu.property_filter())
    stmt = select(BillingRun).where(BillingRun.company_id.in_(companies), BillingRun.status != "PREVIEW").order_by(BillingRun.created_at.desc())
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    users = await usernames(db)
    return ok([{**row(r), "created_by_name": users.get(r.created_by)} for r in rows], page=page, page_size=page_size, total=total)


# ------------------------------------------------------------------------------- price changes for the past (BR-PRC-004)
@router.get("/agreements/{agreement_id}/billing-differences")
async def billing_differences(agreement_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("invoices", "view")), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id)
    numbers = dict((await db.execute(select(Invoice.id, Invoice.invoice_no).where(Invoice.agreement_id == a.id))).tuples().all())
    return ok([json_safe({**d, "id": f"{d['charge_code']}:{d['period_start']}:{d['unit_id']}", "invoice_no": numbers.get(d["invoice_id"]), "currency": a.currency}) for d in await bs.differences(db, a)])


@router.post("/agreements/{agreement_id}/billing-differences", status_code=201)
async def settle_differences(agreement_id: uuid.UUID, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("invoices", "create")), db: AsyncSession = Depends(get_db)):
    """Too little billed: a draft adjustment invoice. Too much billed: a credit note, which follows its approval rules."""
    if again := await o.start():
        return again
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    found, made = await bs.differences(db, a), {"invoice_id": None, "credit_notes": 0}
    if not found:
        raise conflict("NO_DIFFERENCES", "Everything that was billed matches the agreement", "អ្វីដែលបានចេញវិក្កយបត្រត្រូវនឹងកិច្ចសន្យា")
    names = await charge_names(db, a.company_id)
    more = [d for d in found if d["difference"] > 0]
    if more:
        inv = await bs.draft(db, company_id=a.company_id, property_id=a.property_id, tenant_id=a.primary_tenant_id, agreement_id=a.id, currency=a.currency, due_date=date.today() + timedelta(days=7), grace_days=0, related_id=more[0]["invoice_id"], user_id=cu.id, lines=[
            {"charge_code": d["charge_code"], "description": f"Adjustment {names.get(d['charge_code'], (d['charge_code'],))[0]} {d['period_start']:%d/%m/%Y} - {d['period_end']:%d/%m/%Y}", "amount": d["difference"], "source": "ADJUSTMENT",
             "unit_id": uuid.UUID(d["unit_id"]) if d["unit_id"] else None, "period_start": d["period_start"], "period_end": d["period_end"], "dedupe_key": f"A:{a.id}:{d['unit_id']}:{d['charge_code']}:{d['period_start']}:{a.current_version_id}"} for d in more])
        made["invoice_id"] = str(inv.id)
    for invoice_id in dict.fromkeys(d["invoice_id"] for d in found if d["difference"] < 0):
        inv = await bs.lock_invoice(db, invoice_id)
        if inv.status in ("DRAFT", "CANCELLED") or await bs.credit_waiting(db, inv.id):
            continue
        lines = {ln.id: ln for ln in await bs.lines_of(db, inv.id)}
        wanted = [(d["invoice_line_id"], min(-d["difference"], lines[d["invoice_line_id"]].amount - lines[d["invoice_line_id"]].discount - lines[d["invoice_line_id"]].credited)) for d in found if d["invoice_id"] == invoice_id and d["difference"] < 0]
        rows = await bs.credit_lines(db, inv, wanted)
        tax = sum((x.tax_amount for x in rows), Decimal("0"))
        await bs.propose_credit(db, cu, inv, sum((x.amount for x in rows), Decimal("0")) + tax, tax, "Price changed for a period already billed", "CREDIT", rows)
        made["credit_notes"] += 1
    await audit(db, cu, "invoice.differences_settled", "Agreement", a.id, new=made)
    return await o.finish(ok(made))
