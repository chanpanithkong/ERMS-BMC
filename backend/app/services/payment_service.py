"""Payments, allocation, tenant credits, refunds, cashier sessions (SRS 6.9, 8.5, 10.6-10.9)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, unprocessable
from app.models.base import utc_now
from app.models.billing import OPEN_INVOICE, AdvanceRent, CashierSession, Invoice, InvoiceLine, Payment, PaymentAllocation, Receipt, Refund, SecurityDeposit, TenantCredit
from app.models.expense import ExpensePayment
from app.models.finance import BankAccount
from app.models.org import Branch, Company, Currency
from app.models.property import Property
from app.models.tenant import Tenant
from app.services import posting
from app.services.messaging import raise_event
from app.services.billing import money
from app.services.billing_service import allocate, lines_of, minor_units, undo_advance  # noqa: F401
from app.services.charges import PAY_ORDER, category
from app.services.common import audit
from app.services.numbering import next_number
from app.services.posting import ZERO, L, Source

METHODS = ("CASH", "BANK_TRANSFER", "CARD", "E_PAYMENT", "OTHER")


# ------------------------------------------------------------------------------- allocation order (10.6, E10)
async def open_invoices(db: AsyncSession, tenant_id: uuid.UUID, scope: Any = True, currency: Optional[str] = None, lock: bool = False) -> List[Invoice]:
    """Oldest due date first, then late fees, utilities, services, rent. Requests for deposit or advance rent come last."""
    q = select(Invoice).join(Property, Property.id == Invoice.property_id).where(Invoice.tenant_id == tenant_id, Invoice.status.in_(OPEN_INVOICE), Invoice.outstanding > 0, scope)
    if currency:
        q = q.where(Invoice.currency == currency)
    q = q.order_by(Invoice.id)
    rows = list((await db.execute(q.with_for_update(of=Invoice).execution_options(populate_existing=True) if lock else q)).scalars())
    first: Dict[uuid.UUID, int] = {}
    for iid, code in (await db.execute(select(InvoiceLine.invoice_id, InvoiceLine.charge_code).where(InvoiceLine.invoice_id.in_([r.id for r in rows])))).all():
        first[iid] = min(first.get(iid, 9), PAY_ORDER.get(category(code), 5))
    return sorted(rows, key=lambda r: (r.invoice_type in ("DEPOSIT_REQUEST", "ADVANCE_RENT"), r.due_date, first.get(r.id, 9), r.invoice_no or ""))


def propose(amount: Decimal, invoices: Sequence[Invoice]) -> List[Tuple[Invoice, Decimal]]:
    out = []
    for inv in invoices:
        if inv.invoice_type in ("DEPOSIT_REQUEST", "ADVANCE_RENT"):
            continue  # BR-PAY-003: only when the cashier chooses them
        part = min(amount, inv.outstanding)
        if part > 0:
            out.append((inv, part))
            amount -= part
    return out


async def convert(db: AsyncSession, company_id: uuid.UUID, amount: Decimal, source: str, target: str, day: date) -> Tuple[Decimal, Decimal, Optional[Any]]:
    """(converted, residue below the minor unit, rate row) - E12, E13."""
    if source == target:
        return amount, ZERO, None
    r = await posting.rate_on(db, company_id, source, target, day)
    if r is None:
        raise unprocessable("RATE_MISSING", f"Enter an exchange rate between {source} and {target} for this date first", "សូមបញ្ចូលអត្រាប្តូរប្រាក់សម្រាប់ថ្ងៃនេះជាមុនសិន")
    raw = amount * r.rate if r.from_currency == source else amount / r.rate
    done = money(raw, await minor_units(db, target))
    return done, (raw - done).quantize(Decimal("0.000001")), r


# ------------------------------------------------------------------------------- recording
async def money_account(db: AsyncSession, company_id: uuid.UUID, method: str, bank_account_id: Optional[uuid.UUID]) -> Any:
    if bank_account_id is None:
        return f"PAYMENT:{method}"
    b = await db.get(BankAccount, bank_account_id)
    if b is None or b.company_id != company_id or not b.is_active or method == "CASH":
        raise unprocessable("INVALID_BANK_ACCOUNT", "Choose an active bank account of the company", "សូមជ្រើសរើសគណនីធនាគារសកម្មរបស់ក្រុមហ៊ុន")
    return b.account_id


async def open_session(db: AsyncSession, user_id: uuid.UUID) -> Optional[CashierSession]:
    return (await db.execute(select(CashierSession).where(CashierSession.cashier_id == user_id, CashierSession.status == "OPEN").with_for_update())).scalar_one_or_none()


async def need_session(db: AsyncSession, user_id: Optional[uuid.UUID]) -> CashierSession:
    s = await open_session(db, user_id) if user_id else None
    if s is None:
        raise conflict("NO_OPEN_SESSION", "Open your cashier session before handling cash", "សូមបើកវេនបេឡាករជាមុនសិន")
    return s


async def record(db: AsyncSession, cu: Any, *, prop: Property, tenant_id: Optional[uuid.UUID], payment_date: date, method: str, tendered: Decimal, tendered_currency: str, currency: str, reference: Optional[str], key: str,
                 bank_account_id: Optional[uuid.UUID] = None, chosen: Optional[Sequence[Tuple[uuid.UUID, Decimal]]] = None, notes: Optional[str] = None) -> Tuple[Payment, Receipt]:
    """One transaction: payment, allocations, tenant credit, deposit or advance rent, journal, receipt (AT-PAY-01)."""
    uid = cu.id if cu else None
    if payment_date > date.today():
        raise unprocessable("INVALID_DATE", "The date is in the future", "កាលបរិច្ឆេទស្ថិតនៅពេលអនាគត")
    if method != "CASH" and not (reference or "").strip():
        raise unprocessable("REFERENCE_REQUIRED", "Enter the bank or transaction reference", "សូមបញ្ចូលលេខយោងប្រតិបត្តិការ")
    session = await need_session(db, uid) if method == "CASH" else None
    company = await db.get(Company, prop.company_id)
    amount, residue, rate = await convert(db, company.id, tendered, tendered_currency, currency, payment_date)

    invoices = {i.id: i for i in await open_invoices(db, tenant_id, Invoice.company_id == company.id, currency, lock=True)} if tenant_id else {}
    if chosen is not None:
        for iid, _ in chosen:
            if iid not in invoices:
                raise unprocessable("INVALID_INVOICE", f"Choose open {currency} invoices of this tenant", "សូមជ្រើសរើសវិក្កយបត្រដែលនៅជំពាក់របស់អ្នកជួលនេះ")
        plan = [(invoices[i], x) for i, x in chosen if x > 0]
        if len({i.id for i, _ in plan}) != len(plan):
            raise unprocessable("INVALID_INVOICE", "An invoice is listed twice")
    else:
        plan = propose(amount, list(invoices.values()))
    target = sum((x for _, x in plan), ZERO) if chosen is not None else sum((i.outstanding for i in invoices.values() if i.invoice_type not in ("DEPOSIT_REQUEST", "ADVANCE_RENT")), ZERO)
    if method == "CASH" and rate is not None and target > 0 and amount != target:
        # 10.8: riel notes cannot pay the exact cents. Less than one note of difference counts as paid in full.
        note = (await db.execute(select(Currency.cash_rounding).where(Currency.code == tendered_currency))).scalar_one()
        if abs(amount - target) < (note * rate.rate if rate.from_currency == tendered_currency else note / rate.rate):
            amount, residue = target, amount + residue - target
            plan = plan if chosen is not None else propose(amount, list(invoices.values()))
    if sum((x for _, x in plan), ZERO) > amount:
        raise unprocessable("OVER_ALLOCATION", "The allocations are larger than the payment", "ការបែងចែកលើសពីចំនួនទឹកប្រាក់ដែលបានបង់")
    if amount <= 0:
        raise unprocessable("INVALID_AMOUNT", "The amount is too small", "ចំនួនទឹកប្រាក់តូចពេក")

    branch = await db.get(Branch, prop.branch_id)
    p = Payment(id=uuid.uuid4(), company_id=company.id, property_id=prop.id, tenant_id=tenant_id, payment_no=await next_number(db, "PAYMENT", company, branch, prop.code), payment_date=payment_date, method=method, bank_account_id=bank_account_id,
                reference=(reference or "").strip() or None, tendered_amount=tendered, tendered_currency=tendered_currency, currency=currency, amount=amount, exchange_rate=rate.rate if rate else None,
                rate_source=f"{rate.source} ({rate.effective_date:%d/%m/%Y})" if rate else None, rounding_difference=residue, status="COMPLETED", unidentified=tenant_id is None, cashier_session_id=session.id if session else None,
                idempotency_key=key, notes=notes, created_by=uid)
    db.add(p)
    await db.flush()
    journal = [L(await money_account(db, company.id, method, bank_account_id), debit=amount, tenant_id=tenant_id)]
    left = amount
    for inv, part in plan:
        await allocate(db, inv, part, "PAYMENT", payment_date, uid, payment_id=p.id)
        journal.append(await settle(db, cu, inv, part, p, payment_date))
        left -= part
    if left > 0:
        db.add(TenantCredit(company_id=company.id, property_id=prop.id, tenant_id=tenant_id, currency=currency, source="PAYMENT" if tenant_id else "UNIDENTIFIED", payment_id=p.id, amount=left, remaining=left, created_by=uid))
        journal.append(L("TENANT_CREDIT" if tenant_id else "UNIDENTIFIED", credit=left, tenant_id=tenant_id))
    await posting.post(db, company.id, payment_date, Source("PAYMENT", p.id, "RECEIVE", f"Payment {p.payment_no}"), journal, currency=currency, property_id=prop.id, user_id=uid)
    tenant = await db.get(Tenant, tenant_id) if tenant_id else None
    receipt = Receipt(company_id=company.id, payment_id=p.id, receipt_no=await next_number(db, "RECEIPT", company, branch, prop.code), created_by=uid, snapshot={
        "tenant_code": tenant.tenant_code if tenant else None, "tenant_en": tenant.name_en if tenant else None, "tenant_km": tenant.name_km if tenant else None, "session_no": session.session_no if session else None,
        "cashier": (cu.user.full_name_en if hasattr(cu, "user") else None), "lines": [{"invoice_id": str(i.id), "invoice_no": i.invoice_no, "type": i.invoice_type, "amount": str(x), "outstanding": str(i.outstanding)} for i, x in plan], "credit": str(left)})
    db.add(receipt)
    await db.flush()
    await audit(db, cu, "payment.recorded", "Payment", p.id, new={"payment_no": p.payment_no, "amount": amount, "currency": currency, "tendered": f"{tendered} {tendered_currency}", "method": method, "reference": p.reference, "receipt_no": receipt.receipt_no, "invoices": [i.invoice_no for i, _ in plan], "credit": left})
    await start_agreements(db, cu, [i for i, _ in plan])
    if tenant_id:
        await raise_event(db, "PAYMENT_RECEIVED", p.id, {"number": receipt.receipt_no, "amount": f"{amount:,.{0 if currency == 'KHR' else 2}f}", "currency": currency, "date": f"{payment_date:%d/%m/%Y}", "property": (prop.name_en, prop.name_km)}, tenant_id=tenant_id, prop=prop, href=f"/payments/{p.id}", tenant_href="/portal/payments")
    return p, receipt


async def settle(db: AsyncSession, cu: Any, inv: Invoice, part: Decimal, p: Optional[Payment], day: date) -> L:
    """Credit side for money that reaches an invoice; deposits and advance rent go to their own ledgers. A negative part undoes it."""
    from app.services import deposit_service as ds
    dims = {"agreement_id": inv.agreement_id, "tenant_id": inv.tenant_id}
    if inv.invoice_type == "DEPOSIT_REQUEST":
        await ds.receive(db, cu, inv, part, p, day)
        return L("DEPOSIT", credit=part, **dims)
    if inv.invoice_type == "ADVANCE_RENT":
        await ds.receive_advance(db, cu, inv, part)
        return L("ADVANCE", credit=part, **dims)
    return L("AR", credit=part, **dims)


async def start_agreements(db: AsyncSession, cu: Any, invoices: Sequence[Invoice]) -> None:
    """BR-AGR-004: the deposit or advance rent may have been the last thing an agreement was waiting for."""
    from app.models.agreement import RentalAgreement
    from app.services.agreement_service import try_activate
    for aid in {i.agreement_id for i in invoices if i.agreement_id and i.invoice_type in ("DEPOSIT_REQUEST", "ADVANCE_RENT")}:
        a = (await db.execute(select(RentalAgreement).where(RentalAgreement.id == aid).with_for_update().execution_options(populate_existing=True))).scalar_one()
        if a.status == "SCHEDULED":
            await try_activate(db, cu, a)


# ------------------------------------------------------------------------------- using and moving credit
async def reserved(db: AsyncSession, column: Any, value: uuid.UUID) -> Decimal:
    """Refunds that are asked for or approved but not paid out."""
    return (await db.execute(select(func.sum(Refund.amount)).where(column == value, Refund.status.in_(("PENDING", "APPROVED"))))).scalar() or ZERO


async def lock_credit(db: AsyncSession, credit_id: uuid.UUID) -> Optional[TenantCredit]:
    return (await db.execute(select(TenantCredit).where(TenantCredit.id == credit_id).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()


async def apply_credit(db: AsyncSession, cu: Any, credit: TenantCredit, chosen: Sequence[Tuple[uuid.UUID, Decimal]]) -> None:
    free = credit.remaining - await reserved(db, Refund.credit_id, credit.id)
    if sum((x for _, x in chosen), ZERO) > free:
        raise unprocessable("INSUFFICIENT_CREDIT", f"Only {free} {credit.currency} is available", f"មានតែ {free} {credit.currency}", {"available": str(free)})
    if credit.tenant_id is None:
        raise conflict("TENANT_UNKNOWN", "Assign the receipt to a tenant first", "សូមកំណត់អ្នកជួលជាមុនសិន")
    invoices = {i.id: i for i in await open_invoices(db, credit.tenant_id, Invoice.company_id == credit.company_id, credit.currency, lock=True)}
    used, today = [], date.today()
    for iid, amount in chosen:
        inv = invoices.get(iid)
        if inv is None or amount <= 0:
            raise unprocessable("INVALID_INVOICE", f"Choose open {credit.currency} invoices of this tenant", "សូមជ្រើសរើសវិក្កយបត្រដែលនៅជំពាក់របស់អ្នកជួលនេះ")
        row = await allocate(db, inv, amount, "CREDIT", today, cu.id if cu else None, credit_id=credit.id, payment_id=credit.payment_id)
        credit.remaining -= amount
        await posting.post(db, credit.company_id, today, Source("ALLOCATION", row.id, "APPLY", f"Tenant credit applied to {inv.invoice_no}"),
                           [L("TENANT_CREDIT", debit=amount, tenant_id=credit.tenant_id), await settle(db, cu, inv, amount, None, today)], currency=credit.currency, property_id=credit.property_id, user_id=cu.id if cu else None)
        await audit(db, cu, "credit.applied", "Invoice", inv.id, new={"amount": amount, "credit_left": credit.remaining})
        used.append(inv)
    await start_agreements(db, cu, used)


async def unallocate(db: AsyncSession, cu: Any, p: Payment, chosen: Sequence[Tuple[uuid.UUID, Decimal]]) -> TenantCredit:
    """Take money of a payment off invoices again; it becomes tenant credit that can be placed elsewhere."""
    today, credit = date.today(), (await db.execute(select(TenantCredit).where(TenantCredit.payment_id == p.id).with_for_update())).scalars().first()
    if credit is None:
        credit = TenantCredit(company_id=p.company_id, property_id=p.property_id, tenant_id=p.tenant_id, currency=p.currency, source="PAYMENT", payment_id=p.id, amount=ZERO, remaining=ZERO, created_by=cu.id)
        db.add(credit)
        await db.flush()
    net = await net_allocations(db, p.id)
    for iid, amount in chosen:
        if amount <= 0 or amount > net.get(iid, ZERO):
            raise unprocessable("OVER_ALLOCATION", "This payment covers less than that on the invoice", "ការទូទាត់នេះគ្របដណ្តប់តិចជាងនេះ")
        inv = (await db.execute(select(Invoice).where(Invoice.id == iid).with_for_update().execution_options(populate_existing=True))).scalar_one()
        if inv.invoice_type in ("DEPOSIT_REQUEST", "ADVANCE_RENT"):
            raise conflict("DEPOSIT_LOCKED", "Money for a deposit or advance rent is returned with a refund, not moved here", "ប្រាក់កក់ត្រូវសងវិញតាមការសំណងប្រាក់")
        row = await allocate(db, inv, -amount, "PAYMENT", today, cu.id, payment_id=p.id)
        credit.amount += amount
        credit.remaining += amount
        await posting.post(db, p.company_id, today, Source("ALLOCATION", row.id, "MOVE", f"Payment {p.payment_no} taken off {inv.invoice_no}"), [L("AR", debit=amount, agreement_id=inv.agreement_id, tenant_id=inv.tenant_id), L("TENANT_CREDIT", credit=amount, tenant_id=p.tenant_id)],
                           currency=p.currency, property_id=p.property_id, user_id=cu.id)
        await audit(db, cu, "payment.moved", "Payment", p.id, new={"from_invoice": inv.invoice_no, "amount": amount})
    await db.flush()
    return credit


async def net_allocations(db: AsyncSession, payment_id: uuid.UUID) -> Dict[uuid.UUID, Decimal]:
    q = select(PaymentAllocation.invoice_id, func.sum(PaymentAllocation.amount)).where(PaymentAllocation.payment_id == payment_id).group_by(PaymentAllocation.invoice_id)
    return {i: Decimal(x) for i, x in (await db.execute(q)).all() if x}


async def identify(db: AsyncSession, cu: Any, p: Payment, tenant: Tenant) -> TenantCredit:
    """10.7: an unknown transfer gets its tenant; the money moves to that tenant's credit."""
    credit = (await db.execute(select(TenantCredit).where(TenantCredit.payment_id == p.id, TenantCredit.source == "UNIDENTIFIED").with_for_update())).scalar_one_or_none()
    if not p.unidentified or credit is None or p.status != "COMPLETED":
        raise conflict("INVALID_STATE_TRANSITION", "This payment already has a tenant", "ការទូទាត់នេះមានអ្នកជួលរួចហើយ")
    p.tenant_id, p.unidentified, credit.tenant_id, credit.source = tenant.id, False, tenant.id, "PAYMENT"
    await posting.post(db, p.company_id, date.today(), Source("PAYMENT", p.id, "IDENTIFY", f"Payment {p.payment_no} belongs to {tenant.tenant_code}"), [L("UNIDENTIFIED", debit=credit.remaining), L("TENANT_CREDIT", credit=credit.remaining, tenant_id=tenant.id)],
                       currency=p.currency, property_id=p.property_id, user_id=cu.id)
    await audit(db, cu, "payment.identified", "Payment", p.id, new={"tenant": tenant.tenant_code, "amount": credit.remaining})
    return credit


# ------------------------------------------------------------------------------- reversal (BR-PAY-006)
async def reversible(db: AsyncSession, p: Payment) -> None:
    from app.services import deposit_service as ds
    if p.status != "COMPLETED":
        raise conflict("ALREADY_REVERSED", "This payment is already reversed", "ការទូទាត់នេះត្រូវបានត្រឡប់រួចហើយ")
    for c in (await db.execute(select(TenantCredit).where(TenantCredit.payment_id == p.id))).scalars():
        gone = (await db.execute(select(func.sum(Refund.amount)).where(Refund.credit_id == c.id, Refund.status != "REJECTED"))).scalar() or ZERO
        if gone:
            raise conflict("DEPENDENT_REFUND", "Credit from this payment was refunded. Settle the refund first.", "ឥណទានពីការទូទាត់នេះត្រូវបានសងវិញហើយ")
    await ds.check_can_take_back(db, await net_allocations(db, p.id))


async def reverse(db: AsyncSession, cu: Any, p: Payment, reason: str) -> None:
    """The payment and its receipt stay; every effect is undone with a second entry dated today."""
    await reversible(db, p)
    today, uid = date.today(), cu.id if cu else None
    credits = list((await db.execute(select(TenantCredit).where(TenantCredit.payment_id == p.id).with_for_update())).scalars())
    journal = [L(await money_account(db, p.company_id, p.method, p.bank_account_id), credit=p.amount, tenant_id=p.tenant_id)]
    touched = []
    for iid, amount in (await net_allocations(db, p.id)).items():  # includes what was placed later from its credit
        inv = (await db.execute(select(Invoice).where(Invoice.id == iid).with_for_update().execution_options(populate_existing=True))).scalar_one()
        await allocate(db, inv, -amount, "PAYMENT", today, uid, payment_id=p.id)
        journal.append(await settle(db, cu, inv, -amount, p, today))
        touched.append(inv)
    for c in credits:
        if c.remaining:
            journal.append(L("UNIDENTIFIED" if c.source == "UNIDENTIFIED" else "TENANT_CREDIT", debit=c.remaining, tenant_id=c.tenant_id))
            c.remaining = ZERO
    await posting.post(db, p.company_id, today, Source("PAYMENT", p.id, "REVERSE", f"Reversal of payment {p.payment_no}"), journal, currency=p.currency, property_id=p.property_id, user_id=uid)
    p.status, p.reversed_on, p.reversal_reason = "REVERSED", today, reason
    await audit(db, cu, "payment.reversed", "Payment", p.id, old={"status": "COMPLETED"}, new={"payment_no": p.payment_no, "amount": p.amount, "invoices_open_again": [i.invoice_no for i in touched]}, reason=reason)


# ------------------------------------------------------------------------------- refunds
async def refund_balance(db: AsyncSession, r: Refund) -> Tuple[Any, Decimal, str]:
    """(locked record, amount that may be refunded without this request, mapping key)"""
    from app.services import deposit_service as ds
    if r.source == "CREDIT":
        c = await lock_credit(db, r.credit_id)
        return c, c.remaining, "TENANT_CREDIT"
    if r.source == "DEPOSIT":
        d = (await db.execute(select(SecurityDeposit).where(SecurityDeposit.id == r.deposit_id).with_for_update().execution_options(populate_existing=True))).scalar_one()
        return d, d.balance - await ds.disputed(db, d.id), "DEPOSIT"
    a = (await db.execute(select(AdvanceRent).where(AdvanceRent.id == r.advance_id).with_for_update().execution_options(populate_existing=True))).scalar_one()
    return a, a.balance, "ADVANCE"


async def pay_refund(db: AsyncSession, cu: Any, r: Refund, *, method: str, bank_account_id: Optional[uuid.UUID], reference: Optional[str], paid_on: date, approval_id: Optional[uuid.UUID]) -> None:
    from app.services import deposit_service as ds
    if r.status != "APPROVED":
        raise conflict("INVALID_STATE_TRANSITION", "Only an approved refund can be paid", "អាចបង់បានតែសំណងដែលបានអនុម័ត")
    if method != "CASH" and not (reference or "").strip():
        raise unprocessable("REFERENCE_REQUIRED", "Enter the bank or transaction reference", "សូមបញ្ចូលលេខយោងប្រតិបត្តិការ")
    if paid_on > date.today():
        raise unprocessable("INVALID_DATE", "The date is in the future", "កាលបរិច្ឆេទស្ថិតនៅពេលអនាគត")
    session = await need_session(db, cu.id) if method == "CASH" else None
    holder, balance, key = await refund_balance(db, r)
    if r.amount > balance:
        raise conflict("INSUFFICIENT_CREDIT", f"Only {balance} {r.currency} is left", f"នៅសល់តែ {balance} {r.currency}")
    if r.source == "CREDIT":
        holder.remaining -= r.amount
    elif r.source == "DEPOSIT":
        await ds.add_transaction(db, cu, holder, "REFUND", -r.amount, paid_on, refund_id=r.id, approval_request_id=approval_id)
    else:
        holder.refunded += r.amount
        holder.balance -= r.amount
    agreement_id = getattr(holder, "agreement_id", None)
    dims = {"tenant_id": r.tenant_id, "agreement_id": agreement_id}
    await posting.post(db, r.company_id, paid_on, Source("REFUND", r.id, "PAY", f"Refund {r.refund_no}"), [L(key, debit=r.amount, **dims), L(await money_account(db, r.company_id, method, bank_account_id), credit=r.amount, tenant_id=r.tenant_id)],
                       currency=r.currency, property_id=r.property_id, user_id=cu.id)
    r.status, r.method, r.bank_account_id, r.reference, r.paid_on, r.cashier_session_id = "PAID", method, bank_account_id, (reference or "").strip() or None, paid_on, session.id if session else None
    if r.source == "DEPOSIT":
        await ds.close_if_settled(db, cu, holder)
    await audit(db, cu, "refund.paid", "Refund", r.id, new={"refund_no": r.refund_no, "amount": r.amount, "method": method, "reference": r.reference})
    await raise_event(db, "REFUND_PAID", r.id, {"number": r.refund_no, "amount": f"{r.amount:,.2f}", "currency": r.currency, "date": f"{paid_on:%d/%m/%Y}"}, tenant_id=r.tenant_id, prop=await db.get(Property, r.property_id), href="/payments?tab=refunds", tenant_href="/portal/payments")


# ------------------------------------------------------------------------------- cashier session
async def session_totals(db: AsyncSession, s: CashierSession) -> Dict[str, Decimal]:
    """Float plus cash received minus cash refunded and cash of payments reversed on the day, by currency (in notes received)."""
    out = {c: Decimal(x) for c, x in s.opening_float.items()}
    for c, x in (await db.execute(select(Payment.tendered_currency, func.sum(Payment.tendered_amount)).where(Payment.cashier_session_id == s.id, Payment.status != "REVERSED").group_by(Payment.tendered_currency))).all():
        out[c] = out.get(c, ZERO) + Decimal(x)
    for c, x in (await db.execute(select(Refund.currency, func.sum(Refund.amount)).where(Refund.cashier_session_id == s.id).group_by(Refund.currency))).all():
        out[c] = out.get(c, ZERO) - Decimal(x)
    for c, x in (await db.execute(select(ExpensePayment.currency, func.sum(ExpensePayment.amount)).where(ExpensePayment.session_id == s.id, ExpensePayment.reversed.is_(False)).group_by(ExpensePayment.currency))).all():
        out[c] = out.get(c, ZERO) - Decimal(x)
    return out


async def close_session(db: AsyncSession, cu: Any, s: CashierSession, counted: Dict[str, Decimal], note: Optional[str]) -> None:
    expected = await session_totals(db, s)
    all_ = {c: Decimal(counted.get(c, 0)) for c in {*expected, *counted}}
    variance = {c: all_[c] - expected.get(c, ZERO) for c in all_}
    if any(variance.values()) and not (note or "").strip():
        raise unprocessable("VARIANCE_NOTE_REQUIRED", "The cash differs from what is expected. Explain the difference.", "សាច់ប្រាក់ខុសពីចំនួនរំពឹងទុក។ សូមពន្យល់", {"variance": {k: str(x) for k, x in variance.items()}})
    s.expected, s.counted, s.variance = ({k: str(x) for k, x in d.items()} for d in (expected, all_, variance))
    s.status, s.closed_at, s.note = "CLOSED", utc_now(), note
    await audit(db, cu, "cashier_session.closed", "CashierSession", s.id, new={"session_no": s.session_no, "expected": s.expected, "counted": s.counted, "variance": s.variance}, reason=note)


# ------------------------------------------------------------------------------- conversion residue (J15)
async def post_rounding(db: AsyncSession, today: Optional[date] = None) -> int:
    """Once a month is over, the parts of a cent from currency conversion are booked in one amount."""
    today, done = today or date.today(), 0
    months: Dict[tuple, Decimal] = {}
    q = select(Payment.company_id, Payment.payment_date, Payment.currency, Payment.rounding_difference).where(Payment.rounding_difference != 0, Payment.status == "COMPLETED", Payment.payment_date < today.replace(day=1))
    for company_id, on, currency, x in (await db.execute(q)).all():
        k = (company_id, on.replace(day=1), currency)
        months[k] = months.get(k, ZERO) + x
    for (company_id, month, currency), x in months.items():
        amount, source_id = money(x), uuid.uuid5(company_id, f"{month}:{currency}")
        if not amount or await posting.entries_of(db, "ROUNDING", source_id):
            continue
        period = await posting.period_for(db, company_id, month, must_be_open=False)
        await posting.post(db, company_id, period.end_date if period.status == "OPEN" else today, Source("ROUNDING", source_id, "MONTH", f"Conversion differences {month:%m/%Y}"), [L("PAYMENT:CASH", debit=amount), L("ROUNDING", credit=amount)], currency=currency)
        done += 1
    await db.commit()
    return done
