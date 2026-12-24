"""Security deposits and advance rent: liabilities with their own append-only ledger (SRS 6.10, 8.6, 11)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Dict, Optional
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, unprocessable
from app.models.agreement import AgreementVersion, RentalAgreement
from app.models.billing import AdvanceRent, DepositDeduction, DepositTransaction, Invoice, Payment, Refund, SecurityDeposit
from app.models.property import Property
from app.services import billing_service as bs
from app.services import posting
from app.services.common import audit
from app.services.posting import ZERO, L, Source

CATEGORIES = {"UNPAID_INVOICE": None, "DAMAGE": "DAMAGE", "CLEANING": "SERVICE", "TERMINATION_FEE": "TERMINATION_FEE", "OTHER": "OTHER"}  # -> charge code of the new invoice
OVER = ("CANCELLED", "TERMINATED", "EXPIRED", "RENEWED")  # agreements whose deposit can be settled


async def deposit_of(db: AsyncSession, a: RentalAgreement, create: bool = True, lock: bool = True) -> Optional[SecurityDeposit]:
    q = select(SecurityDeposit).where(SecurityDeposit.agreement_id == a.id, SecurityDeposit.currency == a.currency)
    d = (await db.execute(q.with_for_update().execution_options(populate_existing=True) if lock else q)).scalar_one_or_none()
    if d is None and create:
        d = SecurityDeposit(company_id=a.company_id, property_id=a.property_id, agreement_id=a.id, tenant_id=a.primary_tenant_id, currency=a.currency, required=ZERO, balance=ZERO, status="REQUIRED")
        db.add(d)
        await db.flush()
    return d


async def advance_of(db: AsyncSession, a: RentalAgreement, create: bool = True) -> Optional[AdvanceRent]:
    adv = (await db.execute(select(AdvanceRent).where(AdvanceRent.agreement_id == a.id, AdvanceRent.currency == a.currency).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if adv is None and create:
        adv = AdvanceRent(company_id=a.company_id, property_id=a.property_id, agreement_id=a.id, tenant_id=a.primary_tenant_id, currency=a.currency, received=ZERO, applied=ZERO, refunded=ZERO, balance=ZERO)
        db.add(adv)
        await db.flush()
    return adv


def set_status(d: SecurityDeposit) -> None:
    if d.status in ("IN_SETTLEMENT", "DISPUTED", "TRANSFERRED", "CLOSED", "WAIVED") and not (d.status == "WAIVED" and d.balance):
        return
    d.status = "HELD" if d.balance >= d.required and d.balance > 0 else "PARTIALLY_HELD" if d.balance > 0 else "REQUIRED"


async def add_transaction(db: AsyncSession, cu: Any, d: SecurityDeposit, kind: str, amount: Decimal, day: date, **link: Any) -> DepositTransaction:
    """The only place where a deposit balance changes. `d` must be locked."""
    if d.balance + amount < 0:
        raise unprocessable("INSUFFICIENT_DEPOSIT", f"The deposit holds only {d.balance} {d.currency}", f"ប្រាក់កក់នៅសល់តែ {d.balance} {d.currency}", {"balance": str(d.balance)})
    t = DepositTransaction(deposit_id=d.id, txn_type=kind, amount=amount, txn_date=day, created_by=cu.id if cu else None, **link)
    db.add(t)
    d.balance += amount
    set_status(d)
    await db.flush()
    await audit(db, cu, f"deposit.{kind.lower()}", "SecurityDeposit", d.id, new={"amount": amount, "balance": d.balance})
    return t


# ------------------------------------------------------------------------------- asking for the money
async def request_money(db: AsyncSession, cu: Any, a: RentalAgreement) -> None:
    """Issue what the current version asks for and was not requested yet: at approval, and a top-up after an amendment."""
    v = (await db.execute(select(AgreementVersion).where(AgreementVersion.id == a.current_version_id))).scalar_one()
    if v.deposit_required > 0 or await deposit_of(db, a, create=False):
        d = await deposit_of(db, a)
        d.required = v.deposit_required
        if not a.deposit_waived:
            await _request(db, cu, a, v, "DEPOSIT_REQUEST", "DEPOSIT", v.deposit_required - await _asked(db, a, "DEPOSIT_REQUEST") - await _moved_in(db, d) - await carried(db, a))
        set_status(d)
    if v.advance_rent > 0:
        await advance_of(db, a)
        if not a.advance_waived:
            await _request(db, cu, a, v, "ADVANCE_RENT", "ADVANCE_RENT", v.advance_rent - await _asked(db, a, "ADVANCE_RENT"))


async def _asked(db: AsyncSession, a: RentalAgreement, kind: str) -> Decimal:
    return (await db.execute(select(func.sum(Invoice.total)).where(Invoice.agreement_id == a.id, Invoice.invoice_type == kind, Invoice.status != "CANCELLED"))).scalar() or ZERO


async def _moved_in(db: AsyncSession, d: SecurityDeposit) -> Decimal:
    return (await db.execute(select(func.sum(DepositTransaction.amount)).where(DepositTransaction.deposit_id == d.id, DepositTransaction.txn_type == "TRANSFER_IN"))).scalar() or ZERO


async def previous_term(db: AsyncSession, agreement_id: uuid.UUID) -> Optional[uuid.UUID]:
    from app.models.lease_end import RenewalOffer
    return (await db.execute(select(RenewalOffer.agreement_id).where(RenewalOffer.new_agreement_id == agreement_id))).scalar()


async def carried(db: AsyncSession, a: RentalAgreement) -> Decimal:
    """FR-REN: the deposit of the running term that will move to its renewal, so only the difference is asked for."""
    before = await previous_term(db, a.id)
    d = (await db.execute(select(SecurityDeposit).join(RentalAgreement, RentalAgreement.id == SecurityDeposit.agreement_id).where(SecurityDeposit.agreement_id == before, RentalAgreement.status == "ACTIVE", SecurityDeposit.currency == a.currency))).scalar_one_or_none() if before else None
    return max(d.balance - await refund_reserved(db, d.id), ZERO) if d else ZERO


async def _request(db: AsyncSession, cu: Any, a: RentalAgreement, v: AgreementVersion, kind: str, code: str, amount: Decimal) -> None:
    if amount <= 0:
        return
    text = {"DEPOSIT": "Security deposit", "ADVANCE_RENT": "Advance rent"}[code]
    inv = await bs.draft(db, company_id=a.company_id, property_id=a.property_id, tenant_id=a.primary_tenant_id, agreement_id=a.id, currency=a.currency, due_date=max(v.effective_from, date.today()), grace_days=0,
                         lines=[{"charge_code": code, "description": f"{text} for agreement {a.agreement_no}", "amount": amount}], kind=kind, user_id=cu.id if cu else None)
    await bs.issue(db, cu, inv)


async def withdraw_requests(db: AsyncSession, cu: Any, a: RentalAgreement, reason: str, kinds: tuple[str, ...] = ("DEPOSIT_REQUEST", "ADVANCE_RENT")) -> None:
    """Unpaid requests of a cancelled agreement, or of a waived deposit, are cancelled. A part-paid one stays."""
    q = select(Invoice).where(Invoice.agreement_id == a.id, Invoice.invoice_type.in_(kinds), Invoice.status == "ISSUED").with_for_update()
    for inv in (await db.execute(q)).scalars().all():
        await bs.cancel(db, cu, inv, reason)


# ------------------------------------------------------------------------------- receiving (called by payments)
async def receive(db: AsyncSession, cu: Any, inv: Invoice, amount: Decimal, p: Optional[Payment], day: date) -> None:
    a = await db.get(RentalAgreement, inv.agreement_id)
    d = await deposit_of(db, a)
    if amount > 0:
        await add_transaction(db, cu, d, "TOP_UP" if await _other_requests(db, inv) else "RECEIPT", amount, day, payment_id=p.id if p else None, invoice_id=inv.id)
    else:  # a reversed payment: the approval of the reversal covers the correction
        req = await _approval(db, "PAYMENT_REVERSAL", p.id if p else None)
        await add_transaction(db, cu, d, "ADJUSTMENT", amount, day, payment_id=p.id if p else None, invoice_id=inv.id, approval_request_id=req, note="Payment reversed")


async def _other_requests(db: AsyncSession, inv: Invoice) -> bool:
    return (await db.execute(select(Invoice.id).where(Invoice.agreement_id == inv.agreement_id, Invoice.invoice_type == "DEPOSIT_REQUEST", Invoice.status == "PAID", Invoice.id != inv.id).limit(1))).first() is not None


async def _approval(db: AsyncSession, kind: str, entity_id: Optional[uuid.UUID]) -> Optional[uuid.UUID]:
    from app.models.auth import ApprovalRequest
    return (await db.execute(select(ApprovalRequest.id).where(ApprovalRequest.request_type == kind, ApprovalRequest.entity_id == str(entity_id)).order_by(ApprovalRequest.created_at.desc()).limit(1))).scalar()


async def receive_advance(db: AsyncSession, cu: Any, inv: Invoice, amount: Decimal) -> None:
    adv = await advance_of(db, await db.get(RentalAgreement, inv.agreement_id))
    if adv.balance + amount < 0:
        raise conflict("ADVANCE_USED", "The advance rent was already used for invoices", "ថ្លៃជួលបង់មុនត្រូវបានប្រើរួចហើយ")
    adv.received += amount
    adv.balance += amount


async def check_can_take_back(db: AsyncSession, allocations: Dict[uuid.UUID, Decimal]) -> None:
    for iid, amount in allocations.items():
        inv = await db.get(Invoice, iid)
        if inv.invoice_type == "DEPOSIT_REQUEST":
            d = (await db.execute(select(SecurityDeposit).where(SecurityDeposit.agreement_id == inv.agreement_id, SecurityDeposit.currency == inv.currency))).scalar_one()
            if d.balance < amount:
                raise conflict("INSUFFICIENT_DEPOSIT", "The deposit was already used or refunded", "ប្រាក់កក់ត្រូវបានប្រើ ឬសងវិញរួចហើយ")
        elif inv.invoice_type == "ADVANCE_RENT":
            a = (await db.execute(select(AdvanceRent).where(AdvanceRent.agreement_id == inv.agreement_id, AdvanceRent.currency == inv.currency))).scalar_one()
            if a.balance < amount:
                raise conflict("ADVANCE_USED", "The advance rent was already used for invoices", "ថ្លៃជួលបង់មុនត្រូវបានប្រើរួចហើយ")


# ------------------------------------------------------------------------------- deductions and settlement
async def pending(db: AsyncSession, deposit_id: uuid.UUID) -> int:
    return (await db.execute(select(func.count(DepositDeduction.id)).where(DepositDeduction.deposit_id == deposit_id, DepositDeduction.status == "PENDING"))).scalar() or 0


async def disputed(db: AsyncSession, deposit_id: uuid.UUID) -> Decimal:
    return (await db.execute(select(func.sum(DepositDeduction.proposed_amount)).where(DepositDeduction.deposit_id == deposit_id, DepositDeduction.status == "DISPUTED"))).scalar() or ZERO


async def apply_deduction(db: AsyncSession, cu: Any, x: DepositDeduction, approved: Decimal, request_id: uuid.UUID) -> None:
    """J9: charge damage and the like on an invoice, then settle the invoice from the deposit. What the deposit cannot cover stays owed."""
    d = (await db.execute(select(SecurityDeposit).where(SecurityDeposit.id == x.deposit_id).with_for_update().execution_options(populate_existing=True))).scalar_one()
    today, uid = date.today(), cu.id if cu else None
    if x.invoice_id:
        inv = await bs.lock_invoice(db, x.invoice_id)
        approved = min(approved, inv.outstanding)
        if approved <= 0:
            raise conflict("INVOICE_PAID", "The invoice was paid in the meantime. Reject this deduction.", "វិក្កយបត្រត្រូវបានបង់ហើយ។ សូមបដិសេធការកាត់នេះ")
    else:
        inv = await bs.draft(db, company_id=d.company_id, property_id=d.property_id, tenant_id=d.tenant_id, agreement_id=d.agreement_id, currency=d.currency, due_date=today, grace_days=0, user_id=uid,
                             lines=[{"charge_code": CATEGORIES[x.category], "description": x.reason[:280], "amount": approved}])
        await bs.issue(db, cu, inv)
        x.invoice_id = inv.id
    amount = min(approved, d.balance, inv.outstanding)
    if amount > 0:
        await add_transaction(db, cu, d, "DEDUCTION_APPLIED", -amount, today, invoice_id=inv.id, deduction_id=x.id, approval_request_id=request_id)
        row = await bs.allocate(db, inv, amount, "DEPOSIT", today, uid, deposit_id=d.id)
        dims = {"agreement_id": d.agreement_id, "tenant_id": d.tenant_id}
        await posting.post(db, d.company_id, today, Source("ALLOCATION", row.id, "DEPOSIT", f"Deposit applied to {inv.invoice_no}"), [L("DEPOSIT", debit=amount, **dims), L("AR", credit=amount, **dims)], currency=d.currency, property_id=d.property_id, user_id=uid)
    x.status, x.approved_amount, x.applied_amount = "APPLIED", approved, amount
    await audit(db, cu, "deposit.deduction_applied", "SecurityDeposit", d.id, new={"category": x.category, "proposed": x.proposed_amount, "approved": approved, "applied": amount, "invoice_no": inv.invoice_no}, reason=x.reason)
    await close_if_settled(db, cu, d)


async def settle(db: AsyncSession, cu: Any, d: SecurityDeposit) -> None:
    if await pending(db, d.id):
        raise conflict("PENDING_DEDUCTIONS", "Decide the open deductions first", "សូមសម្រេចលើការកាត់ដែលកំពុងរង់ចាំជាមុនសិន")
    if d.status not in ("CLOSED", "TRANSFERRED"):
        d.status = "DISPUTED" if await disputed(db, d.id) else "IN_SETTLEMENT"
        d.settled_on = d.settled_on or date.today()
        await audit(db, cu, "deposit.settlement_started", "SecurityDeposit", d.id, new={"balance": d.balance})
        from app.services.messaging import raise_event
        a, prop = await db.get(RentalAgreement, d.agreement_id), await db.get(Property, d.property_id)
        await raise_event(db, "DEPOSIT_SETTLEMENT", d.id, {"number": a.agreement_no, "amount": f"{d.balance:,.2f}", "currency": d.currency, "property": (prop.name_en, prop.name_km)}, tenant_id=a.primary_tenant_id, prop=prop, href=f"/deposits/{d.id}", tenant_href="/portal")
    await close_if_settled(db, cu, d)


async def close_if_settled(db: AsyncSession, cu: Any, d: SecurityDeposit) -> None:
    if d.status in ("IN_SETTLEMENT", "DISPUTED") and d.balance == 0 and not await pending(db, d.id):
        d.status = "CLOSED"
        await audit(db, cu, "deposit.closed", "SecurityDeposit", d.id)


async def transfer(db: AsyncSession, cu: Any, source: SecurityDeposit, target: SecurityDeposit, amount: Decimal, note: str) -> None:
    """Paired rows, no cash; the liability moves between the two agreements (FR-DEP-009)."""
    today = date.today()
    out = await add_transaction(db, cu, source, "TRANSFER_OUT", -amount, today, other_deposit_id=target.id, note=note)
    await add_transaction(db, cu, target, "TRANSFER_IN", amount, today, other_deposit_id=source.id, note=note)
    await posting.post(db, source.company_id, today, Source("DEPOSIT_TRANSFER", out.id, "TRANSFER", "Deposit transfer between agreements"),
                       [L("DEPOSIT", debit=amount, agreement_id=source.agreement_id, tenant_id=source.tenant_id, property_id=source.property_id), L("DEPOSIT", credit=amount, agreement_id=target.agreement_id, tenant_id=target.tenant_id, property_id=target.property_id)],
                       currency=source.currency, property_id=source.property_id, user_id=cu.id if cu else None)
    if source.balance == 0:
        source.status = "TRANSFERRED"
        source.settled_on = today


async def refund_reserved(db: AsyncSession, deposit_id: uuid.UUID) -> Decimal:
    return (await db.execute(select(func.sum(Refund.amount)).where(Refund.deposit_id == deposit_id, Refund.status.in_(("PENDING", "APPROVED"))))).scalar() or ZERO


# ------------------------------------------------------------------------------- upgrade from Phase 2
async def bring_in_old_funds(db: AsyncSession) -> int:
    """Phase 2 only noted that a deposit or advance rent had arrived. Turn those notes into requests, payments and
    ledger entries, once. The old rows stay as they are."""
    from app.models.agreement import AgreementFund
    from app.models.property import Property
    from app.services import payment_service as ps
    done = 0
    waiting = select(RentalAgreement).join(AgreementVersion, AgreementVersion.id == RentalAgreement.current_version_id).where(
        RentalAgreement.status.in_(("APPROVED", "AWAITING_SIGNATURE", "SCHEDULED", "ACTIVE", "CANCELLED")), (AgreementVersion.deposit_required > 0) | (AgreementVersion.advance_rent > 0),
        RentalAgreement.id.notin_(select(Invoice.agreement_id).where(Invoice.agreement_id.is_not(None), Invoice.invoice_type.in_(("DEPOSIT_REQUEST", "ADVANCE_RENT")))))
    for aid in [a.id for a in (await db.execute(waiting)).scalars()]:
        a = (await db.execute(select(RentalAgreement).where(RentalAgreement.id == aid).with_for_update().execution_options(populate_existing=True))).scalar_one()
        funds = (await db.execute(select(AgreementFund).where(AgreementFund.agreement_id == a.id, AgreementFund.voided.is_(False)).order_by(AgreementFund.received_on))).scalars().all()
        if a.status == "CANCELLED" and not funds:
            continue
        await request_money(db, None, a)
        prop = await db.get(Property, a.property_id)
        for f in funds:
            key = f"phase2-fund:{f.id}"
            if (await db.execute(select(Payment.id).where(Payment.idempotency_key == key))).first():
                continue
            kind = "DEPOSIT_REQUEST" if f.kind == "DEPOSIT" else "ADVANCE_RENT"
            inv = (await db.execute(select(Invoice).where(Invoice.agreement_id == a.id, Invoice.invoice_type == kind, Invoice.outstanding > 0).limit(1))).scalar_one_or_none()
            await ps.record(db, None, prop=prop, tenant_id=a.primary_tenant_id, payment_date=f.received_on, method="OTHER", tendered=f.amount, tendered_currency=a.currency, currency=a.currency, reference=f.reference, key=key,
                            chosen=[(inv.id, min(f.amount, inv.outstanding))] if inv else [], notes="Taken over from the entry made before payments existed")
        if a.status == "CANCELLED":
            await withdraw_requests(db, None, a, "Agreement cancelled")
        await db.commit()
        done += 1
    return done
