"""Payments, receipts, tenant credit, refunds, cashier sessions, bank accounts (FR-PAY-001..016)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.finance_common import Amount, Currency3, Money, Reason, in_scope, labels, nothing_pending, pdf_response, pending_request, request_view, scoped, usernames
from app.services.posting import in_usd
from app.api.v1.org import check_currency, company_ids, scoped_branch
from app.api.v1.properties import scoped_property
from app.api.v1.tenants import scoped_tenant
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, forbidden, not_found, unprocessable
from app.models.auth import ApprovalRequest
from app.models.base import utc_now
from app.models.billing import OPEN_INVOICE, AdvanceRent, CashierSession, Invoice, Payment, PaymentAllocation, Receipt, Refund, TenantCredit
from app.models.finance import Account, BankAccount
from app.models.org import Branch, Company, Currency
from app.models.property import Property
from app.models.tenant import Tenant
from app.schemas.common import StrictModel, ok
from app.services import payment_service as ps
from app.services import posting
from app.services.approval_service import create_request, decide, on_decision
from app.services.common import apply_sort, audit, json_safe, like, log_export, paginate, row
from app.services.export_service import render_excel_workbook
from app.services.finance_documents import receipt_pdf, statement, statement_pdf
from app.services.idempotency import Once, once
from app.services.numbering import next_number
from app.services.tenant_service import tenant_filter

router = APIRouter(tags=["Payments"])
Method = Literal["CASH", "BANK_TRANSFER", "CARD", "E_PAYMENT", "OTHER"]


async def _users(cu: CurrentUser = Depends(require_permission("payments", "view"))) -> CurrentUser:
    return cu


# ------------------------------------------------------------------------------- bank accounts
class BankBody(StrictModel):
    company_id: uuid.UUID
    name: str = Field(..., min_length=2, max_length=100)
    bank_name: str = Field(..., min_length=2, max_length=100)
    account_holder: Optional[str] = Field(default=None, max_length=150)
    account_number: str = Field(..., min_length=3, max_length=40)
    currency: Currency3
    account_id: uuid.UUID
    show_on_invoice: bool = True
    is_active: bool = True


@router.get("/bank-accounts")
async def list_bank_accounts(cu: CurrentUser = Depends(_users), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(BankAccount, Account.code).join(Account, Account.id == BankAccount.account_id).where(BankAccount.company_id.in_(select(Property.company_id).where(cu.property_filter()))).order_by(BankAccount.name))).all()
    return ok([{**row(b), "account_code": code} for b, code in rows])


async def _check_bank(db: AsyncSession, cu: CurrentUser, p: BankBody) -> None:
    if not (await db.execute(select(Company.id).where(Company.id == p.company_id, Company.id.in_(company_ids(cu))))).first():
        raise not_found("Company")
    await check_currency(db, p.currency)
    a = await db.get(Account, p.account_id)
    if a is None or a.company_id != p.company_id or a.account_type != "ASSET" or a.is_control or not a.is_postable:
        raise unprocessable("INVALID_ACCOUNT", "Choose a postable asset account", "សូមជ្រើសរើសគណនីទ្រព្យសកម្ម")


@router.post("/bank-accounts", status_code=201)
async def create_bank_account(payload: BankBody, cu: CurrentUser = Depends(require_permission("finance_settings", "create")), db: AsyncSession = Depends(get_db)):
    await _check_bank(db, cu, payload)
    b = BankAccount(**payload.model_dump(), created_by=cu.id)
    db.add(b)
    await audit(db, cu, "bank_account.created", "BankAccount", b.id, new={"name": b.name, "bank": b.bank_name, "currency": b.currency})
    await db.commit()
    return ok(row(b))


@router.put("/bank-accounts/{bank_id}")
async def update_bank_account(bank_id: uuid.UUID, payload: BankBody, cu: CurrentUser = Depends(require_permission("finance_settings", "update")), db: AsyncSession = Depends(get_db)):
    b = (await db.execute(select(BankAccount).where(BankAccount.id == bank_id, BankAccount.company_id.in_(company_ids(cu))).with_for_update())).scalar_one_or_none()
    if b is None or b.company_id != payload.company_id:
        raise not_found("Bank account")
    await _check_bank(db, cu, payload)
    used = (await db.execute(select(Payment.id).where(Payment.bank_account_id == b.id).limit(1))).first()
    if used and (payload.currency != b.currency or payload.account_id != b.account_id):
        raise conflict("IN_USE", "Currency and ledger account cannot change once payments use this bank account", "មិនអាចប្តូរបានទេ ព្រោះមានការទូទាត់ប្រើគណនីនេះ")
    old = {k: getattr(b, k) for k in ("name", "bank_name", "is_active")}
    for k, v in payload.model_dump().items():
        setattr(b, k, v)
    await audit(db, cu, "bank_account.updated", "BankAccount", b.id, old=old, new={k: getattr(b, k) for k in old})
    await db.commit()
    return ok(row(b))


# ------------------------------------------------------------------------------- collecting
@router.get("/payments/tenants")
async def find_payer(q: str, cu: CurrentUser = Depends(require_permission("payments", "create")), db: AsyncSession = Depends(get_db)):
    """Search by name, code or invoice number; shows what each tenant owes."""
    by_invoice = select(Invoice.tenant_id).where(Invoice.invoice_no.ilike(like(q), escape="\\"), in_scope(cu, Invoice.property_id))
    stmt = select(Tenant).where(tenant_filter(cu), or_(Tenant.name_en.ilike(like(q), escape="\\"), Tenant.name_km.ilike(like(q), escape="\\"), Tenant.tenant_code.ilike(like(q), escape="\\"), Tenant.id.in_(by_invoice))).order_by(Tenant.name_en).limit(20)
    rows = (await db.execute(stmt)).scalars().all()
    owed: Dict[uuid.UUID, list] = {}
    for tid, c, x in (await db.execute(select(Invoice.tenant_id, Invoice.currency, func.sum(Invoice.outstanding)).where(Invoice.tenant_id.in_([r.id for r in rows]), Invoice.status.in_(OPEN_INVOICE), in_scope(cu, Invoice.property_id)).group_by(Invoice.tenant_id, Invoice.currency))).all():
        owed.setdefault(tid, []).append({"currency": c, "amount": str(x)})
    return ok([{"id": str(t.id), "tenant_code": t.tenant_code, "name_en": t.name_en, "name_km": t.name_km, "owed": owed.get(t.id, [])} for t in rows])


@router.get("/payments/outstanding")
async def outstanding(tenant_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("payments", "create")), db: AsyncSession = Depends(get_db)):
    """What the tenant owes, in the order in which a payment is applied."""
    t = await scoped_tenant(db, cu, tenant_id)
    rows = await ps.open_invoices(db, t.id, cu.property_filter())
    credits = (await db.execute(select(TenantCredit).where(TenantCredit.tenant_id == t.id, TenantCredit.remaining > 0, in_scope(cu, TenantCredit.property_id)))).scalars().all()
    return ok({"tenant": {"id": str(t.id), "tenant_code": t.tenant_code, "name_en": t.name_en, "name_km": t.name_km},
               "invoices": [{**{k: v for k, v in row(i).items() if k in ("id", "invoice_no", "invoice_type", "currency", "due_date", "period_start", "period_end", "total", "outstanding", "property_id", "status")}, **n, "on_request": i.invoice_type in ("DEPOSIT_REQUEST", "ADVANCE_RENT")} for i, n in zip(rows, await labels(db, rows))],
               "credits": [{"id": str(c.id), "currency": c.currency, "remaining": str(c.remaining), "source": c.source} for c in credits]})


@router.get("/payments/quote")
async def quote(property_id: uuid.UUID, amount: Decimal, currency: str, target: str, on: Optional[date] = None, cu: CurrentUser = Depends(require_permission("payments", "create")), db: AsyncSession = Depends(get_db)):
    """The converted amount and the rate that will be used."""
    prop = await scoped_property(db, cu, property_id)
    done, residue, rate = await ps.convert(db, prop.company_id, amount, currency, target, on or date.today())
    return ok({"amount": str(done), "residue": str(residue), "rate": str(rate.rate) if rate else None, "source": rate.source if rate else None, "effective_date": rate.effective_date.isoformat() if rate else None})


class Part(StrictModel):
    invoice_id: uuid.UUID
    amount: Amount


class PaymentBody(StrictModel):
    property_id: uuid.UUID
    tenant_id: Optional[uuid.UUID] = None  # left out when the sender is not known (10.7)
    payment_date: date
    method: Method
    amount: Amount
    currency: Currency3
    settlement_currency: Currency3 = "USD"
    bank_account_id: Optional[uuid.UUID] = None
    reference: Optional[str] = Field(default=None, max_length=100)
    allocations: Optional[List[Part]] = Field(default=None, max_length=200)  # None = the default order
    notes: Optional[str] = Field(default=None, max_length=1000)
    confirm_duplicate: bool = False


@router.post("/payments", status_code=201)
async def record_payment(payload: PaymentBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("payments", "create")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    prop = await scoped_property(db, cu, payload.property_id)
    if payload.tenant_id:
        await scoped_tenant(db, cu, payload.tenant_id)
        ids = [x.invoice_id for x in payload.allocations or []]
        if ids and len(set((await db.execute(select(Invoice.id).where(Invoice.id.in_(ids), in_scope(cu, Invoice.property_id)))).scalars())) != len(set(ids)):
            raise unprocessable("INVALID_INVOICE", "Choose open invoices of this tenant", "សូមជ្រើសរើសវិក្កយបត្រដែលនៅជំពាក់របស់អ្នកជួលនេះ")
    elif payload.method == "CASH" or payload.allocations:
        raise unprocessable("TENANT_REQUIRED", "Choose the tenant who paid", "សូមជ្រើសរើសអ្នកជួលដែលបានបង់")
    await check_currency(db, payload.currency, payload.settlement_currency)
    if payload.method == "CASH":
        note = (await db.execute(select(Currency.cash_rounding).where(Currency.code == payload.currency))).scalar_one()
        if payload.amount % note:
            raise unprocessable("INVALID_CASH_AMOUNT", f"Cash in {payload.currency} comes in steps of {note.normalize():f}", f"សាច់ប្រាក់ {payload.currency} ត្រូវគុណនឹង {note.normalize():f}")
    if payload.method != "CASH" and payload.reference and not payload.confirm_duplicate:  # BR-PAY-005: a warning, not a block
        same = (await db.execute(select(Payment.payment_no).where(Payment.company_id == prop.company_id, Payment.method == payload.method, Payment.reference == payload.reference.strip(), Payment.status == "COMPLETED").limit(5))).scalars().all()
        if same:
            raise conflict("DUPLICATE_REFERENCE", "A payment with this reference exists already: " + ", ".join(same), "មានការទូទាត់ដែលប្រើលេខយោងនេះរួចហើយ", {"payments": list(same)})
    p, r = await ps.record(db, cu, prop=prop, tenant_id=payload.tenant_id, payment_date=payload.payment_date, method=payload.method, tendered=payload.amount, tendered_currency=payload.currency, currency=payload.settlement_currency,
                           reference=payload.reference, key=f"{cu.id}:{o.key}"[-80:], bank_account_id=payload.bank_account_id, chosen=[(x.invoice_id, x.amount) for x in payload.allocations] if payload.allocations is not None else None, notes=payload.notes)
    return await o.finish(ok({"id": str(p.id), "payment_no": p.payment_no, "status": p.status, "amount": str(p.amount), "currency": p.currency, "exchange_rate": str(p.exchange_rate) if p.exchange_rate else None,
                              "rounding_difference": str(p.rounding_difference), "receipt_id": str(r.id), "receipt_no": r.receipt_no, "allocations": r.snapshot["lines"], "credit": r.snapshot["credit"]}))


@router.get("/payments")
async def list_payments(
    q: Optional[str] = None, status: Optional[str] = None, method: Optional[str] = None, tenant_id: Optional[uuid.UUID] = None, property_id: Optional[uuid.UUID] = None, branch_id: Optional[uuid.UUID] = None, unidentified: bool = False,
    date_from: Optional[date] = None, date_to: Optional[date] = None, sort: Optional[str] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(_users), db: AsyncSession = Depends(get_db),
):
    stmt = select(Payment).join(Property, Property.id == Payment.property_id).outerjoin(Tenant, Tenant.id == Payment.tenant_id).outerjoin(Receipt, Receipt.payment_id == Payment.id).where(cu.property_filter())
    if q:
        stmt = stmt.where(or_(*(c.ilike(like(q), escape="\\") for c in (Payment.payment_no, Payment.reference, Receipt.receipt_no, Tenant.name_en, Tenant.name_km, Tenant.tenant_code))))
    for column, value in ((Payment.status, status), (Payment.method, method), (Payment.tenant_id, tenant_id), (Payment.property_id, property_id), (Property.branch_id, branch_id)):
        if value:
            stmt = stmt.where(column == value)
    if unidentified:
        stmt = stmt.where(Payment.unidentified.is_(True), Payment.status == "COMPLETED")
    if date_from:
        stmt = stmt.where(Payment.payment_date >= date_from)
    if date_to:
        stmt = stmt.where(Payment.payment_date <= date_to)
    rows, total, page, page_size = await paginate(db, apply_sort(stmt, Payment, sort, ("created_at", "payment_no", "payment_date", "amount")), page, page_size)
    receipts = {r.payment_id: r for r in (await db.execute(select(Receipt).where(Receipt.payment_id.in_([p.id for p in rows])))).scalars()}
    users = await usernames(db)
    return ok([{**row(p, "idempotency_key"), **n, "receipt_id": str(receipts[p.id].id) if p.id in receipts else None, "receipt_no": receipts[p.id].receipt_no if p.id in receipts else None, "received_by": users.get(p.created_by)} for p, n in zip(rows, await labels(db, rows))],
              page=page, page_size=page_size, total=total)


@router.get("/payments/{payment_id}")
async def get_payment(payment_id: uuid.UUID, cu: CurrentUser = Depends(_users), db: AsyncSession = Depends(get_db)):
    p = await scoped(db, cu, Payment, payment_id, "Payment")
    users = await usernames(db)
    receipt = (await db.execute(select(Receipt).where(Receipt.payment_id == p.id))).scalar_one_or_none()
    rows = (await db.execute(select(PaymentAllocation, Invoice.invoice_no, Invoice.invoice_type).join(Invoice, Invoice.id == PaymentAllocation.invoice_id).where(PaymentAllocation.payment_id == p.id).order_by(PaymentAllocation.created_at))).all()
    net = await ps.net_allocations(db, p.id)
    credits = (await db.execute(select(TenantCredit).where(TenantCredit.payment_id == p.id))).scalars().all()
    bank = await db.get(BankAccount, p.bank_account_id) if p.bank_account_id else None
    session = await db.get(CashierSession, p.cashier_session_id) if p.cashier_session_id else None
    return ok({**row(p, "idempotency_key"), **(await labels(db, [p]))[0], "receipt": row(receipt) if receipt else None, "received_by": users.get(p.created_by), "bank_account": bank.name if bank else None, "session_no": session.session_no if session else None,
               "allocations": [{**row(a), "invoice_no": no, "invoice_type": kind, "net": str(net.get(a.invoice_id, 0)), "by": users.get(a.created_by)} for a, no, kind in rows], "credits": [row(c) for c in credits],
               "journals": [{"id": str(e.id), "entry_no": e.entry_no, "entry_date": e.entry_date.isoformat(), "description": e.description} for e in await posting.entries_of(db, "PAYMENT", p.id)] if cu.has_permission("journals", "view") else [],
               "pending_request": request_view(cu, await pending_request(db, "Payment", p.id))})


class MoveBody(StrictModel):
    remove: List[Part] = Field(default_factory=list, max_length=200)  # take off these invoices first
    allocations: List[Part] = Field(default_factory=list, max_length=200)


@router.post("/payments/{payment_id}/allocate")
async def reallocate(payment_id: uuid.UUID, payload: MoveBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("payments", "update")), db: AsyncSession = Depends(get_db)):
    """FR-PAY-006: place what is left, or move money between invoices. Every move is a new row."""
    if again := await o.start():
        return again
    p = await scoped(db, cu, Payment, payment_id, "Payment", lock=True)
    if p.status != "COMPLETED" or p.tenant_id is None:
        raise conflict("INVALID_STATE_TRANSITION", "This payment cannot be allocated", "មិនអាចបែងចែកការទូទាត់នេះបានទេ")
    credit = (await db.execute(select(TenantCredit).where(TenantCredit.payment_id == p.id).with_for_update())).scalars().first()
    if payload.remove:
        credit = await ps.unallocate(db, cu, p, [(x.invoice_id, x.amount) for x in payload.remove])
    if payload.allocations:
        if credit is None:
            raise unprocessable("INSUFFICIENT_CREDIT", "Nothing of this payment is left to allocate", "គ្មានប្រាក់នៅសល់សម្រាប់បែងចែកទេ")
        await ps.apply_credit(db, cu, credit, [(x.invoice_id, x.amount) for x in payload.allocations])
    return await o.finish(ok({"id": str(p.id), "credit": str(credit.remaining) if credit else "0.00"}))


class IdentifyBody(StrictModel):
    tenant_id: uuid.UUID


@router.post("/payments/{payment_id}/identify")
async def identify_payment(payment_id: uuid.UUID, payload: IdentifyBody, cu: CurrentUser = Depends(require_permission("payments", "update")), db: AsyncSession = Depends(get_db)):
    p = await scoped(db, cu, Payment, payment_id, "Payment", lock=True)
    credit = await ps.identify(db, cu, p, await scoped_tenant(db, cu, payload.tenant_id))
    await db.commit()
    return ok({"id": str(p.id), "credit_id": str(credit.id), "credit": str(credit.remaining)})


class ReverseBody(StrictModel):
    reason: Reason
    evidence: Optional[str] = Field(default=None, max_length=300)


@router.post("/payments/{payment_id}/reverse")
async def reverse_payment(payment_id: uuid.UUID, payload: ReverseBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("payment_reversals", "create")), db: AsyncSession = Depends(get_db)):
    """BR-PAY-006: always decided by the General Manager or the Owner."""
    if again := await o.start():
        return again
    p = await scoped(db, cu, Payment, payment_id, "Payment", lock=True)
    await ps.reversible(db, p)
    await nothing_pending(db, "Payment", p.id)
    req = await create_request(db, cu, request_type="PAYMENT_REVERSAL", title=f"Reverse payment {p.payment_no}: {p.amount} {p.currency}", entity_type="Payment", entity_id=p.id, approver_roles=["GM", "OWNER"], reason=payload.reason, payload={"evidence": payload.evidence}, property_id=p.property_id)
    return await o.finish(ok({"id": str(p.id), "status": p.status, "approval_request_id": str(req.id)}))


@on_decision("PAYMENT_REVERSAL")
async def _reversal_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    if approved:
        p = (await db.execute(select(Payment).where(Payment.id == uuid.UUID(req.entity_id)).with_for_update().execution_options(populate_existing=True))).scalar_one()
        await ps.reverse(db, cu, p, req.reason or "Reversed")


@router.get("/receipts/{receipt_id}/pdf")
async def print_receipt(receipt_id: uuid.UUID, language: Literal["EN", "KM", "BILINGUAL"] = "BILINGUAL", format: Literal["A4", "80MM"] = "A4", cu: CurrentUser = Depends(_users), db: AsyncSession = Depends(get_db)):
    r = (await db.execute(select(Receipt).where(Receipt.id == receipt_id).with_for_update())).scalar_one_or_none()
    if r is None:
        raise not_found("Receipt")
    p = await scoped(db, cu, Payment, r.payment_id, "Receipt")
    pdf = await receipt_pdf(db, r, p, language, format)
    r.print_count += 1
    await audit(db, cu, "receipt.printed", "Receipt", r.id, new={"receipt_no": r.receipt_no, "format": format, "copy": r.print_count > 1})
    await db.commit()
    return pdf_response(pdf, r.receipt_no)


# ------------------------------------------------------------------------------- tenant credit and refunds
@router.get("/tenant-credits")
async def list_credits(tenant_id: Optional[uuid.UUID] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(_users), db: AsyncSession = Depends(get_db)):
    stmt = select(TenantCredit).where(in_scope(cu, TenantCredit.property_id), TenantCredit.remaining > 0).order_by(TenantCredit.created_at.desc(), TenantCredit.id)
    if tenant_id:
        stmt = stmt.where(TenantCredit.tenant_id == tenant_id)
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    numbers = dict((await db.execute(select(Payment.id, Payment.payment_no).where(Payment.id.in_([r.payment_id for r in rows if r.payment_id])))).tuples().all())
    return ok([{**row(r), **n, "payment_no": numbers.get(r.payment_id), "available": str(r.remaining - await ps.reserved(db, Refund.credit_id, r.id))} for r, n in zip(rows, await labels(db, rows))], page=page, page_size=page_size, total=total)


class ApplyBody(StrictModel):
    allocations: List[Part] = Field(..., min_length=1, max_length=200)


@router.post("/tenant-credits/{credit_id}/apply")
async def use_credit(credit_id: uuid.UUID, payload: ApplyBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("payments", "update")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    c = await scoped(db, cu, TenantCredit, credit_id, "Tenant credit", lock=True)
    await ps.apply_credit(db, cu, c, [(x.invoice_id, x.amount) for x in payload.allocations])
    return await o.finish(ok({"id": str(c.id), "remaining": str(c.remaining)}))


class RefundBody(StrictModel):
    source: Literal["CREDIT", "ADVANCE"] = "CREDIT"  # deposits have their own refund on the deposit page
    source_id: uuid.UUID
    amount: Amount
    reason: Reason


async def request_refund(db: AsyncSession, cu: CurrentUser, source: str, holder: Any, amount: Decimal, reason: str, available: Decimal) -> Refund:
    if amount > available:
        raise unprocessable("INSUFFICIENT_CREDIT", f"Only {available} {holder.currency} can be refunded", f"អាចសងវិញបានតែ {available} {holder.currency}", {"available": str(available)})
    prop = await db.get(Property, holder.property_id)
    column = {"CREDIT": "credit_id", "DEPOSIT": "deposit_id", "ADVANCE": "advance_id"}[source]
    r = Refund(id=uuid.uuid4(), company_id=holder.company_id, property_id=holder.property_id, tenant_id=holder.tenant_id, refund_no=await next_number(db, "REFUND", await db.get(Company, holder.company_id), await db.get(Branch, prop.branch_id), prop.code),
               source=source, amount=amount, currency=holder.currency, status="PENDING", reason=reason, created_by=cu.id, **{column: holder.id})
    db.add(r)
    await db.flush()
    await create_request(db, cu, request_type="REFUND", title=f"Refund {r.refund_no}: {amount} {r.currency}", entity_type="Refund", entity_id=r.id, approver_roles=["GM", "OWNER"], reason=reason, limit_type="REFUND",
                         amount=await in_usd(db, r.company_id, amount, r.currency), property_id=r.property_id, payload={"source": source})
    return r


@router.post("/refunds", status_code=201)
async def create_refund(payload: RefundBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("refunds", "create")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    if payload.source == "CREDIT":
        holder = await scoped(db, cu, TenantCredit, payload.source_id, "Tenant credit", lock=True)
        available = holder.remaining - await ps.reserved(db, Refund.credit_id, holder.id)
        if holder.tenant_id is None:
            raise conflict("TENANT_UNKNOWN", "Assign the receipt to a tenant first", "សូមកំណត់អ្នកជួលជាមុនសិន")
    else:
        holder = await scoped(db, cu, AdvanceRent, payload.source_id, "Advance rent", lock=True)
        available = holder.balance - await ps.reserved(db, Refund.advance_id, holder.id)
    r = await request_refund(db, cu, payload.source, holder, payload.amount, payload.reason, available)
    return await o.finish(ok({"id": str(r.id), "refund_no": r.refund_no, "status": r.status}))


@on_decision("REFUND")
async def _refund_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    r = (await db.execute(select(Refund).where(Refund.id == uuid.UUID(req.entity_id)).with_for_update())).scalar_one()
    r.status = "APPROVED" if approved else "REJECTED"


class DecisionBody(StrictModel):
    decision: Literal["APPROVE", "REJECT"]
    comment: Optional[str] = Field(default=None, max_length=1000)


async def decide_for(db: AsyncSession, cu: CurrentUser, entity_type: str, entity_id: uuid.UUID, payload: DecisionBody) -> Dict[str, Any]:
    req = await pending_request(db, entity_type, entity_id)
    if req is None:
        raise conflict("INVALID_STATE_TRANSITION", "Nothing is waiting for approval", "គ្មានអ្វីកំពុងរង់ចាំការអនុម័តទេ")
    if payload.decision == "REJECT" and len((payload.comment or "").strip()) < 3:
        raise unprocessable("REASON_REQUIRED", "Give a reason", "សូមបញ្ជាក់មូលហេតុ")
    return await decide(db, cu, req.id, payload.decision == "APPROVE", payload.comment)


@router.post("/refunds/{refund_id}/approve")
async def approve_refund(refund_id: uuid.UUID, payload: DecisionBody, cu: CurrentUser = Depends(require_permission("refunds", "approve")), db: AsyncSession = Depends(get_db)):
    r = await scoped(db, cu, Refund, refund_id, "Refund")
    result = await decide_for(db, cu, "Refund", r.id, payload)
    await db.commit()
    return ok(result)


class PayBody(StrictModel):
    method: Method
    paid_on: date
    bank_account_id: Optional[uuid.UUID] = None
    reference: Optional[str] = Field(default=None, max_length=100)


@router.post("/refunds/{refund_id}/pay")
async def pay_refund(refund_id: uuid.UUID, payload: PayBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("refunds", "create")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    r = await scoped(db, cu, Refund, refund_id, "Refund", lock=True)
    req = (await db.execute(select(ApprovalRequest).where(ApprovalRequest.request_type == "REFUND", ApprovalRequest.entity_id == str(r.id)))).scalar_one()
    if req.decided_by == cu.id:
        raise forbidden("Someone else has to pay out a refund you approved", "SOD_VIOLATION")
    await ps.pay_refund(db, cu, r, method=payload.method, bank_account_id=payload.bank_account_id, reference=payload.reference, paid_on=payload.paid_on, approval_id=req.id)
    return await o.finish(ok({"id": str(r.id), "status": r.status}))


@router.get("/refunds")
async def list_refunds(status: Optional[str] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(require_permission("refunds", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(Refund).where(in_scope(cu, Refund.property_id)).order_by(Refund.created_at.desc(), Refund.id)
    if status:
        stmt = stmt.where(Refund.status == status)
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok([{**row(r), **n, "pending_request": request_view(cu, await pending_request(db, "Refund", r.id)) if r.status == "PENDING" else None} for r, n in zip(rows, await labels(db, rows))], page=page, page_size=page_size, total=total)


# ------------------------------------------------------------------------------- cashier sessions (FR-PAY-011, PG-31)
Cash = Dict[Currency3, Money]


class OpenBody(StrictModel):
    branch_id: uuid.UUID
    opening_float: Cash


class CloseBody(StrictModel):
    counted: Cash
    note: Optional[str] = Field(default=None, max_length=1000)


async def _session(db: AsyncSession, cu: CurrentUser, session_id: uuid.UUID) -> CashierSession:
    s = (await db.execute(select(CashierSession).where(CashierSession.id == session_id, CashierSession.branch_id.in_(cu.branch_ids())).with_for_update())).scalar_one_or_none()
    if s is None:
        raise not_found("Cashier session")
    return s


@router.post("/cashier-sessions", status_code=201)
async def open_session(payload: OpenBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("payments", "create")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    branch = await scoped_branch(db, cu, payload.branch_id)
    if payload.opening_float:
        await check_currency(db, *payload.opening_float)
    if await ps.open_session(db, cu.id):
        raise conflict("SESSION_ALREADY_OPEN", "Close your open session first", "សូមបិទវេនដែលកំពុងបើកជាមុនសិន")
    s = CashierSession(company_id=branch.company_id, branch_id=branch.id, cashier_id=cu.id, session_no=await next_number(db, "SESSION", await db.get(Company, branch.company_id), branch), opened_at=utc_now(), opening_float={k: str(v) for k, v in payload.opening_float.items()}, created_by=cu.id)
    db.add(s)
    await audit(db, cu, "cashier_session.opened", "CashierSession", s.id, new={"session_no": s.session_no, "float": s.opening_float})
    return await o.finish(ok({"id": str(s.id), "session_no": s.session_no, "status": s.status}))


@router.post("/cashier-sessions/{session_id}/close")
async def close_session(session_id: uuid.UUID, payload: CloseBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("payments", "create")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    s = await _session(db, cu, session_id)
    if s.cashier_id != cu.id:
        raise forbidden("Only the cashier who opened a session can close it")
    if s.status != "OPEN":
        raise conflict("INVALID_STATE_TRANSITION", "The session is already closed", "វេននេះបានបិទហើយ")
    await ps.close_session(db, cu, s, payload.counted, payload.note)
    return await o.finish(ok({"id": str(s.id), "status": s.status, "expected": s.expected, "counted": s.counted, "variance": s.variance}))


class ReviewBody(StrictModel):
    note: Optional[str] = Field(default=None, max_length=1000)


@router.post("/cashier-sessions/{session_id}/review")
async def review_session(session_id: uuid.UUID, payload: ReviewBody, cu: CurrentUser = Depends(_users), db: AsyncSession = Depends(get_db)):
    """A second person confirms the count: the accountant, or whoever approves payment reversals."""
    s = await _session(db, cu, session_id)
    if not (cu.has_permission("payments", "update") or cu.has_permission("payment_reversals", "approve")):
        raise forbidden()
    if s.cashier_id == cu.id:
        raise forbidden("Someone else has to review your session", "SOD_VIOLATION")
    if s.status != "CLOSED":
        raise conflict("INVALID_STATE_TRANSITION", "Only a closed session can be reviewed", "អាចពិនិត្យបានតែវេនដែលបានបិទ")
    s.status, s.reviewed_by, s.review_note = "REVIEWED", cu.id, payload.note
    await audit(db, cu, "cashier_session.reviewed", "CashierSession", s.id, new={"variance": s.variance}, reason=payload.note)
    await db.commit()
    return ok({"id": str(s.id), "status": s.status})


@router.get("/cashier-sessions")
async def list_sessions(status: Optional[str] = None, mine: bool = False, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(_users), db: AsyncSession = Depends(get_db)):
    """Cashiers see their own sessions; reviewers and auditors those of their branches."""
    all_ = cu.has_permission("payments", "update") or cu.has_permission("payment_reversals", "view")
    stmt = select(CashierSession).where(CashierSession.branch_id.in_(cu.branch_ids())).order_by(CashierSession.opened_at.desc())
    if mine or not all_:
        stmt = stmt.where(CashierSession.cashier_id == cu.id)
    if status:
        stmt = stmt.where(CashierSession.status == status)
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    users, branches = await usernames(db), dict((await db.execute(select(Branch.id, Branch.code))).tuples().all())
    out = []
    for s in rows:
        # The cashier counts blind: the expected amount shows only after closing.
        out.append({**row(s), "cashier": users.get(s.cashier_id), "reviewed_by_name": users.get(s.reviewed_by), "branch_code": branches.get(s.branch_id), "is_mine": s.cashier_id == cu.id,
                    "payments": (await db.execute(select(func.count(Payment.id)).where(Payment.cashier_session_id == s.id))).scalar()})
    return ok(out, page=page, page_size=page_size, total=total)


# ------------------------------------------------------------------------------- tenant statement (FR-BILL-013)
async def _statement_user(cu: CurrentUser = Depends(require_permission("tenants", "view"))) -> CurrentUser:
    if not (cu.has_permission("invoices", "view") or cu.has_permission("payments", "view")):
        raise forbidden()
    return cu


@router.get("/tenants/{tenant_id}/statement")
async def tenant_statement(tenant_id: uuid.UUID, date_from: Optional[date] = None, date_to: Optional[date] = None, currency: str = "USD", format: Literal["json", "pdf", "xlsx"] = "json", language: Literal["EN", "KM", "BILINGUAL"] = "BILINGUAL",
                           cu: CurrentUser = Depends(_statement_user), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id)
    data = await statement(db, t, cu.property_filter(), currency, date_from, date_to)
    if format == "json":
        return ok(json_safe(data))
    await log_export(db, cu, "TENANT_STATEMENT", {"tenant": t.tenant_code, "from": date_from, "to": date_to}, len(data["rows"]))
    await db.commit()
    if format == "pdf":
        return pdf_response(await statement_pdf(db, t, data, language), f"statement-{t.tenant_code}")
    wb = render_excel_workbook(sheet_title=f"Statement {t.tenant_code}", headers=["Date", "Document", "Description", "Charge", "Payment", "Balance"], rows=[[x["date"].isoformat(), x["document"], x["text"], x["debit"], x["credit"], x["balance"]] for x in data["rows"]])
    return Response(wb, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="statement-{t.tenant_code}.xlsx"'})


