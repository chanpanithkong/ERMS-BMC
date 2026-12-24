"""Security deposits and advance rent (FR-DEP-001..012, PG-17)."""
import uuid
from decimal import Decimal
from typing import Literal, Optional
from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.posting import in_usd
from app.api.v1.finance_common import Amount, Reason, in_scope, labels, nothing_pending, pdf_response, pending_request, request_view, scoped, usernames
from app.api.v1.payments import DecisionBody, decide_for, request_refund
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, unprocessable
from app.models.agreement import RentalAgreement
from app.models.auth import ApprovalRequest
from app.models.billing import OPEN_INVOICE, AdvanceRent, DepositDeduction, DepositTransaction, Invoice, Payment, Refund, SecurityDeposit
from app.models.property import Property
from app.models.tenant import Tenant
from app.schemas.common import StrictModel, ok
from app.services import deposit_service as ds
from app.services import payment_service as ps
from app.services.approval_service import create_request, on_decision
from app.services.common import audit, json_safe, like, paginate, row
from app.services.finance_documents import settlement_pdf
from app.services.idempotency import Once, once

router = APIRouter(tags=["Deposits"])


@router.get("/deposits")
async def list_deposits(q: Optional[str] = None, status: Optional[str] = None, property_id: Optional[uuid.UUID] = None, branch_id: Optional[uuid.UUID] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(require_permission("deposits", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(SecurityDeposit).join(Property, Property.id == SecurityDeposit.property_id).join(Tenant, Tenant.id == SecurityDeposit.tenant_id).join(RentalAgreement, RentalAgreement.id == SecurityDeposit.agreement_id).where(cu.property_filter())
    if q:
        stmt = stmt.where(or_(*(c.ilike(like(q), escape="\\") for c in (Tenant.name_en, Tenant.name_km, Tenant.tenant_code, RentalAgreement.agreement_no))))
    for column, value in ((SecurityDeposit.status, status), (SecurityDeposit.property_id, property_id), (Property.branch_id, branch_id)):
        if value:
            stmt = stmt.where(column == value)
    rows, total, page, page_size = await paginate(db, stmt.order_by(SecurityDeposit.created_at.desc(), SecurityDeposit.id), page, page_size)
    states = dict((await db.execute(select(RentalAgreement.id, RentalAgreement.status).where(RentalAgreement.id.in_([r.agreement_id for r in rows])))).tuples().all())
    return ok([{**row(d), **n, "agreement_status": states.get(d.agreement_id), "pending": await ds.pending(db, d.id)} for d, n in zip(rows, await labels(db, rows))], page=page, page_size=page_size, total=total)


@router.get("/deposits/{deposit_id}")
async def get_deposit(deposit_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("deposits", "view")), db: AsyncSession = Depends(get_db)):
    d = await scoped(db, cu, SecurityDeposit, deposit_id, "Deposit")
    users = await usernames(db)
    a = await db.get(RentalAgreement, d.agreement_id)
    invoices = dict((await db.execute(select(Invoice.id, Invoice.invoice_no).where(Invoice.tenant_id == d.tenant_id))).tuples().all())
    payments = dict((await db.execute(select(Payment.id, Payment.payment_no).where(Payment.tenant_id == d.tenant_id))).tuples().all())
    deductions = (await db.execute(select(DepositDeduction).where(DepositDeduction.deposit_id == d.id).order_by(DepositDeduction.created_at))).scalars().all()
    refunds = (await db.execute(select(Refund).where(Refund.deposit_id == d.id).order_by(Refund.created_at))).scalars().all()
    adv = (await db.execute(select(AdvanceRent).where(AdvanceRent.agreement_id == d.agreement_id))).scalar_one_or_none()
    unpaid = (await db.execute(select(Invoice).where(Invoice.agreement_id == d.agreement_id, Invoice.status.in_(OPEN_INVOICE), Invoice.currency == d.currency, Invoice.invoice_type.notin_(("DEPOSIT_REQUEST", "ADVANCE_RENT"))).order_by(Invoice.due_date))).scalars().all()
    held_back = await ds.disputed(db, d.id)
    return ok({**row(d), **(await labels(db, [d]))[0], "agreement_status": a.status, "can_settle": a.status in ds.OVER, "disputed": str(held_back), "refundable": str(max(d.balance - held_back - await ds.refund_reserved(db, d.id), Decimal("0"))),
               "transactions": [{**row(t), "invoice_no": invoices.get(t.invoice_id), "payment_no": payments.get(t.payment_id), "by": users.get(t.created_by)} for t in
                                (await db.execute(select(DepositTransaction).where(DepositTransaction.deposit_id == d.id).order_by(DepositTransaction.created_at))).scalars()],
               "deductions": [{**row(x), "invoice_no": invoices.get(x.invoice_id), "by": users.get(x.created_by), "pending_request": request_view(cu, await pending_request(db, "DepositDeduction", x.id))} for x in deductions],
               "refunds": [{**row(r), "pending_request": request_view(cu, await pending_request(db, "Refund", r.id))} for r in refunds],
               "advance": {**row(adv), "refundable": str(adv.balance - await ps.reserved(db, Refund.advance_id, adv.id))} if adv else None,
               "unpaid_invoices": [{"id": str(i.id), "invoice_no": i.invoice_no, "outstanding": str(i.outstanding), "due_date": i.due_date.isoformat()} for i in unpaid], "pending_request": request_view(cu, await pending_request(db, "SecurityDeposit", d.id))})


# ------------------------------------------------------------------------------- deductions
class DeductionBody(StrictModel):
    category: Literal["UNPAID_INVOICE", "DAMAGE", "CLEANING", "TERMINATION_FEE", "OTHER"]
    amount: Amount
    reason: Reason
    evidence: Optional[str] = Field(default=None, max_length=300)
    invoice_id: Optional[uuid.UUID] = None


@router.post("/deposits/{deposit_id}/deductions", status_code=201)
async def propose_deduction(deposit_id: uuid.UUID, payload: DeductionBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("deposits", "create")), db: AsyncSession = Depends(get_db)):
    """BR-DEP-003. More than the deposit holds is allowed: the rest stays owed on the invoice (11.3)."""
    if again := await o.start():
        return again
    d = await scoped(db, cu, SecurityDeposit, deposit_id, "Deposit", lock=True)
    if d.balance <= 0:
        raise conflict("INSUFFICIENT_DEPOSIT", "The deposit holds no money", "ប្រាក់កក់គ្មានសមតុល្យទេ")
    if payload.category == "UNPAID_INVOICE":
        inv = await db.get(Invoice, payload.invoice_id) if payload.invoice_id else None
        if inv is None or inv.agreement_id != d.agreement_id or inv.status not in OPEN_INVOICE or inv.currency != d.currency or inv.invoice_type in ("DEPOSIT_REQUEST", "ADVANCE_RENT"):
            raise unprocessable("INVALID_INVOICE", "Choose an unpaid invoice of this agreement", "សូមជ្រើសរើសវិក្កយបត្រមិនទាន់បង់របស់កិច្ចសន្យានេះ")
        if payload.amount > inv.outstanding:
            raise unprocessable("INVALID_AMOUNT", f"The invoice owes {inv.outstanding}", f"វិក្កយបត្រនៅជំពាក់ {inv.outstanding}")
    elif payload.invoice_id or not (payload.evidence or "").strip():
        raise unprocessable("EVIDENCE_REQUIRED", "Name the evidence: inspection, photos or contractor invoice", "សូមបញ្ជាក់ភស្តុតាង៖ របាយការណ៍ត្រួតពិនិត្យ រូបថត ឬវិក្កយបត្រ")
    x = DepositDeduction(id=uuid.uuid4(), deposit_id=d.id, category=payload.category, proposed_amount=payload.amount, reason=payload.reason, evidence=payload.evidence, invoice_id=payload.invoice_id, created_by=cu.id, applied_amount=Decimal("0"))
    db.add(x)
    await db.flush()
    await _ask(db, cu, d, x)
    await audit(db, cu, "deposit.deduction_proposed", "SecurityDeposit", d.id, new={"category": x.category, "amount": x.proposed_amount}, reason=x.reason)
    return await o.finish(ok({"id": str(x.id), "status": x.status}))


async def _ask(db: AsyncSession, cu: CurrentUser, d: SecurityDeposit, x: DepositDeduction) -> None:
    req = await create_request(db, cu, request_type="DEPOSIT_DEDUCTION", title=f"Deposit deduction {x.proposed_amount} {d.currency}: {x.category.replace('_', ' ').lower()}", entity_type="DepositDeduction", entity_id=x.id, approver_roles=["PROPMGR", "GM", "OWNER"],
                               reason=x.reason, limit_type="DEPOSIT_DEDUCTION", amount=await in_usd(db, d.company_id, x.proposed_amount, d.currency), property_id=d.property_id, payload={"evidence": x.evidence})
    x.approval_request_id = req.id


async def _deduction(db: AsyncSession, cu: CurrentUser, deposit_id: uuid.UUID, deduction_id: uuid.UUID) -> tuple[SecurityDeposit, DepositDeduction]:
    d = await scoped(db, cu, SecurityDeposit, deposit_id, "Deposit", lock=True)
    x = (await db.execute(select(DepositDeduction).where(DepositDeduction.id == deduction_id, DepositDeduction.deposit_id == d.id).with_for_update())).scalar_one_or_none()
    if x is None:
        raise conflict("INVALID_STATE_TRANSITION", "The deduction does not belong to this deposit")
    return d, x


class DeductionDecision(DecisionBody):
    approved_amount: Optional[Amount] = None  # less than proposed = partly approved


@router.post("/deposits/{deposit_id}/deductions/{deduction_id}/approve")
async def decide_deduction(deposit_id: uuid.UUID, deduction_id: uuid.UUID, payload: DeductionDecision, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("approvals", "approve")), db: AsyncSession = Depends(get_db)):
    """FR-DEP-006: full, partial or no approval, within the approver's limit."""
    if again := await o.start():
        return again
    d, x = await _deduction(db, cu, deposit_id, deduction_id)
    req = await pending_request(db, "DepositDeduction", x.id)
    if payload.approved_amount is not None and req is not None:
        if payload.approved_amount > x.proposed_amount:
            raise unprocessable("INVALID_AMOUNT", "Approve at most the proposed amount", "អនុម័តបានច្រើនបំផុតត្រឹមចំនួនដែលបានស្នើ")
        req.amount = await in_usd(db, d.company_id, payload.approved_amount, d.currency)
        req.payload = {**req.payload, "approved_amount": str(payload.approved_amount)}
    result = await decide_for(db, cu, "DepositDeduction", x.id, payload)
    return await o.finish(ok({**result, "deduction_status": x.status, "applied_amount": str(x.applied_amount), "balance": str(d.balance)}))


@on_decision("DEPOSIT_DEDUCTION")
async def _deduction_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    x = (await db.execute(select(DepositDeduction).where(DepositDeduction.id == uuid.UUID(req.entity_id)).with_for_update())).scalar_one()
    if approved:
        await ds.apply_deduction(db, cu, x, Decimal(req.payload.get("approved_amount") or x.proposed_amount), req.id)
    else:
        x.status = "REJECTED"


class NoteBody(StrictModel):
    reason: Reason


@router.post("/deposits/{deposit_id}/deductions/{deduction_id}/dispute")
async def dispute_deduction(deposit_id: uuid.UUID, deduction_id: uuid.UUID, payload: NoteBody, cu: CurrentUser = Depends(require_permission("deposits", "update")), db: AsyncSession = Depends(get_db)):
    """The tenant does not agree: the amount is held back while the rest can be refunded (11.3)."""
    d, x = await _deduction(db, cu, deposit_id, deduction_id)
    if x.status != "PENDING":
        raise conflict("INVALID_STATE_TRANSITION", "Only an open deduction can be marked as disputed", "អាចសម្គាល់ថាមានជម្លោះបានតែការកាត់ដែលកំពុងរង់ចាំ")
    req = await pending_request(db, "DepositDeduction", x.id)
    if req:
        req.status = "CANCELLED"
    x.status, x.decision_note = "DISPUTED", payload.reason
    if d.status == "IN_SETTLEMENT":
        d.status = "DISPUTED"
    await audit(db, cu, "deposit.deduction_disputed", "SecurityDeposit", d.id, new={"amount": x.proposed_amount}, reason=payload.reason)
    await db.commit()
    return ok({"id": str(x.id), "status": x.status, "deposit_status": d.status})


@router.post("/deposits/{deposit_id}/deductions/{deduction_id}/resolve")
async def resolve_dispute(deposit_id: uuid.UUID, deduction_id: uuid.UUID, payload: NoteBody, cu: CurrentUser = Depends(require_permission("deposits", "update")), db: AsyncSession = Depends(get_db)):
    """After the talk with the tenant the deduction goes back to the approver."""
    d, x = await _deduction(db, cu, deposit_id, deduction_id)
    if x.status != "DISPUTED":
        raise conflict("INVALID_STATE_TRANSITION", "This deduction is not disputed")
    x.status, x.decision_note = "PENDING", payload.reason
    await _ask(db, cu, d, x)
    if d.status == "DISPUTED" and not await ds.disputed(db, d.id):
        d.status = "IN_SETTLEMENT"
    await audit(db, cu, "deposit.dispute_resolved", "SecurityDeposit", d.id, reason=payload.reason)
    await db.commit()
    return ok({"id": str(x.id), "status": x.status})


# ------------------------------------------------------------------------------- settlement, refund, transfer
@router.post("/deposits/{deposit_id}/settlement")
async def start_settlement(deposit_id: uuid.UUID, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("deposits", "update")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    d = await scoped(db, cu, SecurityDeposit, deposit_id, "Deposit", lock=True)
    a = await db.get(RentalAgreement, d.agreement_id)
    if a.status not in ds.OVER:
        raise conflict("AGREEMENT_NOT_ENDED", "The deposit is settled after the agreement has ended", "ប្រាក់កក់ត្រូវទូទាត់ក្រោយពេលកិច្ចសន្យាបញ្ចប់")
    await ds.settle(db, cu, d)
    return await o.finish(ok({"id": str(d.id), "status": d.status, "balance": str(d.balance)}))


@router.get("/deposits/{deposit_id}/settlement/pdf")
async def print_settlement(deposit_id: uuid.UUID, language: Literal["EN", "KM", "BILINGUAL"] = "BILINGUAL", cu: CurrentUser = Depends(require_permission("deposits", "view")), db: AsyncSession = Depends(get_db)):
    d = await scoped(db, cu, SecurityDeposit, deposit_id, "Deposit")
    pdf = await settlement_pdf(db, d, language)
    await audit(db, cu, "deposit.statement_printed", "SecurityDeposit", d.id, new={"language": language})
    await db.commit()
    return pdf_response(pdf, "deposit-statement")


class RefundBody(StrictModel):
    amount: Optional[Amount] = None  # default: everything that is not disputed
    reason: Reason


@router.post("/deposits/{deposit_id}/refund", status_code=201)
async def refund_deposit(deposit_id: uuid.UUID, payload: RefundBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("refunds", "create")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    d = await scoped(db, cu, SecurityDeposit, deposit_id, "Deposit", lock=True)
    if await ds.pending(db, d.id):
        raise conflict("PENDING_DEDUCTIONS", "Decide the open deductions first", "សូមសម្រេចលើការកាត់ដែលកំពុងរង់ចាំជាមុនសិន")
    a = await db.get(RentalAgreement, d.agreement_id)
    excess = d.balance - d.required if a.status == "ACTIVE" else None  # a lower deposit after an amendment
    if a.status not in ds.OVER and not (excess and excess > 0):
        raise conflict("AGREEMENT_NOT_ENDED", "The deposit is refunded after the agreement has ended", "ប្រាក់កក់ត្រូវសងវិញក្រោយពេលកិច្ចសន្យាបញ្ចប់")
    available = (excess if excess is not None else d.balance - await ds.disputed(db, d.id)) - await ds.refund_reserved(db, d.id)
    r = await request_refund(db, cu, "DEPOSIT", d, payload.amount or max(available, Decimal("0.01")), payload.reason, available)
    if a.status in ds.OVER and d.status not in ("IN_SETTLEMENT", "DISPUTED"):
        await ds.settle(db, cu, d)
    return await o.finish(ok({"id": str(r.id), "refund_no": r.refund_no, "status": r.status, "amount": str(r.amount)}))


class TransferBody(StrictModel):
    target_agreement_id: uuid.UUID
    amount: Amount
    reason: Reason


@router.post("/deposits/{deposit_id}/transfer", status_code=201)
async def transfer_deposit(deposit_id: uuid.UUID, payload: TransferBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("deposits", "create")), db: AsyncSession = Depends(get_db)):
    """To another agreement of the same tenant, after approval. No cash moves."""
    if again := await o.start():
        return again
    d = await scoped(db, cu, SecurityDeposit, deposit_id, "Deposit", lock=True)
    target = await scoped(db, cu, RentalAgreement, payload.target_agreement_id, "Agreement")
    if target.id == d.agreement_id or target.primary_tenant_id != d.tenant_id or target.currency != d.currency or target.status in ("DRAFT", *ds.OVER):
        raise conflict("INVALID_TARGET", "Choose a running agreement of the same tenant in the same currency", "សូមជ្រើសរើសកិច្ចសន្យាផ្សេងរបស់អ្នកជួលដដែល")
    if await ds.pending(db, d.id):
        raise conflict("PENDING_DEDUCTIONS", "Decide the open deductions first", "សូមសម្រេចលើការកាត់ដែលកំពុងរង់ចាំជាមុនសិន")
    if payload.amount > d.balance - await ds.refund_reserved(db, d.id) - await ds.disputed(db, d.id):
        raise unprocessable("INSUFFICIENT_DEPOSIT", "The deposit does not hold this much", "ប្រាក់កក់មិនគ្រប់គ្រាន់ទេ")
    await nothing_pending(db, "SecurityDeposit", d.id)
    req = await create_request(db, cu, request_type="DEPOSIT_TRANSFER", title=f"Transfer deposit {payload.amount} {d.currency} to {target.agreement_no}", entity_type="SecurityDeposit", entity_id=d.id, approver_roles=["PROPMGR", "GM", "OWNER"], reason=payload.reason,
                               payload={"target": str(target.id), "amount": str(payload.amount)}, property_id=d.property_id)
    return await o.finish(ok({"id": str(d.id), "approval_request_id": str(req.id)}))


@on_decision("DEPOSIT_TRANSFER")
async def _transfer_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    if approved:
        d = (await db.execute(select(SecurityDeposit).where(SecurityDeposit.id == uuid.UUID(req.entity_id)).with_for_update().execution_options(populate_existing=True))).scalar_one()
        target = await db.get(RentalAgreement, uuid.UUID(req.payload["target"]))
        await ds.transfer(db, cu, d, await ds.deposit_of(db, target), Decimal(req.payload["amount"]), req.reason or "")
        if target.status == "SCHEDULED":
            from app.services.agreement_service import try_activate
            await try_activate(db, cu, target)


class AdvanceBody(StrictModel):
    keep_for_last_period: bool


@router.patch("/advance-rent/{advance_id}")
async def change_advance(advance_id: uuid.UUID, payload: AdvanceBody, cu: CurrentUser = Depends(require_permission("deposits", "update")), db: AsyncSession = Depends(get_db)):
    """"Last month's rent": keep the money for the final period instead of using it for the next invoices (11.5)."""
    a = await scoped(db, cu, AdvanceRent, advance_id, "Advance rent", lock=True)
    a.keep_for_last_period = payload.keep_for_last_period
    await audit(db, cu, "advance_rent.updated", "AdvanceRent", a.id, new=payload.model_dump())
    await db.commit()
    return ok({"id": str(a.id), "keep_for_last_period": a.keep_for_last_period})


@router.get("/advance-rent")
async def list_advances(page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(require_permission("deposits", "view")), db: AsyncSession = Depends(get_db)):
    rows, total, page, page_size = await paginate(db, select(AdvanceRent).where(in_scope(cu, AdvanceRent.property_id)).order_by(AdvanceRent.created_at.desc()), page, page_size)
    return ok([json_safe({**row(r), **n}) for r, n in zip(rows, await labels(db, rows))], page=page, page_size=page_size, total=total)


