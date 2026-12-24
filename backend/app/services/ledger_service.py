"""Manual journals, period closing, bank reconciliation, export (FR-ACC-006, 010, 013, 015)."""
import csv
import hashlib
import io
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import bad_request, conflict, forbidden, unprocessable
from app.models.auth import ApprovalRequest
from app.models.base import utc_now
from app.models.billing import CashierSession, CreditNote, Invoice, InvoiceLine, Payment, Refund
from app.models.expense import Expense, ExpensePayment
from app.models.finance import Account, AccountingPeriod, BankAccount, JournalEntry, JournalLine
from app.models.ledger import BankMatch, BankReconciliation, BankTransaction, JournalExport
from app.models.org import Branch, Company
from app.models.property import Property
from app.services import posting
from app.services.approval_service import create_request, on_decision
from app.services.common import audit
from app.services.numbering import next_number
from app.services.options import option
from app.services.posting import L

ZERO = Decimal("0")


# ------------------------------------------------------------------------------- manual journals
async def propose_journal(db: AsyncSession, cu: Any, company_id: uuid.UUID, *, day: date, text: str, currency: str, property_id: Optional[uuid.UUID], lines: Sequence[L], reversal_of: Optional[JournalEntry] = None) -> JournalEntry:
    """Saved with its lines, but it counts only after someone else approved it."""
    if sum((x.debit - x.credit for x in lines), ZERO) != 0:
        raise unprocessable("UNBALANCED_JOURNAL", f"Debits are {sum((x.debit for x in lines), ZERO)} and credits {sum((x.credit for x in lines), ZERO)}", "ឥណពន្ធ និងឥណទានមិនស្មើគ្នា")
    for x in lines:
        a = await db.get(Account, x.key)
        if a is None or a.company_id != company_id or not a.is_active or not a.is_postable:
            raise unprocessable("INVALID_ACCOUNT", "Choose an active account that can be posted to", "សូមជ្រើសរើសគណនីសកម្ម")
        if a.is_control:
            raise unprocessable("CONTROL_ACCOUNT", f"{a.code} {a.name_en} is kept by its own records. Correct it there.", "គណនីត្រួតពិនិត្យនេះត្រូវកែតាមកំណត់ត្រារបស់វា", {"account": a.code})
        if a.currency and a.currency != currency:
            raise unprocessable("CURRENCY_MISMATCH", f"{a.code} only takes {a.currency}", "រូបិយប័ណ្ណមិនត្រូវគ្នា")
    company = await db.get(Company, company_id)
    period = await posting.period_for(db, company_id, day)
    rate = reversal_of.fx_rate if reversal_of else await posting.to_base(db, company, currency, day)
    e = JournalEntry(id=uuid.uuid4(), company_id=company_id, period_id=period.id, entry_date=day, kind="MANUAL", status="PENDING", source_type="MANUAL", source_event="POST", description=text[:300], currency=currency, fx_rate=rate, property_id=property_id,
                     reversal_of_id=reversal_of.id if reversal_of else None, created_by=cu.id)
    e.source_id = e.id
    db.add(e)
    await db.flush()
    db.add_all(posting.journal_rows(e.id, [L(x.key, x.debit, x.credit, x.unit_id, x.agreement_id, x.tenant_id, x.property_id or property_id, x.memo) for x in lines], rate))
    await db.flush()
    total = sum((x.debit for x in lines), ZERO)
    await create_request(db, cu, request_type="MANUAL_JOURNAL", title=f"Journal {total} {currency}: {text}"[:200], entity_type="JournalEntry", entity_id=e.id, approver_roles=["GM", "OWNER"], reason=text)
    await audit(db, cu, "journal.proposed", "JournalEntry", e.id, new={"date": day, "total": total, "currency": currency, "description": text})
    return e


@on_decision("MANUAL_JOURNAL")
async def _journal_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    e = (await db.execute(select(JournalEntry).where(JournalEntry.id == uuid.UUID(req.entity_id)).with_for_update())).scalar_one()
    if e.status != "PENDING":
        raise conflict("INVALID_STATE_TRANSITION", "This journal is no longer waiting", "ទិន្នានុប្បវត្តិនេះមិនរង់ចាំទៀតទេ")
    if approved:
        await posting.period_for(db, e.company_id, e.entry_date)
        e.entry_no, e.status, e.posted_by, e.posted_at = await next_number(db, "JOURNAL", await db.get(Company, e.company_id)), "POSTED", cu.id, utc_now()
    else:
        e.status = "REJECTED"
    await audit(db, cu, "journal.posted" if approved else "journal.rejected", "JournalEntry", e.id, new={"entry_no": e.entry_no, "status": e.status})


# ------------------------------------------------------------------------------- closing a period (WF-19, BR-ACC-005)
async def period_checks(db: AsyncSession, p: AccountingPeriod) -> List[Dict[str, Any]]:
    """Everything that has to be right before the month is locked."""
    out: List[Dict[str, Any]] = []

    async def none_of(code: str, en: str, km: str, stmt: Any) -> None:
        n = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
        out.append({"code": code, "label_en": en, "label_km": km, "ok": n == 0, "count": n})

    within = lambda column: (column >= p.start_date) & (column <= p.end_date)  # noqa: E731
    c = p.company_id
    out.append({"code": "PERIOD_OVER", "label_en": "The month is over", "label_km": "ខែបានបញ្ចប់", "ok": p.end_date < date.today(), "count": 0})
    await none_of("EARLIER_OPEN", "Earlier months are closed", "ខែមុនៗបានបិទ", select(AccountingPeriod.id).where(AccountingPeriod.company_id == c, AccountingPeriod.start_date < p.start_date, AccountingPeriod.status != "CLOSED",
                  select(JournalEntry.id).where(JournalEntry.period_id == AccountingPeriod.id).exists()))
    await none_of("DRAFT_INVOICES", "No draft invoices of the month", "គ្មានវិក្កយបត្រព្រាងក្នុងខែ", select(Invoice.id).where(Invoice.company_id == c, Invoice.status == "DRAFT", within(func.coalesce(Invoice.period_start, Invoice.due_date))))
    await none_of("PENDING_CREDITS", "No credit notes waiting", "គ្មានលិខិតឥណទានរង់ចាំ", select(CreditNote.id).where(CreditNote.company_id == c, CreditNote.status == "PENDING", func.date(CreditNote.created_at) <= p.end_date))
    await none_of("PENDING_EXPENSES", "No expenses of the month waiting", "គ្មានចំណាយក្នុងខែរង់ចាំ", select(Expense.id).where(Expense.company_id == c, Expense.status == "PENDING", within(Expense.expense_date)))
    await none_of("PENDING_JOURNALS", "No journals of the month waiting", "គ្មានទិន្នានុប្បវត្តិក្នុងខែរង់ចាំ", select(JournalEntry.id).where(JournalEntry.period_id == p.id, JournalEntry.status.in_(("DRAFT", "PENDING"))))
    await none_of("OPEN_SESSIONS", "Cashier sessions of the month are closed", "វេនបេឡាករក្នុងខែបានបិទ", select(CashierSession.id).where(CashierSession.company_id == c, CashierSession.status == "OPEN", func.date(CashierSession.opened_at) <= p.end_date))
    await none_of("UNRELEASED_RENT", "Rent billed in advance is recognised", "ថ្លៃជួលចេញមុនត្រូវបានទទួលស្គាល់", select(InvoiceLine.id).join(Invoice, Invoice.id == InvoiceLine.invoice_id).where(Invoice.company_id == c, Invoice.status.notin_(("DRAFT", "CANCELLED")), InvoiceLine.recognised.is_(False), InvoiceLine.recognise_on <= p.end_date))
    off = [r for r in await posting.reconcile(db, c) if Decimal(r["difference"]) != 0]
    out.append({"code": "SUBLEDGERS", "label_en": "The records match the ledger", "label_km": "កំណត់ត្រាត្រូវគ្នានឹងបញ្ជីគណនេយ្យ", "ok": not off, "count": len(off)})
    open_banks = 0
    for b in (await db.execute(select(BankAccount).where(BankAccount.company_id == c, BankAccount.is_active.is_(True)))).scalars().all():
        used = (await db.execute(select(JournalLine.id).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).where(JournalLine.account_id == b.account_id, JournalEntry.period_id == p.id, JournalEntry.status == "POSTED").limit(1))).first()
        done = (await db.execute(select(BankReconciliation.id).where(BankReconciliation.bank_account_id == b.id, BankReconciliation.statement_date >= p.end_date, BankReconciliation.status == "REVIEWED").limit(1))).first()
        open_banks += bool(used and not done)
    out.append({"code": "BANK_RECONCILED", "label_en": "Bank accounts are reconciled and reviewed", "label_km": "គណនីធនាគារបានផ្ទៀងផ្ទាត់ និងពិនិត្យ", "ok": open_banks == 0, "count": open_banks})
    return out


def _must_pass(checks: List[Dict[str, Any]]) -> None:
    bad = [x for x in checks if not x["ok"]]
    if bad:
        raise conflict("PERIOD_NOT_READY", "The month cannot be closed yet: " + "; ".join(x["label_en"] for x in bad), "មិនទាន់អាចបិទខែបានទេ៖ " + "; ".join(x["label_km"] for x in bad), {"checks": [x["code"] for x in bad]})


async def ask_close(db: AsyncSession, cu: Any, p: AccountingPeriod) -> ApprovalRequest:
    if p.status == "CLOSED":
        raise conflict("INVALID_STATE_TRANSITION", "The period is already closed", "រយៈពេលនេះបានបិទរួចហើយ")
    _must_pass(await period_checks(db, p))
    req = await create_request(db, cu, request_type="PERIOD_CLOSE", title=f"Close {p.start_date:%m/%Y}", entity_type="AccountingPeriod", entity_id=p.id, approver_roles=["GM", "OWNER"], reason="All checks passed")
    await audit(db, cu, "period.close_requested", "AccountingPeriod", p.id, new={"period": f"{p.start_date:%Y-%m}"})
    return req


@on_decision("PERIOD_CLOSE")
async def _close_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    p = (await db.execute(select(AccountingPeriod).where(AccountingPeriod.id == uuid.UUID(req.entity_id)).with_for_update())).scalar_one()
    if not approved:
        return
    if p.status == "CLOSED":
        raise conflict("INVALID_STATE_TRANSITION", "The period is already closed", "រយៈពេលនេះបានបិទរួចហើយ")
    checks = await period_checks(db, p)  # something may have changed since the request
    _must_pass(checks)
    p.status, p.closed_by, p.closed_at, p.checks = "CLOSED", cu.id, utc_now(), {"checks": checks}
    await audit(db, cu, "period.closed", "AccountingPeriod", p.id, new={"period": f"{p.start_date:%Y-%m}", "checks": [x["code"] for x in checks]})


async def reopen(db: AsyncSession, cu: Any, p: AccountingPeriod, reason: str) -> None:
    if "OWNER" not in cu.role_codes:
        raise forbidden("Only the business owner can reopen a closed period")
    if p.status != "CLOSED":
        raise conflict("INVALID_STATE_TRANSITION", "The period is open", "រយៈពេលនេះកំពុងបើក")
    if (await db.execute(select(AccountingPeriod.id).where(AccountingPeriod.company_id == p.company_id, AccountingPeriod.start_date > p.start_date, AccountingPeriod.status == "CLOSED").limit(1))).first():
        raise conflict("LATER_PERIOD_CLOSED", "Reopen the later months first", "សូមបើកខែក្រោយៗជាមុនសិន")
    p.status, p.closed_by, p.closed_at = "OPEN", None, None
    await audit(db, cu, "period.reopened", "AccountingPeriod", p.id, new={"period": f"{p.start_date:%Y-%m}"}, reason=reason)


# ------------------------------------------------------------------------------- bank statements (SRS 13.5)
HEADERS = {"date": ("date", "transaction date", "value date", "txn date"), "description": ("description", "details", "narrative", "particulars"), "reference": ("reference", "ref", "reference no", "transaction id"),
           "amount": ("amount",), "money_in": ("credit", "money in", "deposit"), "money_out": ("debit", "money out", "withdrawal")}
DATES = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y")


def read_statement(data: bytes) -> List[Dict[str, Any]]:
    """Columns: date, description, reference and either amount or credit/debit. Raises with the first wrong row."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise bad_request("INVALID_FILE", "Save the file as CSV UTF-8", "សូមរក្សាទុកឯកសារជា CSV UTF-8")
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=";" if text[:300].count(";") > text[:300].count(",") else ",") if any(x.strip() for x in r)]
    if not rows or len(rows) > 5001:
        raise bad_request("INVALID_FILE", "The file needs a header and at most 5,000 lines", "ឯកសារត្រូវមានចំណងជើង និងមិនលើស ៥០០០ ជួរ")
    head = [x.strip().lower() for x in rows[0]]
    at = {k: next((head.index(n) for n in names if n in head), None) for k, names in HEADERS.items()}
    if at["date"] is None or at["description"] is None or (at["amount"] is None and (at["money_in"] is None or at["money_out"] is None)):
        raise bad_request("INVALID_FILE", "The first line must name the columns: date, description, reference, amount (or credit and debit)", "ជួរទីមួយត្រូវមានឈ្មោះជួរឈរ")

    def number(r: List[str], key: str) -> Decimal:
        value = r[at[key]].strip().replace(",", "").replace(" ", "") if at[key] is not None and at[key] < len(r) else ""
        return Decimal(value or "0")

    out, seen = [], {}
    for n, r in enumerate(rows[1:], start=2):
        try:
            raw = r[at["date"]].strip()
            day = next((datetime.strptime(raw, f).date() for f in DATES if _fits(raw, f)), None)
            amount = number(r, "amount") if at["amount"] is not None else abs(number(r, "money_in")) - abs(number(r, "money_out"))
            if day is None or not amount or amount != amount.quantize(Decimal("0.01")) or day > date.today():
                raise ValueError
            ref = r[at["reference"]].strip()[:100] if at["reference"] is not None and at["reference"] < len(r) else ""
            what = r[at["description"]].strip()[:300]
        except (ValueError, IndexError, InvalidOperation):
            raise bad_request("INVALID_FILE", f"Line {n} has no valid date or amount", f"ជួរទី {n} មិនមានកាលបរិច្ឆេទ ឬចំនួនត្រឹមត្រូវ", {"line": n})
        base = f"{day}|{amount}|{ref}|{what}"
        seen[base] = seen.get(base, 0) + 1  # two equal lines in one file are two movements
        out.append({"txn_date": day, "amount": amount, "description": what or "-", "reference": ref or None, "line_key": hashlib.sha256(f"{base}|{seen[base]}".encode()).hexdigest()})
    return out


def _fits(text: str, pattern: str) -> bool:
    try:
        datetime.strptime(text, pattern)
        return True
    except ValueError:
        return False


async def import_statement(db: AsyncSession, cu: Any, b: BankAccount, rows: List[Dict[str, Any]]) -> Dict[str, int]:
    known = set((await db.execute(select(BankTransaction.line_key).where(BankTransaction.bank_account_id == b.id))).scalars())
    last = (await db.execute(select(func.max(BankReconciliation.statement_date)).where(BankReconciliation.bank_account_id == b.id))).scalar()
    fresh = [r for r in rows if r["line_key"] not in known]
    if last and any(r["txn_date"] <= last for r in fresh):
        raise conflict("ALREADY_RECONCILED", f"The file has new lines up to {last:%d/%m/%Y}, which is already reconciled", "ឯកសារមានជួរថ្មីក្នុងរយៈពេលដែលបានផ្ទៀងផ្ទាត់រួច")
    db.add_all(BankTransaction(bank_account_id=b.id, created_by=cu.id, **r) for r in fresh)
    await audit(db, cu, "bank.imported", "BankAccount", b.id, new={"lines": len(fresh), "repeated": len(rows) - len(fresh)})
    await db.flush()
    return {"imported": len(fresh), "repeated": len(rows) - len(fresh)}


async def own_account(db: AsyncSession, b: BankAccount) -> None:
    others = (await db.execute(select(BankAccount.name).where(BankAccount.account_id == b.account_id, BankAccount.id != b.id, BankAccount.is_active.is_(True)))).scalars().all()
    if others:
        raise conflict("SHARED_ACCOUNT", f"{b.name} shares its ledger account with {', '.join(others)}. Give each bank account its own ledger account first.", "គណនីធនាគារនីមួយៗត្រូវមានគណនីបញ្ជីផ្ទាល់ខ្លួន")


async def ledger_items(db: AsyncSession, b: BankAccount, upto: date, unmatched: bool = True) -> List[Dict[str, Any]]:
    q = select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).where(JournalLine.account_id == b.account_id, JournalEntry.status == "POSTED", JournalEntry.entry_date <= upto, JournalEntry.currency == b.currency)
    if unmatched:
        q = q.where(JournalLine.id.notin_(select(BankMatch.journal_line_id)))
    rows = (await db.execute(q.order_by(JournalEntry.entry_date, JournalEntry.entry_no))).all()
    ids = {e.source_id for _, e in rows}
    refs: Dict[uuid.UUID, Optional[str]] = {}
    for model in (Payment, Refund, ExpensePayment):
        refs.update((await db.execute(select(model.id, model.reference).where(model.id.in_(ids)))).tuples().all())
    return [{"id": str(x.id), "date": e.entry_date.isoformat(), "amount": str(x.debit - x.credit), "entry_no": e.entry_no, "journal_id": str(e.id), "description": e.description, "reference": refs.get(e.source_id)} for x, e in rows]


def _same(a: Optional[str], b: Optional[str]) -> bool:
    clean = lambda s: "".join(ch for ch in (s or "").upper() if ch.isalnum())  # noqa: E731
    return len(clean(a)) >= 4 and len(clean(b)) >= 4 and (clean(a) in clean(b) or clean(b) in clean(a))


def propose_matches(bank: Sequence[BankTransaction], items: Sequence[Dict[str, Any]]) -> Dict[uuid.UUID, Dict[str, Any]]:
    """Same amount, at most three days apart; an equal reference comes first, then the nearest day. Two equal candidates are left to the person."""
    free, out = {x["id"]: x for x in items}, {}
    for exact in (True, False):
        for t in bank:
            if t.id in out:
                continue
            fits = [x for x in free.values() if Decimal(x["amount"]) == t.amount and abs((date.fromisoformat(x["date"]) - t.txn_date).days) <= 3]
            named = [x for x in fits if _same(x["reference"], t.reference) or _same(x["reference"], t.description)]
            pick = named[0] if len(named) == 1 else fits[0] if not exact and len(fits) == 1 and not named else None
            if pick:
                out[t.id] = {**pick, "sure": bool(named)}
                del free[pick["id"]]
    return out


async def match(db: AsyncSession, cu: Any, b: BankAccount, t: BankTransaction, line_ids: Sequence[uuid.UUID]) -> None:
    if t.is_matched:
        raise conflict("ALREADY_MATCHED", "This bank line is already matched", "ជួរធនាគារនេះបានផ្គូផ្គងរួចហើយ")
    found = {uuid.UUID(x["id"]): x for x in await ledger_items(db, b, date.today())}
    if len(set(line_ids)) != len(line_ids) or any(i not in found for i in line_ids):
        raise unprocessable("INVALID_ITEM", "Choose ledger items of this bank account that are still open", "សូមជ្រើសរើសធាតុបញ្ជីដែលនៅបើក")
    total = sum((Decimal(found[i]["amount"]) for i in line_ids), ZERO)
    if total != t.amount:
        raise unprocessable("AMOUNT_DIFFERS", f"The bank line is {t.amount}, the chosen items add up to {total}", "ចំនួនមិនស្មើគ្នា")
    db.add_all(BankMatch(transaction_id=t.id, journal_line_id=i, created_by=cu.id) for i in line_ids)
    t.is_matched = True
    await audit(db, cu, "bank.matched", "BankTransaction", t.id, new={"amount": t.amount, "journals": [found[i]["entry_no"] for i in line_ids]})
    await db.flush()


async def unmatch(db: AsyncSession, cu: Any, t: BankTransaction) -> None:
    if not t.is_matched or t.reconciliation_id:
        raise conflict("INVALID_STATE_TRANSITION", "Only an unreconciled match can be undone", "អាចលុបការផ្គូផ្គងបានតែមុនពេលផ្ទៀងផ្ទាត់")
    for m in (await db.execute(select(BankMatch).where(BankMatch.transaction_id == t.id))).scalars().all():
        await db.delete(m)
    t.is_matched = False
    await audit(db, cu, "bank.unmatched", "BankTransaction", t.id, new={"amount": t.amount})


async def position(db: AsyncSession, b: BankAccount, day: date) -> Dict[str, Any]:
    """Ledger balance, items the bank does not show yet, bank lines without a ledger item."""
    ledger = Decimal((await db.execute(select(func.sum(JournalLine.debit - JournalLine.credit)).join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
                                       .where(JournalLine.account_id == b.account_id, JournalEntry.status == "POSTED", JournalEntry.entry_date <= day, JournalEntry.currency == b.currency))).scalar() or 0)
    # A ledger item matched with a bank line after the statement day was still outstanding on that day.
    late = select(BankMatch.journal_line_id).join(BankTransaction, BankTransaction.id == BankMatch.transaction_id).where(BankTransaction.bank_account_id == b.id, BankTransaction.txn_date > day)
    late_ids = {str(x) for x in (await db.execute(late)).scalars()}
    items = await ledger_items(db, b, day) + [x for x in await ledger_items(db, b, day, unmatched=False) if x["id"] in late_ids]
    # And a bank line up to the day that is matched with a later ledger entry is already in the statement.
    early = Decimal((await db.execute(select(func.sum(JournalLine.debit - JournalLine.credit)).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).join(BankMatch, BankMatch.journal_line_id == JournalLine.id)
                                      .join(BankTransaction, BankTransaction.id == BankMatch.transaction_id).where(BankTransaction.bank_account_id == b.id, BankTransaction.txn_date <= day, JournalEntry.entry_date > day))).scalar() or 0)
    unmatched = (await db.execute(select(func.count(BankTransaction.id)).where(BankTransaction.bank_account_id == b.id, BankTransaction.txn_date <= day, BankTransaction.is_matched.is_(False)))).scalar() or 0
    return {"ledger_balance": ledger, "outstanding": items, "expected_statement": ledger - sum((Decimal(x["amount"]) for x in items), ZERO) + early, "unmatched": unmatched}


async def finish_reconciliation(db: AsyncSession, cu: Any, b: BankAccount, day: date, statement: Decimal, note: Optional[str]) -> BankReconciliation:
    await own_account(db, b)
    if day > date.today():
        raise unprocessable("INVALID_DATE", "The statement date cannot lie in the future", "កាលបរិច្ឆេទមិនអាចនៅអនាគតទេ")
    last = (await db.execute(select(func.max(BankReconciliation.statement_date)).where(BankReconciliation.bank_account_id == b.id))).scalar()
    if last and day <= last:
        raise conflict("ALREADY_RECONCILED", f"The account is reconciled until {last:%d/%m/%Y}", "គណនីនេះបានផ្ទៀងផ្ទាត់រួចហើយ")
    p = await position(db, b, day)
    if p["unmatched"]:
        raise conflict("UNMATCHED_LINES", f"{p['unmatched']} bank lines have no ledger item yet", f"មានជួរធនាគារ {p['unmatched']} មិនទាន់ផ្គូផ្គង")
    if p["expected_statement"] != statement:
        raise unprocessable("RECONCILIATION_DIFFERENCE", f"The ledger leads to {p['expected_statement']}, the statement says {statement}", "សមតុល្យមិនស្មើគ្នា", {"expected": str(p["expected_statement"]), "difference": str(statement - p["expected_statement"])})
    lines = (await db.execute(select(BankTransaction).where(BankTransaction.bank_account_id == b.id, BankTransaction.txn_date <= day, BankTransaction.reconciliation_id.is_(None)))).scalars().all()
    r = BankReconciliation(id=uuid.uuid4(), bank_account_id=b.id, statement_date=day, statement_balance=statement, ledger_balance=p["ledger_balance"], outstanding=p["outstanding"], matched_count=len(lines), note=note, created_by=cu.id)
    db.add(r)
    await db.flush()
    for t in lines:
        t.reconciliation_id = r.id
    await audit(db, cu, "bank.reconciled", "BankReconciliation", r.id, new={"bank": b.name, "date": day, "statement": statement, "ledger": p["ledger_balance"], "outstanding": len(p["outstanding"])})
    return r


async def review_reconciliation(db: AsyncSession, cu: Any, r: BankReconciliation) -> None:
    if r.status != "PREPARED":
        raise conflict("INVALID_STATE_TRANSITION", "Already reviewed", "បានពិនិត្យរួចហើយ")
    if r.created_by == cu.id:
        raise forbidden("Someone else has to review your reconciliation", "SOD_VIOLATION")
    r.status, r.reviewed_by, r.reviewed_at = "REVIEWED", cu.id, utc_now()
    await audit(db, cu, "bank.reconciliation_reviewed", "BankReconciliation", r.id, new={"date": r.statement_date})


# ------------------------------------------------------------------------------- export to another accounting system (13.7)
async def export_batch(db: AsyncSession, cu: Any, company: Company, start: date, end: date) -> JournalExport:
    await db.execute(select(Company.id).where(Company.id == company.id).with_for_update())
    entries = (await db.execute(select(JournalEntry).where(JournalEntry.company_id == company.id, JournalEntry.status == "POSTED", JournalEntry.export_batch.is_(None), JournalEntry.entry_date >= start, JournalEntry.entry_date <= end))).scalars().all()
    if not entries:
        raise conflict("NOTHING_TO_EXPORT", "All journals of these days were already exported", "ទិន្នានុប្បវត្តិទាំងអស់បាននាំចេញរួចហើយ")
    b = await _batch(db, cu, company, start, end, len(entries), None, None)
    for e in entries:
        e.export_batch = b.batch_no
    await db.flush()
    b.control_total = await _control(db, company.id, b.batch_no)
    await audit(db, cu, "journals.exported", "JournalExport", b.id, new={"batch": b.batch_no, "entries": b.entry_count, "control_total": b.control_total})
    return b


async def repeat_export(db: AsyncSession, cu: Any, company: Company, b: JournalExport, reason: str) -> JournalExport:
    n = b.repeats_no or b.batch_no
    again = await _batch(db, cu, company, b.date_from, b.date_to, b.entry_count, n, reason)
    again.control_total = await _control(db, company.id, n)
    await audit(db, cu, "journals.exported_again", "JournalExport", again.id, new={"batch": again.batch_no, "repeats": n}, reason=reason)
    return again


async def _batch(db: AsyncSession, cu: Any, company: Company, start: date, end: date, count: int, repeats: Optional[int], reason: Optional[str]) -> JournalExport:
    n = ((await db.execute(select(func.max(JournalExport.batch_no)).where(JournalExport.company_id == company.id))).scalar() or 0) + 1
    b = JournalExport(id=uuid.uuid4(), company_id=company.id, batch_no=n, repeats_no=repeats, date_from=start, date_to=end, entry_count=count, control_total=ZERO, reason=reason, created_by=cu.id)
    db.add(b)
    await db.flush()
    return b


async def _control(db: AsyncSession, company_id: uuid.UUID, batch: int) -> Decimal:
    return Decimal((await db.execute(select(func.sum(JournalLine.base_debit)).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).where(JournalEntry.company_id == company_id, JournalEntry.export_batch == batch))).scalar() or 0)


async def export_file(db: AsyncSession, b: JournalExport) -> bytes:
    """Account codes, separator and date format come from the working rules (option journal_export)."""
    how = await option(db, "journal_export")
    codes: Dict[str, str] = how.get("accounts") or {}
    out = io.StringIO()
    w = csv.writer(out, delimiter=how.get("delimiter") or ",", lineterminator="\r\n")
    w.writerow(["batch", "date", "journal", "account", "account_name", "description", "property", "branch", "currency", "rate", "debit", "credit", "base_debit", "base_credit", "source"])
    q = (select(JournalLine, JournalEntry, Account, Property.code, Branch.code).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).join(Account, Account.id == JournalLine.account_id).outerjoin(Property, Property.id == JournalLine.property_id).outerjoin(Branch, Branch.id == Property.branch_id)
         .where(JournalEntry.company_id == b.company_id, JournalEntry.export_batch == (b.repeats_no or b.batch_no)).order_by(JournalEntry.entry_date, JournalEntry.entry_no, JournalLine.line_no))
    debit = credit = ZERO
    for x, e, a, prop, branch in (await db.execute(q)).all():
        debit, credit = debit + x.base_debit, credit + x.base_credit
        w.writerow([b.batch_no, e.entry_date.strftime(how.get("date_format") or "%Y-%m-%d"), e.entry_no, codes.get(a.code, a.code), a.name_en, plain_cell(e.description), prop or "", branch or "", e.currency, e.fx_rate, x.debit, x.credit, x.base_debit, x.base_credit, f"{e.source_type}:{e.source_id}"])
    w.writerow(["CONTROL", "", b.entry_count, "", "", "", "", "", "", "", "", "", debit, credit, ""])
    return out.getvalue().encode("utf-8-sig")


def plain_cell(value: Any) -> Any:
    """Text that a spreadsheet would run as a formula gets a quote in front."""
    return "'" + value if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t") else value
