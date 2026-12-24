"""The figures behind dashboards and reports, each defined once (SRS 20.1, BR-RPT-001).

Invoiced = lines of issued invoices by the period they are for, without tax. Collected = money received, by the day it was received.
Receivable = what is still open. Recognised = posted journals. They are never added together."""
import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import AssetType
from app.models.base import as_utc
from app.models.billing import NON_POSTING, CreditNote, DepositTransaction, Invoice, InvoiceLine, Payment, PaymentAllocation, SecurityDeposit
from app.models.expense import Expense, ExpenseCategory, ExpenseLine
from app.models.unit import RentableUnit, UnitStatusHistory
from app.services.charges import category

ZERO, CENT = Decimal("0"), Decimal("0.01")
Ids = Sequence[uuid.UUID]
INCURRED = ("APPROVED", "PARTIALLY_PAID", "PAID")


def local_day(at: datetime) -> date:
    return as_utc(at).astimezone().date()


# ------------------------------------------------------------------------------- units
async def unit_states(db: AsyncSession, props: Ids, day: date) -> Dict[uuid.UUID, str]:
    """Status of every unit at the end of `day`. Units registered later are left out."""
    homes = RentableUnit.property_id.in_(props) & RentableUnit.unit_type_id.not_in(select(AssetType.unit_type_id))  # vehicles are not part of occupancy
    now = dict((await db.execute(select(RentableUnit.id, RentableUnit.status).where(homes))).tuples().all())
    if day >= date.today():
        return now
    end = datetime.combine(day + timedelta(days=1), time.min).astimezone()
    out: Dict[uuid.UUID, str] = {}
    q = select(UnitStatusHistory.unit_id, UnitStatusHistory.to_status).join(RentableUnit, RentableUnit.id == UnitStatusHistory.unit_id).where(homes, UnitStatusHistory.created_at < end)
    for unit_id, status in (await db.execute(q.order_by(UnitStatusHistory.created_at))).all():
        out[unit_id] = status
    return out


def occupancy(states: Iterable[str]) -> Dict[str, Any]:
    n: Dict[str, int] = defaultdict(int)
    for s in states:
        n[s] += 1
    total = sum(n.values()) - n["RETIRED"]
    lettable = total - n["UNAVAILABLE"]
    return {"units": total, "occupied": n["OCCUPIED"], "vacant": n["AVAILABLE"], "reserved": n["RESERVED"], "maintenance": n["UNDER_MAINTENANCE"], "unavailable": n["UNAVAILABLE"], "rate": pct(n["OCCUPIED"], lettable)}


def pct(part: Any, whole: Any) -> Optional[Decimal]:
    return (Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.1"), "ROUND_HALF_UP") if whole else None


# ------------------------------------------------------------------------------- invoiced
def net(ln: InvoiceLine) -> Decimal:
    """Without tax, after discount and credit notes. A write-off does not make it smaller: the income was invoiced."""
    return ln.amount - ln.discount - ln.credited


async def written_off(db: AsyncSession, line_ids: Any) -> Dict[uuid.UUID, Decimal]:
    from app.models.billing import CreditNoteLine
    q = select(CreditNoteLine.invoice_line_id, func.sum(CreditNoteLine.amount)).join(CreditNote, CreditNote.id == CreditNoteLine.credit_note_id).where(CreditNote.kind == "WRITE_OFF", CreditNote.status == "ISSUED", CreditNoteLine.invoice_line_id.in_(line_ids))
    return {a: Decimal(b) for a, b in (await db.execute(q.group_by(CreditNoteLine.invoice_line_id))).all()}


async def billed(db: AsyncSession, props: Ids, start: date, end: date, kinds: Tuple[str, ...] = ("RENT",)) -> List[Tuple[Invoice, InvoiceLine, Decimal]]:
    """Lines whose period begins in start..end (without a period: by the invoice date)."""
    begins = func.coalesce(InvoiceLine.period_start, Invoice.period_start, Invoice.issue_date)
    q = (select(Invoice, InvoiceLine).join(InvoiceLine, InvoiceLine.invoice_id == Invoice.id)
         .where(Invoice.property_id.in_(props), Invoice.status.notin_(("DRAFT", "CANCELLED")), Invoice.invoice_type.notin_(NON_POSTING), begins >= start, begins <= end).order_by(begins, Invoice.invoice_no, InvoiceLine.line_no))
    rows = [(i, x) for i, x in (await db.execute(q)).tuples() if category(x.charge_code) in kinds]
    lost = await written_off(db, [x.id for _, x in rows])
    return [(i, x, net(x) + lost.get(x.id, ZERO)) for i, x in rows]


def begins(i: Invoice, x: InvoiceLine) -> date:
    return x.period_start or i.period_start or i.issue_date


# ------------------------------------------------------------------------------- what part of an invoice is rent, utilities, ...
def split(amount: Decimal, weights: Sequence[Decimal]) -> List[Decimal]:
    """Largest remainder, also for negative amounts."""
    whole = sum(weights, ZERO)
    if not whole:
        return [amount, *[ZERO] * (len(weights) - 1)] if weights else []
    exact = [amount * w / whole for w in weights]
    out = [x.quantize(CENT, "ROUND_DOWN") for x in exact]
    left = int((amount - sum(out, ZERO)) / CENT)
    step = CENT if left > 0 else -CENT
    for i in sorted(range(len(out)), key=lambda i: abs(exact[i] - out[i]), reverse=True)[:abs(left)]:
        out[i] += step
    return out


async def lines_by_invoice(db: AsyncSession, ids: Iterable[uuid.UUID]) -> Dict[uuid.UUID, List[InvoiceLine]]:
    out: Dict[uuid.UUID, List[InvoiceLine]] = defaultdict(list)
    ids = list(set(ids))
    for at in range(0, len(ids), 500):
        for x in (await db.execute(select(InvoiceLine).where(InvoiceLine.invoice_id.in_(ids[at:at + 500])).order_by(InvoiceLine.line_no))).scalars():
            out[x.invoice_id].append(x)
    return out


def portions(amount: Decimal, lines: Sequence[InvoiceLine]) -> List[Tuple[InvoiceLine, Decimal]]:
    """Payments settle an invoice as a whole; its lines share them in proportion to what they still charge, tax included."""
    def weight(x: InvoiceLine) -> Decimal:
        full = x.amount - x.discount
        return net(x) + (x.tax_amount * net(x) / full if full else ZERO)
    weights = [weight(x) for x in lines]
    if not sum(weights, ZERO):
        weights = [x.amount - x.discount + x.tax_amount for x in lines]
    return list(zip(lines, split(amount, weights)))


# ------------------------------------------------------------------------------- collected
Settled = Tuple[PaymentAllocation, Invoice, Optional[Payment], InvoiceLine, Decimal]


async def collected(db: AsyncSession, props: Ids, start: date, end: date, kinds: Tuple[str, ...] = ("RENT",), sources: Tuple[str, ...] = ("PAYMENT",)) -> List[Settled]:
    """Money that reached lines of these kinds, by the day it was applied; undone payments count negative on the day they were undone."""
    q = (select(PaymentAllocation, Invoice, Payment).join(Invoice, Invoice.id == PaymentAllocation.invoice_id).outerjoin(Payment, Payment.id == PaymentAllocation.payment_id)
         .where(Invoice.property_id.in_(props), Invoice.invoice_type.notin_(NON_POSTING), PaymentAllocation.source.in_(sources), PaymentAllocation.allocated_on >= start, PaymentAllocation.allocated_on <= end)
         .order_by(PaymentAllocation.allocated_on, PaymentAllocation.created_at))
    rows = (await db.execute(q)).all()
    lines = await lines_by_invoice(db, (i.id for _, i, _ in rows))
    return [(a, i, p, x, part) for a, i, p in rows for x, part in portions(a.amount, lines[i.id]) if part and category(x.charge_code) in kinds]


# ------------------------------------------------------------------------------- receivable
async def receivable(db: AsyncSession, props: Ids, day: date, tenant_id: Optional[uuid.UUID] = None) -> List[Tuple[Invoice, Decimal]]:
    """What was open at the end of `day`: total less payments and credit notes up to that day."""
    q = select(Invoice).where(Invoice.property_id.in_(props), Invoice.status != "DRAFT", Invoice.invoice_type.notin_(NON_POSTING), Invoice.issue_date <= day)
    if tenant_id:
        q = q.where(Invoice.tenant_id == tenant_id)
    rows = [i for i in (await db.execute(q.order_by(Invoice.due_date, Invoice.invoice_no))).scalars() if i.status != "CANCELLED" or local_day(i.cancelled_at) > day]
    ids = select(Invoice.id).where(Invoice.property_id.in_(props))
    paid = dict((await db.execute(select(PaymentAllocation.invoice_id, func.sum(PaymentAllocation.amount)).where(PaymentAllocation.invoice_id.in_(ids), PaymentAllocation.allocated_on <= day).group_by(PaymentAllocation.invoice_id))).tuples().all())
    less = dict((await db.execute(select(CreditNote.invoice_id, func.sum(CreditNote.applied_to_invoice)).where(CreditNote.invoice_id.in_(ids), CreditNote.status == "ISSUED", CreditNote.issue_date <= day).group_by(CreditNote.invoice_id))).tuples().all())
    out = [(i, i.total - Decimal(paid.get(i.id) or 0) - Decimal(less.get(i.id) or 0)) for i in rows]
    return [(i, x) for i, x in out if x]


async def receivable_lines(db: AsyncSession, rows: Sequence[Tuple[Invoice, Decimal]], kinds: Tuple[str, ...]) -> List[Tuple[Invoice, InvoiceLine, Decimal]]:
    lines = await lines_by_invoice(db, (i.id for i, _ in rows))
    return [(i, x, part) for i, amount in rows for x, part in portions(amount, lines[i.id]) if part and category(x.charge_code) in kinds]


def days_overdue(i: Invoice, day: date) -> int:
    return (day - i.due_date).days


def is_overdue(i: Invoice, day: date) -> bool:
    return day > i.due_date + timedelta(days=i.grace_days)


def bucket(i: Invoice, day: date) -> str:
    n = days_overdue(i, day)
    return "not_due" if n < 0 else "b30" if n <= 30 else "b60" if n <= 60 else "b90" if n <= 90 else "b91"


# ------------------------------------------------------------------------------- deposits and expenses
async def deposits(db: AsyncSession, props: Ids, day: date) -> List[Tuple[SecurityDeposit, Decimal]]:
    q = select(DepositTransaction.deposit_id, func.sum(DepositTransaction.amount)).join(SecurityDeposit, SecurityDeposit.id == DepositTransaction.deposit_id).where(SecurityDeposit.property_id.in_(props), DepositTransaction.txn_date <= day).group_by(DepositTransaction.deposit_id)
    sums = {a: Decimal(b) for a, b in (await db.execute(q)).all()}
    rows = {d.id: d for d in (await db.execute(select(SecurityDeposit).where(SecurityDeposit.property_id.in_(props)))).scalars()}
    return [(rows[i], x) for i, x in sums.items() if x]


async def incurred(db: AsyncSession, props: Ids, start: date, end: date) -> List[Tuple[Expense, ExpenseLine, ExpenseCategory]]:
    """Approved expenses by the day they arose, one row for each property or unit that bears a share."""
    q = (select(Expense, ExpenseLine, ExpenseCategory).join(ExpenseLine, ExpenseLine.expense_id == Expense.id).join(ExpenseCategory, ExpenseCategory.id == Expense.category_id)
         .where(ExpenseLine.property_id.in_(props), Expense.status.in_(INCURRED), Expense.expense_date >= start, Expense.expense_date <= end))
    return list((await db.execute(q.order_by(Expense.expense_date, Expense.expense_no))).tuples())
