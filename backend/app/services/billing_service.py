"""Invoices: drafting, issuing, runs, credit notes, late fees (SRS 6.8, 8.4, 10)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, unprocessable
from app.models.agreement import AgreementVersion, RentalAgreement
from app.models.base import utc_now
from app.models.billing import NON_POSTING, OPEN_INVOICE, AdvanceRent, CreditNote, CreditNoteLine, Invoice, InvoiceLine, PaymentAllocation, TenantCredit
from app.models.org import Branch, Company, TaxCode
from app.models.property import Property
from app.models.unit import RentableUnit
from app.services import posting
from app.services.billing import Bill, Item, Line, bills, build_lines, money, on_day
from app.services.charges import category, charge_names, invoice_type
from app.services.common import audit
from app.services.numbering import next_number
from app.services.posting import ZERO, L, Source

ISSUE_DAYS_BEFORE = 5  # 10.3: invoices go out this many days before the period


# ------------------------------------------------------------------------------- drafting
async def minor_units(db: AsyncSession, currency: str) -> int:
    from app.models.org import Currency
    n = (await db.execute(select(Currency.minor_units).where(Currency.code == currency))).scalar_one_or_none()
    return 2 if n is None else n


async def tax_for(db: AsyncSession, company_id: uuid.UUID, tax_code_id: Optional[uuid.UUID], day: date) -> Optional[TaxCode]:
    """BR-BILL-008: only an active, verified code that is in force on the day."""
    if tax_code_id is None:
        return None
    t = await db.get(TaxCode, tax_code_id)
    if t is None or t.company_id != company_id or t.status != "ACTIVE" or t.effective_from > day or (t.effective_to and t.effective_to < day):
        raise unprocessable("TAX_CODE_INACTIVE", "Only an active, verified tax code can be used", "អាចប្រើតែលេខកូដពន្ធដែលបានផ្ទៀងផ្ទាត់ និងសកម្មប៉ុណ្ណោះ")
    return t


async def draft(db: AsyncSession, *, company_id: uuid.UUID, property_id: uuid.UUID, tenant_id: uuid.UUID, agreement_id: Optional[uuid.UUID], currency: str, due_date: date, grace_days: int, lines: Sequence[Dict[str, Any]],
                kind: Optional[str] = None, period: Tuple[Optional[date], Optional[date]] = (None, None), notes: Optional[str] = None, run_id: Optional[uuid.UUID] = None, related_id: Optional[uuid.UUID] = None,
                user_id: Optional[uuid.UUID] = None) -> Invoice:
    """lines: charge_code, description, amount; optional quantity, unit_price, discount, unit_id, tax_code_id, period_start/end, source, dedupe_key."""
    units = await minor_units(db, currency)
    inv = Invoice(id=uuid.uuid4(), company_id=company_id, property_id=property_id, tenant_id=tenant_id, agreement_id=agreement_id, billing_run_id=run_id, invoice_type=kind or invoice_type({x["charge_code"] for x in lines}),
                  status="DRAFT", currency=currency, due_date=due_date, grace_days=grace_days, period_start=period[0], period_end=period[1], notes=notes, related_invoice_id=related_id, created_by=user_id,
                  subtotal=ZERO, discount=ZERO, tax_total=ZERO, total=ZERO, settled=ZERO, credited=ZERO, written_off=ZERO, outstanding=ZERO)
    await fill(db, inv, lines, units)
    return inv


async def fill(db: AsyncSession, inv: Invoice, lines: Sequence[Dict[str, Any]], units: int) -> None:
    """(Re)write the lines and totals of a draft."""
    for old in (await db.execute(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id))).scalars():
        await db.delete(old)
    rows, subtotal, discount, taxes = [], ZERO, ZERO, ZERO
    for n, x in enumerate(lines, start=1):
        amount, less = money(Decimal(x["amount"]), units), money(Decimal(x.get("discount") or 0), units)
        tax = await tax_for(db, inv.company_id, x.get("tax_code_id"), date.today())
        rate, tax_amount = ZERO, ZERO
        if less > amount or less < 0:
            raise unprocessable("INVALID_DISCOUNT", "The discount is larger than the amount", "ការបញ្ចុះតម្លៃធំជាងចំនួនទឹកប្រាក់")
        if tax:
            rate = tax.rate_pct
            if tax.is_inclusive:  # the price already contains the tax: take it out
                gross = amount - less
                net = money(gross * 100 / (100 + rate), units)
                tax_amount, amount = gross - net, net + less
            else:
                tax_amount = money((amount - less) * rate / 100, units)
        rows.append(InvoiceLine(invoice_id=inv.id, line_no=n, source=x.get("source", "MANUAL"), charge_code=x["charge_code"], agreement_id=inv.agreement_id, unit_id=x.get("unit_id"), description=x["description"][:300],
                                quantity=Decimal(x.get("quantity") or 1), unit_price=Decimal(x["unit_price"] if x.get("unit_price") is not None else x["amount"]), amount=amount, discount=less, tax_code_id=x.get("tax_code_id"), tax_rate=rate,
                                tax_amount=tax_amount, period_start=x.get("period_start"), period_end=x.get("period_end"), dedupe_key=x.get("dedupe_key"), credited=ZERO, recognised=True, is_cancelled=False))
        subtotal, discount, taxes = subtotal + amount, discount + less, taxes + tax_amount
    inv.subtotal, inv.discount, inv.tax_total, inv.total = subtotal, discount, taxes, subtotal - discount + taxes
    db.add(inv)
    await db.flush()
    db.add_all(rows)
    await db.flush()


async def lines_of(db: AsyncSession, invoice_id: uuid.UUID) -> List[InvoiceLine]:
    return list((await db.execute(select(InvoiceLine).where(InvoiceLine.invoice_id == invoice_id).order_by(InvoiceLine.line_no))).scalars())


async def lock_invoice(db: AsyncSession, invoice_id: uuid.UUID) -> Invoice:
    return (await db.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update().execution_options(populate_existing=True))).scalar_one()


# ------------------------------------------------------------------------------- balance and status
def refresh(inv: Invoice) -> None:
    """Outstanding and status follow from what was settled and credited (BR-BILL-006)."""
    inv.outstanding = inv.total - inv.settled - inv.credited - inv.written_off
    if inv.outstanding < 0:
        raise unprocessable("OVER_ALLOCATION", "The amount is larger than what is still owed on the invoice", "ចំនួនទឹកប្រាក់លើសពីចំនួនដែលនៅជំពាក់")
    if inv.outstanding == 0:
        inv.status = "CREDITED" if inv.total > 0 and inv.credited == inv.total else "PAID"
    else:
        inv.status = "PARTIALLY_PAID" if inv.settled > 0 else "ISSUED"
    inv.row_version += 1


def overdue(inv: Invoice, today: Optional[date] = None) -> bool:
    return inv.status in OPEN_INVOICE and inv.outstanding > 0 and (today or date.today()) > inv.due_date + timedelta(days=inv.grace_days)


async def allocate(db: AsyncSession, inv: Invoice, amount: Decimal, source: str, day: date, user_id: Optional[uuid.UUID], **link: Any) -> PaymentAllocation:
    """A signed row. The invoice must be locked. Posting is the caller's part."""
    row = PaymentAllocation(invoice_id=inv.id, source=source, amount=amount, allocated_on=day, created_by=user_id, **link)
    db.add(row)
    inv.settled += amount
    refresh(inv)
    await db.flush()
    return row


# ------------------------------------------------------------------------------- issuing
def _income(inv: Invoice, ln: InvoiceLine) -> str:
    return f"CHARGE:{ln.charge_code}" if ln.recognised else "DEFERRED"


async def issue(db: AsyncSession, cu: Any, inv: Invoice, issue_date: Optional[date] = None) -> Invoice:
    """DRAFT -> ISSUED: number, journal, advance rent. All of it or nothing (BR-ACC-001)."""
    if inv.status != "DRAFT":
        raise conflict("INVALID_STATE_TRANSITION", "Only a draft can be issued", "អាចចេញបានតែសេចក្តីព្រាង")
    lines, day = await lines_of(db, inv.id), issue_date or date.today()
    if not lines or inv.total <= 0:
        raise unprocessable("EMPTY_INVOICE", "An invoice needs at least one amount above zero", "វិក្កយបត្រត្រូវមានចំនួនធំជាងសូន្យ")
    for ln in lines:
        await tax_for(db, inv.company_id, ln.tax_code_id, day)
    if inv.due_date < day:
        inv.due_date = day
    company, prop = await db.get(Company, inv.company_id), await db.get(Property, inv.property_id)
    posts = inv.invoice_type not in NON_POSTING
    if posts:
        await posting.period_for(db, inv.company_id, day)
        for ln in lines:  # D-17: income of a period that has not begun waits as a liability
            if ln.source == "SCHEDULE" and ln.period_start and ln.period_start > day:
                ln.recognise_on, ln.recognised = ln.period_start, False
    inv.invoice_no = await next_number(db, "INVOICE", company, await db.get(Branch, prop.branch_id), prop.code)
    inv.issue_date, inv.issued_at, inv.issued_by = day, utc_now(), cu.id if cu else None
    rate = await posting.rate_on(db, company.id, inv.currency, "KHR", day) if inv.currency != "KHR" else None
    inv.khr_rate = rate.rate if rate and rate.from_currency == inv.currency else None
    inv.status = "ISSUED"
    refresh(inv)
    await db.flush()
    if posts:
        dims = {"agreement_id": inv.agreement_id, "tenant_id": inv.tenant_id}
        await posting.post(db, inv.company_id, day, Source("INVOICE", inv.id, "ISSUE", f"Invoice {inv.invoice_no}"),
                           [L("AR", debit=inv.total, **dims), *(L(_income(inv, ln), credit=ln.amount - ln.discount, unit_id=ln.unit_id, **dims) for ln in lines), L("TAX", credit=inv.tax_total, **dims)],
                           currency=inv.currency, property_id=inv.property_id, user_id=cu.id if cu else None)
    await audit(db, cu, "invoice.issued", "Invoice", inv.id, new={"invoice_no": inv.invoice_no, "total": inv.total, "currency": inv.currency, "due_date": inv.due_date})
    if posts:
        await apply_advance(db, cu, inv, lines, day)
    return inv


async def apply_advance(db: AsyncSession, cu: Any, inv: Invoice, lines: List[InvoiceLine], day: date) -> None:
    """11.5: rent paid in advance settles the rent of the invoice (J5b)."""
    rent = sum((ln.amount - ln.discount + ln.tax_amount for ln in lines if category(ln.charge_code) == "RENT"), ZERO)
    if not inv.agreement_id or not rent:
        return
    adv = (await db.execute(select(AdvanceRent).where(AdvanceRent.agreement_id == inv.agreement_id, AdvanceRent.currency == inv.currency).with_for_update())).scalar_one_or_none()
    if adv is None or adv.balance <= 0:
        return
    if adv.keep_for_last_period:
        end = (await db.execute(select(RentalAgreement.end_date).where(RentalAgreement.id == inv.agreement_id))).scalar_one()
        if end is None or not inv.period_end or inv.period_end < end:
            return
    await use_advance(db, cu, inv, adv, min(rent, adv.balance, inv.outstanding), day)


async def use_advance(db: AsyncSession, cu: Any, inv: Invoice, adv: AdvanceRent, amount: Decimal, day: date) -> None:
    row = await allocate(db, inv, amount, "ADVANCE", day, cu.id if cu else None, advance_id=adv.id)
    adv.applied += amount
    adv.balance -= amount
    dims = {"agreement_id": inv.agreement_id, "tenant_id": inv.tenant_id}
    await posting.post(db, inv.company_id, day, Source("ALLOCATION", row.id, "APPLY", f"Advance rent applied to {inv.invoice_no}"), [L("ADVANCE", debit=amount, **dims), L("AR", credit=amount, **dims)],
                       currency=inv.currency, property_id=inv.property_id, user_id=cu.id if cu else None)
    await audit(db, cu, "advance_rent.applied", "Invoice", inv.id, new={"amount": amount, "left": adv.balance})


async def release_income(db: AsyncSession, today: Optional[date] = None) -> int:
    """J5: on the first day of the period the income is recognised. Safe to run again."""
    today, done = today or date.today(), 0
    q = select(InvoiceLine.invoice_id, InvoiceLine.recognise_on).join(Invoice, Invoice.id == InvoiceLine.invoice_id).where(
        InvoiceLine.recognised.is_(False), InvoiceLine.recognise_on <= today, Invoice.status.notin_(("DRAFT", "CANCELLED"))).distinct()
    for invoice_id, day in (await db.execute(q)).all():
        inv = await lock_invoice(db, invoice_id)
        lines = [ln for ln in await lines_of(db, inv.id) if not ln.recognised and ln.recognise_on == day]
        if not lines or inv.status == "CANCELLED":
            continue
        dims = {"agreement_id": inv.agreement_id, "tenant_id": inv.tenant_id}
        rows = [(ln, ln.amount - ln.discount - ln.credited) for ln in lines]
        for ln in lines:
            ln.recognised = True
        # A closed month cannot take the entry any more: then it goes into today's month (BR-ACC-005).
        period = await posting.period_for(db, inv.company_id, day, must_be_open=False)
        await posting.post(db, inv.company_id, day if period.status == "OPEN" else today, Source("INVOICE", inv.id, f"RECOGNISE:{day}", f"Income of {inv.invoice_no} from {day:%d/%m/%Y}"),
                           [x for ln, net in rows for x in (L("DEFERRED", debit=net, unit_id=ln.unit_id, **dims), L(f"CHARGE:{ln.charge_code}", credit=net, unit_id=ln.unit_id, **dims))], currency=inv.currency, property_id=inv.property_id)
        await db.commit()
        done += 1
    return done


async def cancel(db: AsyncSession, cu: Any, inv: Invoice, reason: str) -> None:
    """BR-BILL-005: number kept, journals reversed today, the billed periods can be billed again."""
    await cancellable(db, inv)
    lines = await lines_of(db, inv.id)
    if inv.status != "DRAFT":
        for a in list((await db.execute(select(PaymentAllocation).where(PaymentAllocation.invoice_id == inv.id, PaymentAllocation.source == "ADVANCE"))).scalars()):
            await undo_advance(db, cu, inv, a)
        for e in await posting.entries_of(db, "INVOICE", inv.id):
            if e.reversal_of_id is None:
                await posting.reverse(db, e, date.today(), f"CANCEL:{e.source_event}"[:40], f"Cancellation of {inv.invoice_no}", cu.id if cu else None)
    for ln in lines:
        ln.is_cancelled = True
    from app.services import utility_service as uts
    await uts.release(db, inv)
    old, inv.status = inv.status, "CANCELLED"
    inv.outstanding, inv.cancelled_at, inv.cancel_reason = ZERO, utc_now(), reason
    inv.row_version += 1
    await db.flush()
    await audit(db, cu, "invoice.cancelled", "Invoice", inv.id, old={"status": old}, new={"invoice_no": inv.invoice_no}, reason=reason)


async def undo_advance(db: AsyncSession, cu: Any, inv: Invoice, a: PaymentAllocation) -> None:
    net = (await db.execute(select(func.sum(PaymentAllocation.amount)).where(PaymentAllocation.invoice_id == inv.id, PaymentAllocation.advance_id == a.advance_id))).scalar() or ZERO
    if a.amount <= 0 or net <= 0:
        return
    adv = (await db.execute(select(AdvanceRent).where(AdvanceRent.id == a.advance_id).with_for_update())).scalar_one()
    row = await allocate(db, inv, -a.amount, "ADVANCE", date.today(), cu.id if cu else None, advance_id=adv.id)
    adv.applied -= a.amount
    adv.balance += a.amount
    dims = {"agreement_id": inv.agreement_id, "tenant_id": inv.tenant_id}
    await posting.post(db, inv.company_id, date.today(), Source("ALLOCATION", row.id, "UNDO", f"Advance rent returned from {inv.invoice_no}"), [L("AR", debit=a.amount, **dims), L("ADVANCE", credit=a.amount, **dims)],
                       currency=inv.currency, property_id=inv.property_id, user_id=cu.id if cu else None)


async def cancellable(db: AsyncSession, inv: Invoice) -> None:
    if inv.status in ("CANCELLED", "CREDITED"):
        raise conflict("INVALID_STATE_TRANSITION", "This invoice is already closed", "វិក្កយបត្រនេះបានបិទហើយ")
    if inv.status == "DRAFT":
        return
    paid = (await db.execute(select(func.sum(PaymentAllocation.amount)).where(PaymentAllocation.invoice_id == inv.id, PaymentAllocation.source != "ADVANCE"))).scalar() or ZERO
    if paid or inv.credited or inv.written_off:
        raise conflict("INVOICE_HAS_PAYMENTS", "The invoice has payments or credit notes. Use a credit note instead.", "វិក្កយបត្រមានការទូទាត់ ឬកំណត់ឥណទានរួចហើយ។ សូមប្រើកំណត់ឥណទាន")
    period = await posting.period_for(db, inv.company_id, inv.issue_date, must_be_open=False)
    if period.status == "CLOSED":
        raise conflict("PERIOD_CLOSED", "The accounting period of this invoice is closed. Use a credit note instead.", "រយៈពេលគណនេយ្យបានបិទ។ សូមប្រើកំណត់ឥណទាន")


# ------------------------------------------------------------------------------- credit notes (BR-BILL-005/006) and write-offs
async def credit_lines(db: AsyncSession, inv: Invoice, wanted: Sequence[Tuple[uuid.UUID, Decimal]]) -> List[CreditNoteLine]:
    """Amounts without tax; the tax follows in proportion."""
    lines, out, units = {ln.id: ln for ln in await lines_of(db, inv.id)}, [], await minor_units(db, inv.currency)
    for line_id, amount in wanted:
        ln = lines.pop(line_id, None)
        if ln is None:
            raise unprocessable("INVALID_LINE", "Choose lines of this invoice, each only once")
        net = ln.amount - ln.discount
        if amount <= 0 or amount > net - ln.credited:
            raise unprocessable("CREDIT_TOO_HIGH", f"At most {net - ln.credited} can still be credited on line {ln.line_no}", f"អាចឥណទានបានច្រើនបំផុត {net - ln.credited}", {"line_id": str(line_id), "max": str(net - ln.credited)})
        out.append(CreditNoteLine(invoice_line_id=ln.id, amount=amount, tax_amount=money(ln.tax_amount * amount / net, units)))
    return out


async def credit_waiting(db: AsyncSession, invoice_id: uuid.UUID) -> bool:
    return (await db.execute(select(CreditNote.id).where(CreditNote.invoice_id == invoice_id, CreditNote.status == "PENDING").limit(1))).first() is not None


async def propose_credit(db: AsyncSession, cu: Any, inv: Invoice, total: Decimal, tax: Decimal, reason: str, kind: str, lines: List[CreditNoteLine]) -> CreditNote:
    """Issued at once by an approver within their limit, else it waits for approval."""
    from app.services.approval_service import create_request, limit_for
    if await credit_waiting(db, inv.id):
        raise conflict("REQUEST_PENDING", "A credit note for this invoice is already waiting for approval", "កំណត់ឥណទានសម្រាប់វិក្កយបត្រនេះកំពុងរង់ចាំការអនុម័ត")
    cn = CreditNote(id=uuid.uuid4(), company_id=inv.company_id, property_id=inv.property_id, invoice_id=inv.id, tenant_id=inv.tenant_id, status="PENDING", kind=kind, currency=inv.currency, total=total, tax_total=tax, reason=reason, created_by=cu.id)
    db.add(cn)
    await db.flush()
    for x in lines:
        x.credit_note_id = cn.id
    db.add_all(lines)
    await db.flush()
    limit_type = "WRITE_OFF" if kind == "WRITE_OFF" else "CREDIT_NOTE"
    amount, limit = await posting.in_usd(db, inv.company_id, total, inv.currency), await limit_for(db, cu, limit_type)
    if kind == "CREDIT" and cu.has_permission("credit_notes", "approve") and (limit is None or amount <= limit):
        await issue_credit(db, cu, cn)
    else:
        name = "Write off" if kind == "WRITE_OFF" else "Credit note"
        await create_request(db, cu, request_type="CREDIT_NOTE", title=f"{name} {total} {inv.currency} for {inv.invoice_no}", entity_type="CreditNote", entity_id=cn.id, approver_roles=["GM", "OWNER"] if kind == "WRITE_OFF" else ["PROPMGR", "GM", "OWNER"],
                             reason=reason, limit_type=limit_type, amount=amount, property_id=inv.property_id)
    return cn


async def issue_credit(db: AsyncSession, cu: Any, cn: CreditNote) -> None:
    """Reduce the invoice; what is more than the outstanding amount becomes a credit of the tenant (E15)."""
    inv = await lock_invoice(db, cn.invoice_id)
    if inv.status in ("DRAFT", "CANCELLED") or inv.invoice_type in NON_POSTING:
        raise conflict("INVALID_STATE_TRANSITION", "This invoice cannot be credited", "មិនអាចឥណទានវិក្កយបត្រនេះបានទេ")
    company, prop, day = await db.get(Company, cn.company_id), await db.get(Property, cn.property_id), date.today()
    lines = {ln.id: ln for ln in await lines_of(db, inv.id)}
    rows = list((await db.execute(select(CreditNoteLine).where(CreditNoteLine.credit_note_id == cn.id))).scalars())
    dims, journal = {"agreement_id": inv.agreement_id, "tenant_id": inv.tenant_id}, []
    write_off = cn.kind == "WRITE_OFF"
    for r in rows:
        ln = lines[r.invoice_line_id]
        if ln.credited + r.amount > ln.amount - ln.discount:
            raise conflict("CREDIT_TOO_HIGH", "The invoice was credited in the meantime", "វិក្កយបត្រត្រូវបានឥណទានក្នុងពេលនេះ")
        ln.credited += r.amount
        journal.append(L(_income(inv, ln), debit=r.amount, unit_id=ln.unit_id, **dims))
    cn.applied_to_invoice = min(cn.total, inv.outstanding)
    cn.to_tenant_credit = cn.total - cn.applied_to_invoice
    if write_off:
        if cn.to_tenant_credit:
            raise conflict("CREDIT_TOO_HIGH", "The invoice was paid in the meantime", "វិក្កយបត្រត្រូវបានបង់ក្នុងពេលនេះ")
        inv.written_off += cn.total
        journal = [L("BAD_DEBT", debit=cn.total, **dims)]
    else:
        inv.credited += cn.applied_to_invoice
        journal.append(L("TAX", debit=cn.tax_total, **dims))
    refresh(inv)
    cn.credit_note_no = await next_number(db, "CREDIT_NOTE", company, await db.get(Branch, prop.branch_id), prop.code)
    cn.status, cn.issue_date = "ISSUED", day
    await db.flush()
    if cn.to_tenant_credit:
        db.add(TenantCredit(company_id=cn.company_id, property_id=cn.property_id, tenant_id=cn.tenant_id, currency=cn.currency, source="CREDIT_NOTE", credit_note_id=cn.id, amount=cn.to_tenant_credit, remaining=cn.to_tenant_credit, created_by=cu.id if cu else None))
    await posting.post(db, cn.company_id, day, Source("CREDIT_NOTE", cn.id, "ISSUE", f"{'Write-off' if write_off else 'Credit note'} {cn.credit_note_no} for {inv.invoice_no}"),
                       [*journal, L("AR", credit=cn.applied_to_invoice, **dims), L("TENANT_CREDIT", credit=cn.to_tenant_credit, **dims)], currency=cn.currency, property_id=cn.property_id, user_id=cu.id if cu else None)
    await audit(db, cu, "invoice.written_off" if write_off else "credit_note.issued", "Invoice", inv.id, new={"credit_note_no": cn.credit_note_no, "total": cn.total, "to_tenant_credit": cn.to_tenant_credit}, reason=cn.reason)


# ------------------------------------------------------------------------------- recurring invoices (10.5)
def _key(agreement_id: Any, item: Item) -> str:
    return f"S:{agreement_id}:{item.line.unit_id or '-'}:{item.line.charge_code}:{item.period_start}"


async def due_days(db: AsyncSession, a: RentalAgreement, v: AgreementVersion) -> List[Tuple[date, int]]:
    executed = (await db.execute(select(AgreementVersion).where(AgreementVersion.agreement_id == a.id, AgreementVersion.version_status.in_(("EXECUTED", "SUPERSEDED"))).order_by(AgreementVersion.version_no))).scalars()
    return [(x.effective_from, x.due_day) for x in executed] or [(v.effective_from, v.due_day)]


async def _terminated(db: AsyncSession, agreement_id: uuid.UUID) -> bool:
    from app.models.lease_end import TerminationRequest
    return (await db.execute(select(TerminationRequest.id).where(TerminationRequest.agreement_id == agreement_id, TerminationRequest.status == "APPROVED"))).first() is not None


async def schedule_lines(db: AsyncSession, a: RentalAgreement, v: AgreementVersion, upto: date) -> Tuple[List[Line], bool]:
    """The lines of the agreement. D-07: a tenant who stays after the end date goes on at the last rent."""
    lines, hold_over = build_lines(v.pricing, await minor_units(db, a.currency)), False
    if a.status == "ACTIVE" and v.end_date and v.agreement_type != "SHORT_TERM" and upto > v.end_date and date.today() > v.end_date and not await _terminated(db, a.id):
        hold_over = True
        for ln in lines:
            if ln.end == v.end_date:
                ln.end = None
    return lines, hold_over


async def bills_of(db: AsyncSession, a: RentalAgreement, v: AgreementVersion, since: date, until: date, count: int = 6) -> Tuple[List[Bill], bool]:
    lines, hold_over = await schedule_lines(db, a, v, until)
    return bills(lines, agreement_start=v.start_date, anchor=v.billing_anchor, method=v.proration_method, due_days=await due_days(db, a, v), minor_units=await minor_units(db, a.currency), from_date=max(since, v.start_date), count=count), hold_over


async def billed_lines(db: AsyncSession, agreement_ids: Iterable[uuid.UUID]) -> Dict[tuple, List[InvoiceLine]]:
    """Schedule and adjustment lines that are not cancelled, by agreement, unit and charge."""
    out: Dict[tuple, List[InvoiceLine]] = {}
    for ln in (await db.execute(select(InvoiceLine).where(InvoiceLine.agreement_id.in_(list(agreement_ids)), InvoiceLine.is_cancelled.is_(False), InvoiceLine.source.in_(("SCHEDULE", "ADJUSTMENT"))))).scalars():
        out.setdefault((ln.agreement_id, str(ln.unit_id) if ln.unit_id else None, ln.charge_code), []).append(ln)
    return out


def _covers(rows: Iterable[InvoiceLine], start: date, end: date) -> bool:
    return any(x.source == "SCHEDULE" and x.period_start <= end and x.period_end >= start for x in rows)


def _schedule_line(a: RentalAgreement, i: Item, names: Dict[str, Any], codes: Dict[uuid.UUID, str]) -> Dict[str, Any]:
    unit_id = uuid.UUID(i.line.unit_id) if i.line.unit_id else None
    name = i.line.description if i.line.kind != "BASE" and i.line.description else names.get(i.line.charge_code, (i.line.charge_code,))[0]
    return {"charge_code": i.line.charge_code, "unit_id": unit_id, "source": "SCHEDULE", "amount": i.amount, "quantity": Decimal(1), "unit_price": i.amount, "tax_code_id": uuid.UUID(i.line.tax_code_id) if i.line.tax_code_id else None,
            "period_start": i.period_start, "period_end": i.period_end, "dedupe_key": _key(a.id, i), "prorated": i.prorated, "description": " ".join(x for x in (name, codes.get(unit_id), f"{i.period_start:%d/%m/%Y} - {i.period_end:%d/%m/%Y}") if x)}


async def unbilled_rent(db: AsyncSession, a: RentalAgreement, v: AgreementVersion, end: date) -> List[Dict[str, Any]]:
    """Every scheduled charge up to `end` that was never invoiced; for the final bill."""
    lines = build_lines(v.pricing, await minor_units(db, a.currency))
    for ln in lines:
        if ln.end is None or (v.end_date and ln.end >= v.end_date and end > v.end_date):
            ln.end = end
    lines = [ln for ln in lines if ln.start <= end]
    made = bills(lines, agreement_start=v.start_date, anchor=v.billing_anchor, method=v.proration_method, due_days=await due_days(db, a, v), minor_units=await minor_units(db, a.currency), count=600)
    done, names = await billed_lines(db, [a.id]), await charge_names(db, a.company_id)
    codes = dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.property_id == a.property_id))).tuples().all())
    return [_schedule_line(a, i, names, codes) for b in made for i in b.items if i.amount > 0 and i.period_start <= end and not _covers(done.get((a.id, i.line.unit_id, i.line.charge_code), []), i.period_start, i.period_end)]


def _utility_bill(a: RentalAgreement, v: AgreementVersion, lines: List[Dict[str, Any]], due: date) -> Dict[str, Any]:
    return {"agreement": a, "version": v, "due_date": due, "period": (min(x["period_start"] for x in lines), max(x["period_end"] for x in lines)), "lines": lines, "total": sum((x["amount"] for x in lines), ZERO)}


async def candidates(db: AsyncSession, company_id: uuid.UUID, scope: Any, month: date, only: Optional[Sequence[uuid.UUID]] = None, kind: str = "RENT") -> Dict[str, Any]:
    """What a run for the month would create. Reads only. RENT also carries the utilities, unless the property bills them apart; UTILITY has nothing else."""
    from app.services import utility_service as uts
    from app.services.options import option
    first = month.replace(day=1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    q = (select(RentalAgreement, AgreementVersion).join(AgreementVersion, AgreementVersion.id == RentalAgreement.current_version_id).join(Property, Property.id == RentalAgreement.property_id)
         .where(RentalAgreement.company_id == company_id, scope, RentalAgreement.start_date <= last, RentalAgreement.status.in_(("ACTIVE", "SCHEDULED") if kind == "RENT" else uts.LIVE)).order_by(RentalAgreement.agreement_no))
    if only is not None:
        q = q.where(RentalAgreement.id.in_(list(only)))
    rows = (await db.execute(q)).all()
    done, names = await billed_lines(db, [a.id for a, _ in rows]), await charge_names(db, company_id)
    codes = dict((await db.execute(select(RentableUnit.id, RentableUnit.code))).tuples().all())
    ready, excluded, warnings = [], [], []
    before = (first - timedelta(days=1)).replace(day=1)
    apart = set(await option(db, "separate_utility_invoice"))
    with_utilities = [a for a, _ in rows if kind == "UTILITY" or str(a.property_id) not in apart]
    extra, problems = await uts.waiting(db, with_utilities, first, last, before if kind == "RENT" else first)
    (warnings if kind == "RENT" else excluded).extend(problems)
    for a, v in rows:
        mine = extra.get(a.id, [])
        if kind == "UTILITY":
            if mine:
                ready.append(_utility_bill(a, v, mine, on_day(first.year, first.month, 1)))
            elif not any(x["agreement_id"] == str(a.id) for x in excluded) and a.status == "ACTIVE":
                excluded.append({"agreement_id": str(a.id), "agreement_no": a.agreement_no, "code": "NOTHING_DUE"})
            continue
        try:
            made, hold_over = await bills_of(db, a, v, before, last)
        except Exception as exc:  # one broken schedule must not stop the others
            excluded.append({"agreement_id": str(a.id), "agreement_no": a.agreement_no, "code": "SCHEDULE_ERROR", "message": type(exc).__name__})
            continue
        if hold_over:
            warnings.append({"agreement_id": str(a.id), "agreement_no": a.agreement_no, "code": "HOLD_OVER"})
        elif a.end_date and first <= a.end_date <= last:
            warnings.append({"agreement_id": str(a.id), "agreement_no": a.agreement_no, "code": "AGREEMENT_ENDS"})
        some = False
        for b in made:
            items, already = [], 0
            for i in b.items:
                billed = _covers(done.get((a.id, i.line.unit_id, i.line.charge_code), []), i.period_start, i.period_end)
                if i.period_start < first:
                    if not billed and i.amount > 0:
                        warnings.append({"agreement_id": str(a.id), "agreement_no": a.agreement_no, "code": "EARLIER_PERIOD_UNBILLED", "period_start": str(i.period_start)})
                    continue
                if i.period_start > last or i.amount <= 0:
                    continue
                if billed:
                    already += 1
                    continue
                if i.line.tax_code_id:
                    try:
                        await tax_for(db, company_id, uuid.UUID(i.line.tax_code_id), date.today())
                    except Exception:
                        excluded.append({"agreement_id": str(a.id), "agreement_no": a.agreement_no, "code": "TAX_CODE_INACTIVE", "message": i.line.charge_code})
                        continue
                items.append(i)
            some = some or bool(items) or already > 0
            if already:
                excluded.append({"agreement_id": str(a.id), "agreement_no": a.agreement_no, "code": "ALREADY_INVOICED", "count": already})
            if items:
                lines = [_schedule_line(a, i, names, codes) for i in items]
                ready.append({"agreement": a, "version": v, "due_date": b.due_date, "period": (min(i.period_start for i in items), max(i.period_end for i in items)), "lines": lines, "total": sum((i.amount for i in items), ZERO)})
        if mine:
            some = True
            own = next((x for x in ready if x["agreement"].id == a.id), None)
            if own:
                own["lines"] += mine
                own["total"] += sum((x["amount"] for x in mine), ZERO)
            else:
                ready.append(_utility_bill(a, v, mine, on_day(first.year, first.month, (await due_days(db, a, v))[-1][1])))
        if not some and not any(x["agreement_id"] == str(a.id) for x in excluded):
            excluded.append({"agreement_id": str(a.id), "agreement_no": a.agreement_no, "code": "NOTHING_DUE"})
    return {"ready": ready, "excluded": excluded, "warnings": warnings}


async def create_recurring(db: AsyncSession, cu: Any, c: Dict[str, Any], run_id: Optional[uuid.UUID], issue_now: bool = True) -> Invoice:
    a: RentalAgreement = c["agreement"]
    inv = await draft(db, company_id=a.company_id, property_id=a.property_id, tenant_id=a.primary_tenant_id, agreement_id=a.id, currency=a.currency, due_date=max(c["due_date"], date.today()), grace_days=c["version"].grace_days,
                      lines=c["lines"], period=c["period"], run_id=run_id, user_id=cu.id if cu else None)
    from app.services import utility_service as uts
    await uts.link(db, cu, inv, c["lines"])
    return await issue(db, cu, inv) if issue_now else inv


def _contract_price(x: InvoiceLine) -> Decimal:
    """What was billed in terms of the agreement's price: with the tax when the price includes it."""
    left = x.amount - x.discount - x.credited
    return money(left * x.unit_price / x.amount) if x.amount else left


async def differences(db: AsyncSession, a: RentalAgreement) -> List[Dict[str, Any]]:
    """BR-PRC-004: billed periods whose price changed afterwards. Positive = still to bill, negative = to credit."""
    v = (await db.execute(select(AgreementVersion).where(AgreementVersion.id == a.current_version_id))).scalar_one()
    done = await billed_lines(db, [a.id])
    billed = [x for rows in done.values() for x in rows if x.source == "SCHEDULE"]
    if not billed:
        return []
    since, until = min(x.period_start for x in billed), max(x.period_end for x in billed)
    made, _ = await bills_of(db, a, v, since, until, 400)
    expected: Dict[tuple, Decimal] = {}
    spans: Dict[tuple, Tuple[date, date]] = {}
    for b in made:
        for i in b.items:
            whole = (a.id, i.line.unit_id, i.line.charge_code)
            hit = next((x for x in done.get(whole, []) if x.source == "SCHEDULE" and x.period_start <= i.period_end and x.period_end >= i.period_start), None)
            if hit is None:
                continue
            k = (*whole, b.period_end)
            expected[k] = expected.get(k, ZERO) + i.amount
            s = spans.get(k, (i.period_start, i.period_end))
            spans[k] = (min(s[0], i.period_start), max(s[1], i.period_end))
    out, seen = [], set()
    for k, amount in expected.items():
        s, e = spans[k]
        rows = [x for x in done[k[:3]] if x.period_start <= e and x.period_end >= s]
        seen |= {x.id for x in rows}
        charged = sum((_contract_price(x) for x in rows), ZERO)
        if amount < charged and e == v.end_date and await _terminated(db, a.id):
            continue  # the termination decided about the unused days (D-08)
        if amount != charged:
            line = next(x for x in rows if x.source == "SCHEDULE")
            out.append({"unit_id": k[1], "charge_code": k[2], "period_start": s, "period_end": e, "expected": amount, "billed": charged, "difference": amount - charged, "invoice_line_id": line.id, "invoice_id": line.invoice_id})
    for rows in done.values():  # a charge that the new terms no longer contain
        for x in rows:
            left = _contract_price(x)
            if x.source == "SCHEDULE" and x.id not in seen and left > 0:
                out.append({"unit_id": str(x.unit_id) if x.unit_id else None, "charge_code": x.charge_code, "period_start": x.period_start, "period_end": x.period_end, "expected": ZERO, "billed": left, "difference": -left, "invoice_line_id": x.id, "invoice_id": x.invoice_id})
    return sorted(out, key=lambda x: (x["period_start"], x["charge_code"]))


# ------------------------------------------------------------------------------- late fees (10.11)
def late_fee(rule: Dict[str, Any], base: Decimal, units: int = 2) -> Decimal:
    fee = Decimal(rule["value"]) if rule["method"] == "FIXED" else base * Decimal(rule["value"]) / 100
    return money(min(fee, Decimal(rule["cap"])) if rule.get("cap") else fee, units)


async def propose_late_fees(db: AsyncSession, today: Optional[date] = None) -> int:
    """Drafts for the accountant to review (D-06); one per overdue invoice. A discarded draft does not come back."""
    today, made = today or date.today(), 0
    q = (select(Invoice, AgreementVersion).join(RentalAgreement, RentalAgreement.id == Invoice.agreement_id).join(AgreementVersion, AgreementVersion.id == RentalAgreement.current_version_id)
         .where(Invoice.status.in_(OPEN_INVOICE), Invoice.due_date < today, Invoice.invoice_type.notin_((*NON_POSTING, "LATE_FEE"))))
    for inv, v in (await db.execute(q)).all():
        if not v.late_fee_rule or not overdue(inv, today):
            continue
        key = f"LATE:{inv.id}"
        if (await db.execute(select(InvoiceLine.id).where(InvoiceLine.dedupe_key == key).limit(1))).first():
            continue
        rent = sum((ln.amount - ln.discount - ln.credited + ln.tax_amount for ln in await lines_of(db, inv.id) if category(ln.charge_code) == "RENT"), ZERO)
        base = min(inv.outstanding, rent)
        fee = late_fee(v.late_fee_rule, base, await minor_units(db, inv.currency)) if base > 0 else ZERO
        if fee <= 0:
            continue
        d = await draft(db, company_id=inv.company_id, property_id=inv.property_id, tenant_id=inv.tenant_id, agreement_id=inv.agreement_id, currency=inv.currency, due_date=today, grace_days=0, related_id=inv.id,
                        lines=[{"charge_code": "LATE_FEE", "description": f"Late fee for {inv.invoice_no}, due {inv.due_date:%d/%m/%Y}", "amount": fee, "dedupe_key": key, "source": "MANUAL"}])
        await audit(db, None, "late_fee.proposed", "Invoice", d.id, new={"invoice_no": inv.invoice_no, "overdue": base, "fee": fee})
        made += 1
    await db.commit()
    return made
