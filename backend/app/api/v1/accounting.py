"""Ledger: accounts, mappings, periods, journals, reconciliation and closing (SRS module ACC)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, File, Request, Response, UploadFile
from pydantic import Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.finance_common import Currency3, Money, Reason, pending_request, request_view, usernames
from app.api.v1.org import company_ids
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, not_found, unprocessable
from app.models.finance import Account, AccountingPeriod, AccountMapping, BankAccount, JournalEntry, JournalLine
from app.models.ledger import BankReconciliation, BankTransaction, JournalExport
from app.models.org import Company
from app.models.property import Property
from app.schemas.common import Code, StrictModel, ok
from app.services import ledger_service as gl
from app.services import posting
from app.services.common import apply_changes, audit, check_version, like, log_export, paginate, row
from app.services.idempotency import Once, once

router = APIRouter(prefix="/accounting", tags=["Accounting"])


async def the_company(db: AsyncSession, cu: CurrentUser, company_id: Optional[uuid.UUID]) -> uuid.UUID:
    """The ledger belongs to the whole company, so it needs access to the whole company."""
    ids = list((await db.execute(select(Company.id).where(Company.id.in_(cu.scopes["COMPANY"]), Company.id.in_(company_ids(cu))).order_by(Company.code))).scalars())
    if company_id is None and ids:
        return ids[0]
    if company_id not in ids:
        raise not_found("Company")
    return company_id


# ------------------------------------------------------------------------------- accounts and mappings
class AccountBody(StrictModel):
    company_id: Optional[uuid.UUID] = None
    code: Code
    name_en: str = Field(..., min_length=2, max_length=120)
    name_km: Optional[str] = Field(default=None, max_length=120)
    account_type: Literal["ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"]
    parent_id: Optional[uuid.UUID] = None
    is_postable: bool = True
    currency: Optional[str] = Field(default=None, pattern=r"^[A-Z]{3}$")


class AccountEdit(StrictModel):
    name_en: Optional[str] = Field(default=None, min_length=2, max_length=120)
    name_km: Optional[str] = Field(default=None, max_length=120)
    is_postable: Optional[bool] = None
    is_active: Optional[bool] = None


@router.get("/accounts")
async def list_accounts(company_id: Optional[uuid.UUID] = None, cu: CurrentUser = Depends(require_permission("journals", "view")), db: AsyncSession = Depends(get_db)):
    cid = await the_company(db, cu, company_id)
    sums = dict((await db.execute(select(JournalLine.account_id, func.sum(JournalLine.base_debit - JournalLine.base_credit)).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).where(JournalEntry.company_id == cid, JournalEntry.status == "POSTED").group_by(JournalLine.account_id))).tuples().all())
    rows = (await db.execute(select(Account).where(Account.company_id == cid).order_by(Account.code))).scalars()
    return ok([{**row(a), "balance": str((sums.get(a.id) or Decimal("0")) * (1 if a.account_type in ("ASSET", "EXPENSE") else -1))} for a in rows])


@router.post("/accounts", status_code=201)
async def create_account(payload: AccountBody, cu: CurrentUser = Depends(require_permission("finance_settings", "create")), db: AsyncSession = Depends(get_db)):
    cid = await the_company(db, cu, payload.company_id)
    if (await db.execute(select(Account.id).where(Account.company_id == cid, Account.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", "This account code exists already", "លេខកូដគណនីនេះមានរួចហើយ")
    if payload.parent_id:
        parent = await db.get(Account, payload.parent_id)
        if parent is None or parent.company_id != cid or parent.account_type != payload.account_type:
            raise unprocessable("INVALID_PARENT", "The parent must be an account of the same type", "គណនីមេត្រូវមានប្រភេទដូចគ្នា")
    a = Account(**{**payload.model_dump(), "company_id": cid}, created_by=cu.id)
    db.add(a)
    await audit(db, cu, "account.created", "Account", a.id, new={"code": a.code, "name": a.name_en})
    await db.commit()
    return ok(row(a))


@router.patch("/accounts/{account_id}")
async def update_account(account_id: uuid.UUID, payload: AccountEdit, request: Request, cu: CurrentUser = Depends(require_permission("finance_settings", "update")), db: AsyncSession = Depends(get_db)):
    a = (await db.execute(select(Account).where(Account.id == account_id).with_for_update())).scalar_one_or_none()
    if a is None:
        raise not_found("Account")
    await the_company(db, cu, a.company_id)
    check_version(request, a)
    values = payload.model_dump(exclude_unset=True)
    if values.get("is_active") is False or values.get("is_postable") is False:
        if (await db.execute(select(AccountMapping.id).where(AccountMapping.account_id == a.id).limit(1))).first():
            raise conflict("ACCOUNT_IN_USE", "The account is used in the mapping. Map something else first.", "គណនីនេះកំពុងប្រើក្នុងការកំណត់គណនី")
    old, new = apply_changes(a, values)
    await audit(db, cu, "account.updated", "Account", a.id, old=old, new=new)
    await db.commit()
    return ok(row(a))


class MappingBody(StrictModel):
    company_id: Optional[uuid.UUID] = None
    property_id: Optional[uuid.UUID] = None
    mapping_key: str = Field(..., min_length=2, max_length=50, pattern=r"^[A-Z_]+(:[A-Z0-9._/*-]+)?$")
    account_id: uuid.UUID


CONTROL_KEYS = {"AR": "ASSET", "DEPOSIT": "LIABILITY", "ADVANCE": "LIABILITY", "DEFERRED": "LIABILITY", "TENANT_CREDIT": "LIABILITY", "UNIDENTIFIED": "LIABILITY", "AP": "LIABILITY"}


@router.get("/mappings")
async def list_mappings(company_id: Optional[uuid.UUID] = None, cu: CurrentUser = Depends(require_permission("journals", "view")), db: AsyncSession = Depends(get_db)):
    cid = await the_company(db, cu, company_id)
    q = select(AccountMapping, Account, Property.code).join(Account, Account.id == AccountMapping.account_id).outerjoin(Property, Property.id == AccountMapping.property_id).where(AccountMapping.company_id == cid).order_by(AccountMapping.mapping_key, Property.code)
    return ok([{**row(m), "account_code": a.code, "account_en": a.name_en, "account_km": a.name_km, "property_code": code} for m, a, code in (await db.execute(q)).all()])


@router.put("/mappings")
async def save_mapping(payload: MappingBody, cu: CurrentUser = Depends(require_permission("finance_settings", "update")), db: AsyncSession = Depends(get_db)):
    cid = await the_company(db, cu, payload.company_id)
    a = await db.get(Account, payload.account_id)
    if a is None or a.company_id != cid or not a.is_postable or not a.is_active:
        raise unprocessable("INVALID_ACCOUNT", "Choose an active account that can be posted to", "សូមជ្រើសរើសគណនីសកម្ម")
    wanted = CONTROL_KEYS.get(payload.mapping_key)
    if wanted and a.account_type != wanted:  # BR-DEP-001: money held for tenants is never income
        raise unprocessable("INVALID_ACCOUNT", f"This must be a {wanted.lower()} account", "ប្រភេទគណនីមិនត្រឹមត្រូវ")
    if payload.property_id and (await db.get(Property, payload.property_id)).company_id != cid:
        raise not_found("Property")
    m = (await db.execute(select(AccountMapping).where(AccountMapping.company_id == cid, AccountMapping.mapping_key == payload.mapping_key,
                                                       AccountMapping.property_id == payload.property_id if payload.property_id else AccountMapping.property_id.is_(None)).with_for_update())).scalar_one_or_none()
    if wanted and m and m.account_id != a.id and (await db.execute(select(JournalLine.id).where(JournalLine.account_id == m.account_id).limit(1))).first():
        raise conflict("ACCOUNT_IN_USE", "This control account already has postings and cannot be exchanged", "គណនីត្រួតពិនិត្យនេះមានប្រតិបត្តិការរួចហើយ")
    old = m.account_id if m else None
    if m is None:
        m = AccountMapping(company_id=cid, property_id=payload.property_id, mapping_key=payload.mapping_key, account_id=a.id, created_by=cu.id)
        db.add(m)
    m.account_id = a.id
    a.is_control = a.is_control or bool(wanted)
    await audit(db, cu, "account_mapping.saved", "AccountMapping", m.id, old={"account_id": old}, new={"key": m.mapping_key, "account": a.code})
    await db.commit()
    return ok(row(m))


# ------------------------------------------------------------------------------- journals
@router.get("/journals")
async def list_journals(company_id: Optional[uuid.UUID] = None, q: Optional[str] = None, status: Optional[str] = None, kind: Optional[str] = None, account_id: Optional[uuid.UUID] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
                        page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(require_permission("journals", "view")), db: AsyncSession = Depends(get_db)):
    cid = await the_company(db, cu, company_id)
    stmt = select(JournalEntry).where(JournalEntry.company_id == cid).order_by(JournalEntry.entry_date.desc(), JournalEntry.created_at.desc(), JournalEntry.id)
    if q:
        stmt = stmt.where(or_(JournalEntry.entry_no.ilike(like(q), escape="\\"), JournalEntry.description.ilike(like(q), escape="\\")))
    if status:
        stmt = stmt.where(JournalEntry.status == status)
    if kind:
        stmt = stmt.where(JournalEntry.kind == kind)
    if account_id:
        stmt = stmt.where(JournalEntry.id.in_(select(JournalLine.entry_id).where(JournalLine.account_id == account_id)))
    if date_from:
        stmt = stmt.where(JournalEntry.entry_date >= date_from)
    if date_to:
        stmt = stmt.where(JournalEntry.entry_date <= date_to)
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    sums = dict((await db.execute(select(JournalLine.entry_id, func.sum(JournalLine.debit)).where(JournalLine.entry_id.in_([r.id for r in rows])).group_by(JournalLine.entry_id))).tuples().all())
    return ok([{**row(e), "total": str(sums.get(e.id, 0))} for e in rows], page=page, page_size=page_size, total=total)


async def journal_view(db: AsyncSession, e: JournalEntry) -> Dict[str, Any]:
    users = await usernames(db)
    lines = (await db.execute(select(JournalLine, Account).join(Account, Account.id == JournalLine.account_id).where(JournalLine.entry_id == e.id).order_by(JournalLine.line_no))).all()
    back = (await db.execute(select(JournalEntry).where(JournalEntry.reversal_of_id == e.id, JournalEntry.status != "REJECTED"))).scalars().first()
    props = dict((await db.execute(select(Property.id, Property.code))).tuples().all())
    return {**row(e), "created_by_name": users.get(e.created_by), "posted_by_name": users.get(e.posted_by), "property_code": props.get(e.property_id), "reversed_by_id": str(back.id) if back else None, "reversed_by_no": back.entry_no if back else None,
            "lines": [{**row(x), "account_code": a.code, "account_en": a.name_en, "account_km": a.name_km, "property_code": props.get(x.property_id)} for x, a in lines]}


async def the_journal(db: AsyncSession, cu: CurrentUser, journal_id: uuid.UUID, lock: bool = False) -> JournalEntry:
    q = select(JournalEntry).where(JournalEntry.id == journal_id)
    e = (await db.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
    if e is None:
        raise not_found("Journal")
    await the_company(db, cu, e.company_id)
    return e


@router.get("/journals/{journal_id}")
async def get_journal(journal_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("journals", "view")), db: AsyncSession = Depends(get_db)):
    e = await the_journal(db, cu, journal_id)
    return ok({**await journal_view(db, e), "pending_request": request_view(cu, await pending_request(db, "JournalEntry", e.id)) if e.status == "PENDING" else None})


class LineIn(StrictModel):
    account_id: uuid.UUID
    debit: Money = Decimal("0")
    credit: Money = Decimal("0")
    property_id: Optional[uuid.UUID] = None
    memo: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def one_side(self):
        if (self.debit > 0) == (self.credit > 0):
            raise ValueError("Enter a debit or a credit")
        return self


class JournalBody(StrictModel):
    company_id: Optional[uuid.UUID] = None
    entry_date: date
    description: str = Field(..., min_length=5, max_length=300)
    currency: Currency3
    property_id: Optional[uuid.UUID] = None
    lines: List[LineIn] = Field(..., min_length=2, max_length=200)


@router.post("/journals", status_code=201)
async def create_journal(payload: JournalBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("journals", "create")), db: AsyncSession = Depends(get_db)):
    """FR-ACC-006: posted when someone else approved it."""
    if again := await o.start():
        return again
    cid = await the_company(db, cu, payload.company_id)
    ids = {x for x in [payload.property_id, *(ln.property_id for ln in payload.lines)] if x}
    if len((await db.execute(select(Property.id).where(Property.id.in_(ids), Property.company_id == cid))).all()) != len(ids):
        raise not_found("Property")
    e = await gl.propose_journal(db, cu, cid, day=payload.entry_date, text=payload.description, currency=payload.currency, property_id=payload.property_id, lines=[posting.L(x.account_id, x.debit, x.credit, property_id=x.property_id, memo=x.memo) for x in payload.lines])
    return await o.finish(ok({"id": str(e.id), "status": e.status}))


class ReverseBody(StrictModel):
    entry_date: date
    reason: Reason


@router.post("/journals/{journal_id}/reverse", status_code=201)
async def reverse_journal(journal_id: uuid.UUID, payload: ReverseBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("journals", "reverse")), db: AsyncSession = Depends(get_db)):
    """BR-ACC-004. Automatic journals are corrected where they arose: invoice, payment, deposit, expense."""
    if again := await o.start():
        return again
    e = await the_journal(db, cu, journal_id, lock=True)
    if e.kind != "MANUAL" or e.status != "POSTED" or e.reversal_of_id:
        raise conflict("NOT_REVERSIBLE", "Only a posted manual journal is reversed here. Correct other journals at their source.", "អាចត្រឡប់បានតែទិន្នានុប្បវត្តិដោយដៃប៉ុណ្ណោះ")
    if (await db.execute(select(JournalEntry.id).where(JournalEntry.reversal_of_id == e.id, JournalEntry.status != "REJECTED"))).first():
        raise conflict("ALREADY_REVERSED", "This journal is already reversed", "ទិន្នានុប្បវត្តិនេះត្រូវបានត្រឡប់រួចហើយ")
    lines = (await db.execute(select(JournalLine).where(JournalLine.entry_id == e.id).order_by(JournalLine.line_no))).scalars()
    back = await gl.propose_journal(db, cu, e.company_id, day=payload.entry_date, text=f"Reversal of {e.entry_no}: {payload.reason}", currency=e.currency, property_id=e.property_id, reversal_of=e,
                                    lines=[posting.L(x.account_id, x.credit, x.debit, x.unit_id, x.agreement_id, x.tenant_id, x.property_id, x.memo) for x in lines])
    return await o.finish(ok({"id": str(back.id), "status": back.status}))


# ------------------------------------------------------------------------------- periods and reconciliation
@router.get("/periods")
async def list_periods(company_id: Optional[uuid.UUID] = None, cu: CurrentUser = Depends(require_permission("journals", "view")), db: AsyncSession = Depends(get_db)):
    cid = await the_company(db, cu, company_id)
    users = await usernames(db)
    return ok([{**row(p), "closed_by_name": users.get(p.closed_by)} for p in (await db.execute(select(AccountingPeriod).where(AccountingPeriod.company_id == cid).order_by(AccountingPeriod.start_date.desc()))).scalars()])


@router.get("/reconciliation")
async def subledger_reconciliation(company_id: Optional[uuid.UUID] = None, cu: CurrentUser = Depends(require_permission("journals", "view")), db: AsyncSession = Depends(get_db)):
    """BR-ACC-003: control accounts against invoices, credits, deposits and advance rent."""
    rows: List[Dict[str, Any]] = await posting.reconcile(db, await the_company(db, cu, company_id))
    return ok({"rows": rows, "balanced": all(Decimal(r["difference"]) == 0 for r in rows)})


async def the_period(db: AsyncSession, cu: CurrentUser, period_id: uuid.UUID, lock: bool = False) -> AccountingPeriod:
    q = select(AccountingPeriod).where(AccountingPeriod.id == period_id)
    p = (await db.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
    if p is None:
        raise not_found("Period")
    await the_company(db, cu, p.company_id)
    return p


@router.get("/periods/{period_id}/checks")
async def get_checks(period_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("journals", "view")), db: AsyncSession = Depends(get_db)):
    p = await the_period(db, cu, period_id)
    checks = p.checks["checks"] if p.status == "CLOSED" and p.checks else await gl.period_checks(db, p)
    return ok({"checks": checks, "ready": all(c["ok"] for c in checks), "status": p.status, "pending_request": request_view(cu, await pending_request(db, "AccountingPeriod", p.id))})


@router.post("/periods/{period_id}/close")
async def close_period(period_id: uuid.UUID, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("journals", "process")), db: AsyncSession = Depends(get_db)):
    """FR-ACC-013: all checks pass, then the General Manager or the Owner approves."""
    if again := await o.start():
        return again
    p = await the_period(db, cu, period_id, lock=True)
    if await pending_request(db, "AccountingPeriod", p.id):
        raise conflict("REQUEST_PENDING", "Closing is already waiting for approval", "ការបិទកំពុងរង់ចាំការអនុម័ត")
    req = await gl.ask_close(db, cu, p)
    return await o.finish(ok({"id": str(p.id), "request_id": str(req.id)}))


class ReasonBody(StrictModel):
    reason: Reason


@router.post("/periods/{period_id}/reopen")
async def reopen_period(period_id: uuid.UUID, payload: ReasonBody, cu: CurrentUser = Depends(require_permission("journals", "approve")), db: AsyncSession = Depends(get_db)):
    p = await the_period(db, cu, period_id, lock=True)
    await gl.reopen(db, cu, p, payload.reason)
    await db.commit()
    return ok(row(p))


# ------------------------------------------------------------------------------- bank reconciliation
async def the_bank(db: AsyncSession, cu: CurrentUser, bank_id: uuid.UUID, lock: bool = False) -> BankAccount:
    q = select(BankAccount).where(BankAccount.id == bank_id)
    b = (await db.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
    if b is None:
        raise not_found("Bank account")
    await the_company(db, cu, b.company_id)
    return b


async def the_transaction(db: AsyncSession, cu: CurrentUser, txn_id: uuid.UUID) -> tuple[BankAccount, BankTransaction]:
    t = await db.get(BankTransaction, txn_id)
    if t is None:
        raise not_found("Bank line")
    b = await the_bank(db, cu, t.bank_account_id, lock=True)
    await db.refresh(t)
    return b, t


@router.post("/bank-accounts/{bank_id}/statement", status_code=201)
async def import_statement(bank_id: uuid.UUID, file: UploadFile = File(...), cu: CurrentUser = Depends(require_permission("journals", "process")), db: AsyncSession = Depends(get_db)):
    """CSV with date, description, reference and amount (or credit and debit). A line that is already there is skipped."""
    data = await file.read(2_000_001)
    if len(data) > 2_000_000:
        raise unprocessable("FILE_TOO_LARGE", "The file is larger than 2 MB", "ឯកសារធំជាង 2 MB")
    b = await the_bank(db, cu, bank_id, lock=True)
    done = await gl.import_statement(db, cu, b, gl.read_statement(data))
    await db.commit()
    return ok(done)


@router.get("/bank-accounts/{bank_id}/reconciliation")
async def bank_position(bank_id: uuid.UUID, statement_date: Optional[date] = None, cu: CurrentUser = Depends(require_permission("journals", "view")), db: AsyncSession = Depends(get_db)):
    """The work list: open bank lines with a proposal, open ledger items, and what the statement should say."""
    b, day = await the_bank(db, cu, bank_id), statement_date or date.today()
    users = await usernames(db)
    lines = (await db.execute(select(BankTransaction).where(BankTransaction.bank_account_id == b.id, BankTransaction.reconciliation_id.is_(None)).order_by(BankTransaction.txn_date, BankTransaction.created_at))).scalars().all()
    items = await gl.ledger_items(db, b, date.today())
    proposals = gl.propose_matches([t for t in lines if not t.is_matched], items)
    pos = await gl.position(db, b, day)
    done = (await db.execute(select(BankReconciliation).where(BankReconciliation.bank_account_id == b.id).order_by(BankReconciliation.statement_date.desc()).limit(24))).scalars().all()
    return ok({"bank": row(b), "lines": [{**row(t), "proposal": proposals.get(t.id)} for t in lines], "items": items, "ledger_balance": str(pos["ledger_balance"]), "expected_statement": str(pos["expected_statement"]), "outstanding": len(pos["outstanding"]), "unmatched": pos["unmatched"],
               "reconciliations": [{**row(r), "prepared_by": users.get(r.created_by), "reviewed_by_name": users.get(r.reviewed_by), "can_review": r.status == "PREPARED" and r.created_by != cu.id and cu.has_permission("journals", "process")} for r in done]})


class MatchBody(StrictModel):
    journal_line_ids: List[uuid.UUID] = Field(..., min_length=1, max_length=100)


@router.post("/bank-transactions/{txn_id}/match")
async def match_transaction(txn_id: uuid.UUID, payload: MatchBody, cu: CurrentUser = Depends(require_permission("journals", "process")), db: AsyncSession = Depends(get_db)):
    b, t = await the_transaction(db, cu, txn_id)
    await gl.match(db, cu, b, t, payload.journal_line_ids)
    await db.commit()
    return ok({"id": str(t.id), "is_matched": True})


@router.post("/bank-transactions/{txn_id}/unmatch")
async def unmatch_transaction(txn_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("journals", "process")), db: AsyncSession = Depends(get_db)):
    _, t = await the_transaction(db, cu, txn_id)
    await gl.unmatch(db, cu, t)
    await db.commit()
    return ok({"id": str(t.id), "is_matched": False})


@router.post("/bank-accounts/{bank_id}/auto-match")
async def match_sure_ones(bank_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("journals", "process")), db: AsyncSession = Depends(get_db)):
    """Accepts only the proposals where amount, day and reference agree."""
    b = await the_bank(db, cu, bank_id, lock=True)
    lines = {t.id: t for t in (await db.execute(select(BankTransaction).where(BankTransaction.bank_account_id == b.id, BankTransaction.is_matched.is_(False)))).scalars()}
    sure = {i: x for i, x in gl.propose_matches(list(lines.values()), await gl.ledger_items(db, b, date.today())).items() if x["sure"]}
    for i, x in sure.items():
        await gl.match(db, cu, b, lines[i], [uuid.UUID(x["id"])])
    await db.commit()
    return ok({"matched": len(sure)})


class FinishBody(StrictModel):
    statement_date: date
    statement_balance: Decimal = Field(..., max_digits=18, decimal_places=2)
    note: Optional[str] = Field(default=None, max_length=1000)


@router.post("/bank-accounts/{bank_id}/reconciliations", status_code=201)
async def finish_reconciliation(bank_id: uuid.UUID, payload: FinishBody, cu: CurrentUser = Depends(require_permission("journals", "process")), db: AsyncSession = Depends(get_db)):
    b = await the_bank(db, cu, bank_id, lock=True)
    r = await gl.finish_reconciliation(db, cu, b, payload.statement_date, payload.statement_balance, payload.note)
    await db.commit()
    return ok(row(r))


@router.post("/bank-reconciliations/{reconciliation_id}/review")
async def review_reconciliation(reconciliation_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("journals", "process")), db: AsyncSession = Depends(get_db)):
    r = (await db.execute(select(BankReconciliation).where(BankReconciliation.id == reconciliation_id).with_for_update())).scalar_one_or_none()
    if r is None:
        raise not_found("Reconciliation")
    await the_bank(db, cu, r.bank_account_id)
    await gl.review_reconciliation(db, cu, r)
    await db.commit()
    return ok(row(r))


# ------------------------------------------------------------------------------- export (FR-ACC-015)
class ExportBody(StrictModel):
    company_id: Optional[uuid.UUID] = None
    date_from: date
    date_to: date


@router.get("/exports")
async def list_exports(company_id: Optional[uuid.UUID] = None, cu: CurrentUser = Depends(require_permission("journals", "export")), db: AsyncSession = Depends(get_db)):
    cid, users = await the_company(db, cu, company_id), await usernames(db)
    waiting = (await db.execute(select(func.count(JournalEntry.id)).where(JournalEntry.company_id == cid, JournalEntry.status == "POSTED", JournalEntry.export_batch.is_(None)))).scalar()
    rows = (await db.execute(select(JournalExport).where(JournalExport.company_id == cid).order_by(JournalExport.batch_no.desc()))).scalars()
    return ok({"waiting": waiting, "batches": [{**row(b), "created_by_name": users.get(b.created_by)} for b in rows]})


@router.post("/exports", status_code=201)
async def create_export(payload: ExportBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("journals", "export")), db: AsyncSession = Depends(get_db)):
    """Each journal leaves in one batch only."""
    if again := await o.start():
        return again
    cid = await the_company(db, cu, payload.company_id)
    b = await gl.export_batch(db, cu, await db.get(Company, cid), payload.date_from, payload.date_to)
    return await o.finish(ok(row(b)))


async def the_export(db: AsyncSession, cu: CurrentUser, export_id: uuid.UUID) -> JournalExport:
    b = await db.get(JournalExport, export_id)
    if b is None:
        raise not_found("Export")
    await the_company(db, cu, b.company_id)
    return b


@router.post("/exports/{export_id}/repeat", status_code=201)
async def repeat_export(export_id: uuid.UUID, payload: ReasonBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("journals", "export")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    b = await the_export(db, cu, export_id)
    new = await gl.repeat_export(db, cu, await db.get(Company, b.company_id), b, payload.reason)
    return await o.finish(ok(row(new)))


@router.get("/exports/{export_id}/file")
async def download_export(export_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("journals", "export")), db: AsyncSession = Depends(get_db)):
    """The file of a batch can be fetched once; after that a repeat has to be asked for with a reason."""
    from app.models.auth import ExportLog
    b = await the_export(db, cu, export_id)
    code = f"JOURNALS-{b.batch_no}"
    if (await db.execute(select(ExportLog.id).where(ExportLog.export_code == code, ExportLog.filters["export_id"].as_string() == str(b.id)).limit(1))).first():
        raise conflict("ALREADY_EXPORTED", "This batch was already downloaded. Export it again with a reason.", "បាច់នេះបានទាញយករួចហើយ")
    data = await gl.export_file(db, b)
    await log_export(db, cu, code, {"export_id": str(b.id), "control_total": str(b.control_total)}, b.entry_count)
    await db.commit()
    return Response(data, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="journals-{b.batch_no:05d}.csv"'})
