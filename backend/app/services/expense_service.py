"""Expenses: approval by amount, accrual, payments to vendors, budgets (SRS 6.15, BR-EXP-001/002)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, forbidden, unprocessable
from app.models.auth import ApprovalRequest
from app.models.expense import Expense, ExpenseCategory, ExpenseLine, ExpensePayment, PropertyBudget, Vendor
from app.models.org import Branch, Company
from app.models.property import Property
from app.services import posting
from app.services.approval_service import create_request, on_decision
from app.services.common import audit
from app.services.numbering import next_number
from app.services.options import option
from app.services.posting import L, Source

ZERO = Decimal("0")
OPEN = ("APPROVED", "PARTIALLY_PAID")
COUNTED = ("PENDING", "APPROVED", "PARTIALLY_PAID", "PAID")


def invoice_key(number: Optional[str]) -> Optional[str]:
    return "".join((number or "").upper().split()) or None


@posting.subledger("AP", "Accounts payable")
async def _payable(db: AsyncSession, company_id: uuid.UUID) -> Dict[str, Decimal]:
    return await posting._sums(db, select(Expense.currency, func.sum(Expense.total - Expense.paid)).where(Expense.company_id == company_id, Expense.status.in_(OPEN)).group_by(Expense.currency))


async def spent(db: AsyncSession, property_id: uuid.UUID, category_id: uuid.UUID, year: int, currency: str, exclude: Optional[uuid.UUID] = None) -> Decimal:
    q = (select(func.sum(ExpenseLine.amount)).join(Expense, Expense.id == ExpenseLine.expense_id)
         .where(ExpenseLine.property_id == property_id, Expense.category_id == category_id, Expense.currency == currency, Expense.status.in_(COUNTED), Expense.expense_date >= date(year, 1, 1), Expense.expense_date <= date(year, 12, 31)))
    if exclude:
        q = q.where(Expense.id != exclude)
    return Decimal((await db.execute(q)).scalar() or 0)


async def above_budget(db: AsyncSession, e: Expense, shares: Sequence[Tuple[uuid.UUID, Decimal]]) -> bool:
    by_property: Dict[uuid.UUID, Decimal] = {}
    for property_id, amount in shares:
        by_property[property_id] = by_property.get(property_id, ZERO) + amount
    for property_id, amount in by_property.items():
        b = (await db.execute(select(PropertyBudget).where(PropertyBudget.property_id == property_id, PropertyBudget.category_id == e.category_id, PropertyBudget.year == e.expense_date.year, PropertyBudget.currency == e.currency))).scalar_one_or_none()
        if b and await spent(db, property_id, e.category_id, b.year, e.currency, e.id) + amount > sum((Decimal(m) for m in b.months), ZERO):
            return True
    return False


async def no_duplicate(db: AsyncSession, vendor_id: Optional[uuid.UUID], number: Optional[str]) -> None:
    key = invoice_key(number)
    if vendor_id is None or key is None:
        return
    found = (await db.execute(select(Expense.expense_no).where(Expense.vendor_id == vendor_id, Expense.vendor_invoice_key == key, Expense.status.notin_(("REJECTED", "CANCELLED"))))).scalar()
    if found:
        raise conflict("DUPLICATE_VENDOR_INVOICE", f"This vendor invoice is already recorded as {found}", f"វិក្កយបត្រអ្នកផ្គត់ផ្គង់នេះបានកត់ត្រារួចហើយ ({found})", {"expense_no": found})


async def create(db: AsyncSession, cu: Any, *, prop: Property, category: ExpenseCategory, description: str, amount: Decimal, currency: str, expense_date: date, vendor_id: Optional[uuid.UUID] = None,
                 vendor_invoice_no: Optional[str] = None, due_date: Optional[date] = None, unit_id: Optional[uuid.UUID] = None, building_id: Optional[uuid.UUID] = None, tax: Decimal = ZERO, tax_code_id: Optional[uuid.UUID] = None,
                 shares: Optional[Sequence[Tuple[uuid.UUID, Optional[uuid.UUID], Decimal]]] = None, allocation: Optional[Dict[str, Any]] = None, request_id: Optional[uuid.UUID] = None, approved: bool = False) -> Expense:
    """shares: (property, unit, amount) that add up to the total. approved: the cost was approved where it arose (work order, shared cost)."""
    if vendor_id:
        v = await db.get(Vendor, vendor_id)
        if v is None or v.company_id != prop.company_id or not v.is_active:
            raise unprocessable("INVALID_VENDOR", "Choose an active vendor of the company", "សូមជ្រើសរើសអ្នកផ្គត់ផ្គង់សកម្ម")
    await no_duplicate(db, vendor_id, vendor_invoice_no)
    await posting.period_for(db, prop.company_id, expense_date)
    total = amount + tax
    e = Expense(id=uuid.uuid4(), company_id=prop.company_id, property_id=prop.id, building_id=building_id, unit_id=unit_id, expense_no=await next_number(db, "EXPENSE", await db.get(Company, prop.company_id), await db.get(Branch, prop.branch_id), prop.code),
                vendor_id=vendor_id, vendor_invoice_no=vendor_invoice_no, vendor_invoice_key=invoice_key(vendor_invoice_no) if vendor_id else None, category_id=category.id, description=description[:300], expense_date=expense_date, due_date=due_date,
                currency=currency, amount=amount, tax_code_id=tax_code_id, tax_amount=tax, total=total, paid=ZERO, status="PENDING", maintenance_request_id=request_id, allocation=allocation, created_by=cu.id if cu else None)
    db.add(e)
    await db.flush()
    rows = list(shares or [(prop.id, unit_id, total)])
    if sum((x[2] for x in rows), ZERO) != total:
        raise unprocessable("ALLOCATION_MISMATCH", "The shares do not add up to the total", "ចំណែកមិនស្មើនឹងចំនួនសរុប")
    db.add_all([ExpenseLine(expense_id=e.id, property_id=p, unit_id=u, amount=x) for p, u, x in rows if x])
    e.over_budget = await above_budget(db, e, [(p, x) for p, _, x in rows])
    await audit(db, cu, "expense.created", "Expense", e.id, new={"expense_no": e.expense_no, "total": total, "currency": currency, "vendor_invoice_no": vendor_invoice_no, "over_budget": e.over_budget})
    if approved:
        await post(db, cu, e)
    else:
        roles = ["OWNER"] if e.over_budget and await option(db, "over_budget") == "ESCALATE" else ["PROPMGR", "GM", "OWNER"]
        await create_request(db, cu, request_type="EXPENSE", title=f"Expense {e.expense_no}: {total} {currency}" + (" (over budget)" if e.over_budget else ""), entity_type="Expense", entity_id=e.id, approver_roles=roles, reason=description,
                             limit_type="EXPENSE", amount=await posting.in_usd(db, e.company_id, total, currency), property_id=prop.id)
    return e


async def lines_of(db: AsyncSession, e: Expense) -> List[ExpenseLine]:
    return list((await db.execute(select(ExpenseLine).where(ExpenseLine.expense_id == e.id).order_by(ExpenseLine.amount.desc()))).scalars())


async def post(db: AsyncSession, cu: Any, e: Expense) -> None:
    """BR-ACC-001: the cost counts when it is incurred, not when it is paid."""
    category = await db.get(ExpenseCategory, e.category_id)
    lines = [L(category.mapping_key, debit=x.amount, property_id=x.property_id, unit_id=x.unit_id) for x in await lines_of(db, e)]
    await posting.post(db, e.company_id, e.expense_date, Source("EXPENSE", e.id, "APPROVE", f"Expense {e.expense_no}: {e.description}"), [*lines, L("AP", credit=e.total)], currency=e.currency, property_id=e.property_id, user_id=cu.id if cu else None)
    e.status = "APPROVED"
    e.row_version = (e.row_version or 1) + 1
    await audit(db, cu, "expense.approved", "Expense", e.id, new={"expense_no": e.expense_no, "total": e.total})


@on_decision("EXPENSE")
async def _decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    e = (await db.execute(select(Expense).where(Expense.id == uuid.UUID(req.entity_id)).with_for_update())).scalar_one()
    if e.status != "PENDING":
        raise conflict("INVALID_STATE_TRANSITION", "This expense is no longer waiting", "ចំណាយនេះមិនរង់ចាំទៀតទេ")
    if approved:
        await post(db, cu, e)
    else:
        e.status = "REJECTED"
        e.row_version += 1
        await audit(db, cu, "expense.rejected", "Expense", e.id, new={"expense_no": e.expense_no})


async def pay(db: AsyncSession, cu: Any, e: Expense, *, amount: Decimal, method: str, paid_on: date, bank_account_id: Optional[uuid.UUID], reference: Optional[str]) -> ExpensePayment:
    from app.services import payment_service as ps
    if e.status not in OPEN:
        raise conflict("INVALID_STATE_TRANSITION", "Only an approved expense with an open amount can be paid", "អាចបង់បានតែចំណាយដែលបានអនុម័ត")
    who = (await db.execute(select(ApprovalRequest.decided_by).where(ApprovalRequest.request_type == "EXPENSE", ApprovalRequest.entity_id == str(e.id), ApprovalRequest.status == "APPROVED"))).scalar()
    if who and who == cu.id:
        raise forbidden("Someone else has to pay an expense you approved", "SOD_VIOLATION")
    if amount > e.total - e.paid:
        raise unprocessable("AMOUNT_TOO_HIGH", f"Only {e.total - e.paid} {e.currency} is open", f"នៅសល់តែ {e.total - e.paid} {e.currency}")
    if paid_on > date.today() or paid_on < e.expense_date.replace(day=1):
        raise unprocessable("INVALID_DATE", "The payment date is not possible", "កាលបរិច្ឆេទបង់ប្រាក់មិនត្រឹមត្រូវ")
    if method != "CASH" and not (reference or "").strip():
        raise unprocessable("REFERENCE_REQUIRED", "Enter the bank or transaction reference", "សូមបញ្ចូលលេខយោងប្រតិបត្តិការ")
    session = await ps.need_session(db, cu.id) if method == "CASH" else None
    p = ExpensePayment(id=uuid.uuid4(), expense_id=e.id, company_id=e.company_id, paid_on=paid_on, amount=amount, currency=e.currency, method=method, bank_account_id=bank_account_id, session_id=session.id if session else None, reference=(reference or "").strip() or None, created_by=cu.id)
    db.add(p)
    await posting.post(db, e.company_id, paid_on, Source("EXPENSE_PAYMENT", p.id, "PAY", f"Payment of {e.expense_no}"), [L("AP", debit=amount), L(await ps.money_account(db, e.company_id, method, bank_account_id), credit=amount)], currency=e.currency, property_id=e.property_id, user_id=cu.id)
    e.paid += amount
    e.status = "PAID" if e.paid == e.total else "PARTIALLY_PAID"
    e.row_version += 1
    await audit(db, cu, "expense.paid", "Expense", e.id, new={"expense_no": e.expense_no, "amount": amount, "method": method, "reference": p.reference, "status": e.status})
    return p


async def undo_payment(db: AsyncSession, cu: Any, e: Expense, p: ExpensePayment, reason: str) -> None:
    if p.reversed:
        raise conflict("INVALID_STATE_TRANSITION", "This payment is already reversed", "ការទូទាត់នេះបានបញ្ច្រាសរួចហើយ")
    if p.session_id:
        from app.models.billing import CashierSession
        s = await db.get(CashierSession, p.session_id)
        if s.status != "OPEN":
            raise conflict("SESSION_CLOSED", "The cash of that day was counted already. Record money that comes back as a manual journal: cash against the expense account.", "សាច់ប្រាក់បានរាប់រួចហើយ")
    for j in await posting.entries_of(db, "EXPENSE_PAYMENT", p.id):
        if j.reversal_of_id is None:
            await posting.reverse(db, j, date.today(), "REVERSE", f"Reversal of a payment of {e.expense_no}", cu.id)
    p.reversed = True
    e.paid -= p.amount
    e.status = "PARTIALLY_PAID" if e.paid else "APPROVED"
    e.row_version += 1
    await audit(db, cu, "expense.payment_reversed", "Expense", e.id, new={"expense_no": e.expense_no, "amount": p.amount}, reason=reason)


async def cancel(db: AsyncSession, cu: Any, e: Expense, reason: str) -> None:
    if e.status == "PENDING":
        req = (await db.execute(select(ApprovalRequest).where(ApprovalRequest.request_type == "EXPENSE", ApprovalRequest.entity_id == str(e.id), ApprovalRequest.status == "PENDING").with_for_update())).scalar_one_or_none()
        if req:
            req.status = "CANCELLED"
    elif e.status == "APPROVED" and not e.paid:
        for j in await posting.entries_of(db, "EXPENSE", e.id):
            if j.reversal_of_id is None:
                await posting.reverse(db, j, date.today(), "CANCEL", f"Cancellation of {e.expense_no}", cu.id)
    else:
        raise conflict("INVALID_STATE_TRANSITION", "An expense with payments cannot be cancelled. Reverse the payments first.", "មិនអាចលុបចោលចំណាយដែលបានបង់ប្រាក់ទេ")
    old, e.status, e.cancel_reason = e.status, "CANCELLED", reason
    e.row_version += 1
    await audit(db, cu, "expense.cancelled", "Expense", e.id, old={"status": old}, new={"expense_no": e.expense_no}, reason=reason)
