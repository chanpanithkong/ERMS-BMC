"""Posting service (SRS 13.2): every financial event posts one balanced journal inside the caller's transaction."""
import calendar
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, unprocessable
from app.models.base import utc_now
from app.models.billing import NON_POSTING, AdvanceRent, Invoice, InvoiceLine, SecurityDeposit, TenantCredit
from app.models.finance import Account, AccountingPeriod, AccountMapping, JournalEntry, JournalLine
from app.models.org import Company, ExchangeRate
from app.services.numbering import next_number

ZERO, CENT = Decimal("0"), Decimal("0.01")

# Illustrative chart from SRS 13.1; the accountant confirms it (V-06). code: (EN, KM, type, control)
DEFAULT_ACCOUNTS: Dict[str, Tuple[str, str, str, bool]] = {
    "1000": ("Cash on hand", "សាច់ប្រាក់ក្នុងដៃ", "ASSET", False),
    "1010": ("Bank accounts", "គណនីធនាគារ", "ASSET", False),
    "1100": ("Accounts receivable - tenants", "ប្រាក់ត្រូវទារពីអ្នកជួល", "ASSET", True),
    "1150": ("Allowance for doubtful receivables", "សំវិធានធនបំណុលសង្ស័យ", "ASSET", False),
    "1500": ("Property, equipment and improvements", "អចលនទ្រព្យ និងបរិក្ខារ", "ASSET", False),
    "2000": ("Accounts payable - vendors", "ប្រាក់ត្រូវបង់អ្នកផ្គត់ផ្គង់", "LIABILITY", True),
    "2100": ("Security deposits held", "ប្រាក់កក់ដែលកាន់កាប់", "LIABILITY", True),
    "2110": ("Advance rent received", "ថ្លៃជួលទទួលមុន", "LIABILITY", True),
    "2115": ("Rent billed in advance", "ថ្លៃជួលចេញវិក្កយបត្រមុន", "LIABILITY", True),
    "2120": ("Tenant credits", "ឥណទានអ្នកជួល", "LIABILITY", True),
    "2130": ("Unidentified receipts", "ប្រាក់ទទួលមិនស្គាល់ប្រភព", "LIABILITY", True),
    "2200": ("Taxes payable", "ពន្ធត្រូវបង់", "LIABILITY", False),
    "3000": ("Owner's equity", "មូលធនម្ចាស់", "EQUITY", False),
    "4000": ("Rental income", "ចំណូលថ្លៃជួល", "REVENUE", False),
    "4100": ("Service and common area income", "ចំណូលសេវា និងទីតាំងរួម", "REVENUE", False),
    "4200": ("Utility recovery income", "ចំណូលទឹកភ្លើង", "REVENUE", False),
    "4300": ("Late fee income", "ចំណូលថ្លៃបង់យឺត", "REVENUE", False),
    "4400": ("Damage and other tenant charges", "ចំណូលការខូចខាត និងផ្សេងៗ", "REVENUE", False),
    "5000": ("Utility costs", "ចំណាយទឹកភ្លើង", "EXPENSE", False),
    "5100": ("Repairs and maintenance", "ចំណាយជួសជុល និងថែទាំ", "EXPENSE", False),
    "5200": ("Operating expenses", "ចំណាយប្រតិបត្តិការ", "EXPENSE", False),
    "5300": ("Bad debt expense", "ចំណាយបំណុលមិនអាចទារបាន", "EXPENSE", False),
    "5900": ("Exchange and rounding differences", "លម្អៀងអត្រាប្តូរប្រាក់ និងការបង្គត់", "EXPENSE", False),
}
DEFAULT_MAPPINGS: Dict[str, str] = {
    "AR": "1100", "DEPOSIT": "2100", "ADVANCE": "2110", "DEFERRED": "2115", "TENANT_CREDIT": "2120", "UNIDENTIFIED": "2130", "TAX": "2200", "AP": "2000",
    "ROUNDING": "5900", "BAD_DEBT": "5300", "FORFEIT": "4400",
    "PAYMENT:CASH": "1000", "PAYMENT:BANK_TRANSFER": "1010", "PAYMENT:CARD": "1010", "PAYMENT:E_PAYMENT": "1010", "PAYMENT:OTHER": "1010",
    "CHARGE:RENT": "4000", "CHARGE:SERVICE": "4100", "CHARGE:PARKING": "4100", "CHARGE:COMMON_AREA": "4100", "CHARGE:INTERNET": "4100",
    "CHARGE:ELECTRICITY": "4200", "CHARGE:WATER": "4200", "CHARGE:SHARED_COST": "4200", "CHARGE:LATE_FEE": "4300", "CHARGE:DAMAGE": "4400", "CHARGE:*": "4400",
    "EXPENSE:REPAIR": "5100", "EXPENSE:UTILITY": "5000", "EXPENSE:OPERATING": "5200", "EXPENSE:CAPITAL": "1500", "EXPENSE:*": "5200",
}


async def ensure_accounts(db: AsyncSession, company_id: uuid.UUID) -> None:
    """Default chart and mappings for a company without them. Existing rows are never touched."""
    have = dict((await db.execute(select(Account.code, Account.id).where(Account.company_id == company_id))).tuples().all())
    if not have:
        for code, (en, km, kind, control) in DEFAULT_ACCOUNTS.items():
            a = Account(company_id=company_id, code=code, name_en=en, name_km=km, account_type=kind, is_control=control)
            db.add(a)
            await db.flush()
            have[code] = a.id
    mapped = set((await db.execute(select(AccountMapping.mapping_key).where(AccountMapping.company_id == company_id, AccountMapping.property_id.is_(None)))).scalars())
    if not mapped:
        db.add_all(AccountMapping(company_id=company_id, mapping_key=k, account_id=have[c]) for k, c in DEFAULT_MAPPINGS.items() if c in have)
    await db.flush()


@dataclass
class L:
    """One journal line. `key` is a mapping key or an account id. A negative amount changes side."""

    key: Union[str, uuid.UUID]
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    unit_id: Optional[uuid.UUID] = None
    agreement_id: Optional[uuid.UUID] = None
    tenant_id: Optional[uuid.UUID] = None
    property_id: Optional[uuid.UUID] = None
    memo: Optional[str] = None


@dataclass
class Source:
    type: str
    id: uuid.UUID
    event: str
    text: str
    extra: Dict[str, Any] = field(default_factory=dict)


async def account_for(db: AsyncSession, company_id: uuid.UUID, property_id: Optional[uuid.UUID], key: Union[str, uuid.UUID]) -> uuid.UUID:
    if isinstance(key, uuid.UUID):
        account_id: Optional[uuid.UUID] = key
    else:
        keys = [key, key.split(":")[0] + ":*"] if ":" in key else [key]
        rows = (await db.execute(select(AccountMapping).where(AccountMapping.company_id == company_id, AccountMapping.mapping_key.in_(keys), or_(AccountMapping.property_id == property_id, AccountMapping.property_id.is_(None))))).scalars().all()
        rows = sorted(rows, key=lambda m: (m.mapping_key != key, m.property_id is None))
        account_id = rows[0].account_id if rows else None
    a = await db.get(Account, account_id) if account_id else None
    if a is None or not a.is_active or not a.is_postable:
        raise unprocessable("ACCOUNT_MAPPING_MISSING", f"No usable account is set for {key}. Set it in Accounting > Account mapping.", "មិនទាន់កំណត់គណនីសម្រាប់ប្រតិបត្តិការនេះទេ", {"key": str(key)})
    return a.id


async def period_for(db: AsyncSession, company_id: uuid.UUID, day: date, must_be_open: bool = True) -> AccountingPeriod:
    first = day.replace(day=1)
    p = (await db.execute(select(AccountingPeriod).where(AccountingPeriod.company_id == company_id, AccountingPeriod.start_date == first).with_for_update(read=True))).scalar_one_or_none()
    if p is None:
        p = AccountingPeriod(company_id=company_id, start_date=first, end_date=day.replace(day=calendar.monthrange(day.year, day.month)[1]))
        try:
            async with db.begin_nested():
                db.add(p)
        except Exception:  # another request opened the same month a moment ago
            p = (await db.execute(select(AccountingPeriod).where(AccountingPeriod.company_id == company_id, AccountingPeriod.start_date == first))).scalar_one()
    if must_be_open and p.status == "CLOSED":
        raise conflict("PERIOD_CLOSED", f"The accounting period {day:%m/%Y} is closed. Use a date in an open period.", "រយៈពេលគណនេយ្យនេះបានបិទហើយ", {"period": f"{day:%Y-%m}"})
    return p


async def rate_on(db: AsyncSession, company_id: uuid.UUID, source: str, target: str, day: date) -> Optional[ExchangeRate]:
    """The rate in force: the newest row of the latest day up to `day` (BR-PAY-007)."""
    q = select(ExchangeRate).where(ExchangeRate.company_id == company_id, ExchangeRate.effective_date <= day, or_(
        and_(ExchangeRate.from_currency == source, ExchangeRate.to_currency == target), and_(ExchangeRate.from_currency == target, ExchangeRate.to_currency == source)))
    return (await db.execute(q.order_by(ExchangeRate.effective_date.desc(), ExchangeRate.created_at.desc()).limit(1))).scalar_one_or_none()


async def to_base(db: AsyncSession, company: Company, currency: str, day: date) -> Decimal:
    """Multiplier from `currency` to the accounting currency."""
    if currency == company.accounting_currency:
        return Decimal("1")
    r = await rate_on(db, company.id, currency, company.accounting_currency, day)
    if r is None:
        raise unprocessable("RATE_MISSING", f"Enter an exchange rate between {currency} and {company.accounting_currency} first", "សូមបញ្ចូលអត្រាប្តូរប្រាក់ជាមុនសិន")
    return r.rate if r.from_currency == currency else (Decimal("1") / r.rate).quantize(Decimal("0.00000001"))


async def in_usd(db: AsyncSession, company_id: uuid.UUID, amount: Decimal, currency: str) -> Decimal:
    """Approval limits are in USD."""
    if currency == "USD":
        return amount
    r = await rate_on(db, company_id, currency, "USD", date.today())
    return amount if r is None else (amount * r.rate if r.from_currency == currency else amount / r.rate).quantize(Decimal("0.01"))


async def post(db: AsyncSession, company_id: uuid.UUID, day: date, source: Source, lines: Sequence[L], *, currency: str, property_id: Optional[uuid.UUID] = None,
               user_id: Optional[uuid.UUID] = None, reversal_of: Optional[JournalEntry] = None, fx_rate: Optional[Decimal] = None) -> Optional[JournalEntry]:
    merged: Dict[tuple, L] = {}
    for ln in lines:
        amount = ln.debit - ln.credit
        if amount == 0:
            continue
        k = (await account_for(db, company_id, ln.property_id or property_id, ln.key), amount > 0, ln.property_id or property_id, ln.unit_id, ln.agreement_id, ln.tenant_id, ln.memo)
        m = merged.setdefault(k, L(k[0], unit_id=ln.unit_id, agreement_id=ln.agreement_id, tenant_id=ln.tenant_id, property_id=k[2], memo=ln.memo))
        m.debit, m.credit = m.debit + max(amount, ZERO), m.credit + max(-amount, ZERO)
    rows = list(merged.values())
    if not rows:
        return None
    if sum((r.debit - r.credit for r in rows), ZERO) != 0:
        raise unprocessable("UNBALANCED_JOURNAL", "Debits and credits differ", "ឥណពន្ធ និងឥណទានមិនស្មើគ្នា")
    period = await period_for(db, company_id, day)
    company = await db.get(Company, company_id)
    rate = fx_rate if fx_rate is not None else await to_base(db, company, currency, day)
    e = JournalEntry(company_id=company_id, period_id=period.id, entry_no=await next_number(db, "JOURNAL", company), entry_date=day, source_type=source.type, source_id=source.id, source_event=source.event,
                     description=source.text[:300], currency=currency, fx_rate=rate, property_id=property_id, reversal_of_id=reversal_of.id if reversal_of else None, status="POSTED", posted_by=user_id, posted_at=utc_now(), created_by=user_id)
    db.add(e)
    await db.flush()
    db.add_all(journal_rows(e.id, rows, rate))
    await db.flush()
    return e


def journal_rows(entry_id: uuid.UUID, rows: Sequence[L], rate: Decimal) -> List[JournalLine]:
    out = [JournalLine(entry_id=entry_id, line_no=n, account_id=r.key, debit=r.debit, credit=r.credit, base_debit=(r.debit * rate).quantize(CENT, ROUND_HALF_UP), base_credit=(r.credit * rate).quantize(CENT, ROUND_HALF_UP),
                       property_id=r.property_id, unit_id=r.unit_id, agreement_id=r.agreement_id, tenant_id=r.tenant_id, memo=r.memo) for n, r in enumerate(rows, start=1)]
    off = sum((x.base_debit - x.base_credit for x in out), ZERO)
    if off:  # conversion of the single lines can leave a cent: it goes to the largest line of the smaller side
        x = max((x for x in out if (x.base_credit if off > 0 else x.base_debit) > 0), key=lambda x: x.base_debit + x.base_credit)
        if off > 0:
            x.base_credit += off
        else:
            x.base_debit -= off
    return out


async def reverse(db: AsyncSession, entry: JournalEntry, day: date, event: str, text: str, user_id: Optional[uuid.UUID] = None) -> JournalEntry:
    """The same journal with the sides exchanged, at the original rate."""
    if (await db.execute(select(JournalEntry.id).where(JournalEntry.reversal_of_id == entry.id, JournalEntry.status != "REJECTED"))).first():
        raise conflict("ALREADY_REVERSED", "This journal is already reversed", "ទិន្នានុប្បវត្តិនេះត្រូវបានត្រឡប់រួចហើយ")
    lines = [L(x.account_id, x.credit, x.debit, x.unit_id, x.agreement_id, x.tenant_id, x.property_id, x.memo) for x in
             (await db.execute(select(JournalLine).where(JournalLine.entry_id == entry.id).order_by(JournalLine.line_no))).scalars()]
    e = await post(db, entry.company_id, day, Source(entry.source_type, entry.source_id, event, text), lines, currency=entry.currency, property_id=entry.property_id, user_id=user_id, reversal_of=entry, fx_rate=entry.fx_rate)
    assert e is not None
    return e


async def entries_of(db: AsyncSession, source_type: str, source_id: uuid.UUID) -> List[JournalEntry]:
    return list((await db.execute(select(JournalEntry).where(JournalEntry.source_type == source_type, JournalEntry.source_id == source_id, JournalEntry.status == "POSTED").order_by(JournalEntry.created_at))).scalars())


# ------------------------------------------------------------------------------- subledgers against control accounts (BR-ACC-003)
SUBLEDGERS: Dict[str, Any] = {}


def subledger(key: str, label: str):
    """Register `async fn(db, company_id) -> {currency: amount}`. The amount has the natural sign of the account."""
    def register(fn):
        SUBLEDGERS[key] = (label, fn)
        return fn
    return register


async def _sums(db: AsyncSession, stmt) -> Dict[str, Decimal]:
    return {c: Decimal(v or 0).quantize(CENT) for c, v in (await db.execute(stmt)).all()}


@subledger("AR", "Accounts receivable")
async def _ar(db, company_id):
    return await _sums(db, select(Invoice.currency, func.sum(Invoice.outstanding)).where(Invoice.company_id == company_id, Invoice.status.notin_(("DRAFT", "CANCELLED")), Invoice.invoice_type.notin_(NON_POSTING)).group_by(Invoice.currency))


@subledger("DEPOSIT", "Security deposits held")
async def _dep(db, company_id):
    return await _sums(db, select(SecurityDeposit.currency, func.sum(SecurityDeposit.balance)).where(SecurityDeposit.company_id == company_id).group_by(SecurityDeposit.currency))


@subledger("ADVANCE", "Advance rent received")
async def _adv(db, company_id):
    return await _sums(db, select(AdvanceRent.currency, func.sum(AdvanceRent.balance)).where(AdvanceRent.company_id == company_id).group_by(AdvanceRent.currency))


@subledger("DEFERRED", "Rent billed in advance")
async def _def(db, company_id):
    return await _sums(db, select(Invoice.currency, func.sum(InvoiceLine.amount - InvoiceLine.discount - InvoiceLine.credited)).join(Invoice, Invoice.id == InvoiceLine.invoice_id)
                       .where(Invoice.company_id == company_id, Invoice.status.notin_(("DRAFT", "CANCELLED")), InvoiceLine.recognised.is_(False)).group_by(Invoice.currency))


@subledger("TENANT_CREDIT", "Tenant credits")
async def _cred(db, company_id):
    return await _sums(db, select(TenantCredit.currency, func.sum(TenantCredit.remaining)).where(TenantCredit.company_id == company_id, TenantCredit.source != "UNIDENTIFIED").group_by(TenantCredit.currency))


@subledger("UNIDENTIFIED", "Unidentified receipts")
async def _unid(db, company_id):
    return await _sums(db, select(TenantCredit.currency, func.sum(TenantCredit.remaining)).where(TenantCredit.company_id == company_id, TenantCredit.source == "UNIDENTIFIED").group_by(TenantCredit.currency))


async def reconcile(db: AsyncSession, company_id: uuid.UUID) -> List[Dict[str, Any]]:
    out = []
    for key, (label, fn) in SUBLEDGERS.items():
        account_ids = set((await db.execute(select(AccountMapping.account_id).where(AccountMapping.company_id == company_id, AccountMapping.mapping_key == key))).scalars())
        q = (select(JournalEntry.currency, func.sum(JournalLine.debit - JournalLine.credit)).join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
             .where(JournalEntry.company_id == company_id, JournalEntry.status == "POSTED", JournalLine.account_id.in_(account_ids)).group_by(JournalEntry.currency))
        ledger, sub = await _sums(db, q), await fn(db, company_id)
        sign = 1 if key == "AR" else -1
        for c in sorted(set(ledger) | set(sub)) or ["USD"]:
            a, b = ledger.get(c, ZERO) * sign, sub.get(c, ZERO)
            out.append({"key": key, "label": label, "currency": c, "ledger": str(a + ZERO), "subledger": str(b + ZERO), "difference": str(a - b + ZERO)})
    return out
