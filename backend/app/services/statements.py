"""Statements from posted journals, in the accounting currency (SRS 13.6, FR-ACC-011/012)."""
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.finance import Account, AccountMapping, BankAccount, JournalEntry, JournalLine

ZERO = Decimal("0")
DEBIT_SIDE = ("ASSET", "EXPENSE")


@dataclass
class Balance:
    account: Account
    debit: Decimal
    credit: Decimal

    @property
    def net(self) -> Decimal:
        """Debit minus credit."""
        return self.debit - self.credit

    @property
    def natural(self) -> Decimal:
        return self.net if self.account.account_type in DEBIT_SIDE else -self.net


async def accounts_of(db: AsyncSession, company_id: uuid.UUID) -> Dict[uuid.UUID, Account]:
    return {a.id: a for a in (await db.execute(select(Account).where(Account.company_id == company_id).order_by(Account.code))).scalars()}


def _where(company_id: uuid.UUID, start: Optional[date], end: date, properties: Any) -> list:
    out = [JournalEntry.company_id == company_id, JournalEntry.status == "POSTED", JournalEntry.entry_date <= end]
    if start:
        out.append(JournalEntry.entry_date >= start)
    if properties is not None:
        out.append(JournalLine.property_id.in_(properties))
    return out


async def balances(db: AsyncSession, company_id: uuid.UUID, start: Optional[date], end: date, properties: Any = None) -> List[Balance]:
    q = select(JournalLine.account_id, func.sum(JournalLine.base_debit), func.sum(JournalLine.base_credit)).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).where(*_where(company_id, start, end, properties)).group_by(JournalLine.account_id)
    sums = {a: (Decimal(d or 0), Decimal(c or 0)) for a, d, c in (await db.execute(q)).all()}
    return [Balance(a, *sums[i]) for i, a in (await accounts_of(db, company_id)).items() if i in sums]


async def by_property(db: AsyncSession, company_id: uuid.UUID, start: Optional[date], end: date, kinds: tuple, column: Any = JournalLine.property_id, properties: Any = None) -> Dict[Any, Dict[str, Decimal]]:
    """{property (or unit) id: {account type: natural amount}}"""
    q = (select(column, Account.account_type, func.sum(JournalLine.base_debit - JournalLine.base_credit)).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).join(Account, Account.id == JournalLine.account_id)
         .where(*_where(company_id, start, end, properties), Account.account_type.in_(kinds)).group_by(column, Account.account_type))
    out: Dict[Any, Dict[str, Decimal]] = {}
    for key, kind, net in (await db.execute(q)).all():
        out.setdefault(key, {})[kind] = Decimal(net or 0) * (1 if kind in DEBIT_SIDE else -1)
    return out


async def cash_accounts(db: AsyncSession, company_id: uuid.UUID) -> Set[uuid.UUID]:
    mapped = set((await db.execute(select(AccountMapping.account_id).where(AccountMapping.company_id == company_id, AccountMapping.mapping_key.like("PAYMENT:%")))).scalars())
    return mapped | set((await db.execute(select(BankAccount.account_id).where(BankAccount.company_id == company_id))).scalars())


async def profit_and_loss(db: AsyncSession, company_id: uuid.UUID, start: date, end: date, properties: Any = None) -> Dict[str, Any]:
    rows = [b for b in await balances(db, company_id, start, end, properties) if b.account.account_type in ("REVENUE", "EXPENSE")]
    revenue, expense = (sum((b.natural for b in rows if b.account.account_type == k), ZERO) for k in ("REVENUE", "EXPENSE"))
    return {"rows": rows, "revenue": revenue, "expense": expense, "net": revenue - expense}


async def balance_sheet(db: AsyncSession, company_id: uuid.UUID, as_at: date, properties: Any = None) -> Dict[str, Any]:
    """Results of all years stay in one line, because no year-end entry moves them to retained earnings."""
    rows = await balances(db, company_id, None, as_at, properties)
    total = {k: sum((b.natural for b in rows if b.account.account_type == k), ZERO) for k in ("ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE")}
    result = total["REVENUE"] - total["EXPENSE"]
    return {"rows": [b for b in rows if b.account.account_type in ("ASSET", "LIABILITY", "EQUITY")], "result": result, "assets": total["ASSET"], "liabilities": total["LIABILITY"], "equity": total["EQUITY"] + result}


async def cash_flow(db: AsyncSession, company_id: uuid.UUID, start: date, end: date, properties: Any = None) -> Dict[str, Any]:
    """Indirect: net result, corrected by every other balance that moved. The sum is the movement of cash and bank."""
    cash, rows = await cash_accounts(db, company_id), await balances(db, company_id, start, end, properties)
    capital = set((await db.execute(select(AccountMapping.account_id).where(AccountMapping.company_id == company_id, AccountMapping.mapping_key == "EXPENSE:CAPITAL"))).scalars())
    net = -sum((b.net for b in rows if b.account.account_type in ("REVENUE", "EXPENSE")), ZERO)
    parts: Dict[str, List[tuple]] = {"OPERATING": [], "INVESTING": [], "FINANCING": []}
    for b in rows:
        if b.account.id in cash or b.account.account_type in ("REVENUE", "EXPENSE"):
            continue
        parts["INVESTING" if b.account.id in capital else "FINANCING" if b.account.account_type == "EQUITY" else "OPERATING"].append((b.account, -b.net))
    opening = sum((b.net for b in await balances(db, company_id, None, start - timedelta(days=1), properties) if b.account.id in cash), ZERO)
    moved = sum((b.net for b in rows if b.account.id in cash), ZERO)
    return {"net": net, "parts": parts, "opening": opening, "change": net + sum((x for p in parts.values() for _, x in p), ZERO), "moved": moved, "closing": opening + moved}
