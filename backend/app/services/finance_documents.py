"""Printed financial documents in English, Khmer or both (Appendix C): invoice, receipt, credit note, statements."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agreement import AgreementUnit, RentalAgreement
from app.models.billing import CreditNote, CreditNoteLine, DepositDeduction, DepositTransaction, Invoice, InvoiceLine, Payment, PaymentAllocation, Receipt, Refund, SecurityDeposit
from app.models.finance import BankAccount
from app.models.org import Branch, Company
from app.models.property import Property
from app.models.tenant import Tenant
from app.models.unit import RentableUnit
from app.services.agreement_document import _address
from app.services.billing import money
from app.services.charges import charge_names
from app.services.export_service import render_blocks_pdf

W: Dict[str, tuple[str, str]] = {
    "INVOICE": ("INVOICE", "វិក្កយបត្រ"), "DEPOSIT_REQUEST": ("DEPOSIT REQUEST", "សំណើសុំប្រាក់កក់"), "ADVANCE_RENT": ("ADVANCE RENT REQUEST", "សំណើសុំថ្លៃជួលបង់មុន"), "RECEIPT": ("RECEIPT", "បង្កាន់ដៃទទួលប្រាក់"),
    "CREDIT_NOTE": ("CREDIT NOTE", "កំណត់ឥណទាន"), "SETTLEMENT": ("DEPOSIT STATEMENT", "របាយការណ៍ប្រាក់កក់"), "STATEMENT": ("STATEMENT OF ACCOUNT", "របាយការណ៍គណនី"),
    "copy": ("COPY", "ច្បាប់ចម្លង"), "draft": ("DRAFT - NOT ISSUED", "សេចក្តីព្រាង - មិនទាន់ចេញ"), "cancelled": ("CANCELLED", "បានលុបចោល"), "reversed": ("REVERSED", "បានត្រឡប់វិញ"),
    "no": ("Number", "លេខ"), "date": ("Date", "កាលបរិច្ឆេទ"), "due": ("Due date", "ថ្ងៃកំណត់បង់"), "tenant": ("Tenant", "អ្នកជួល"), "agreement": ("Agreement", "កិច្ចសន្យា"), "period": ("Period", "រយៈពេល"), "property": ("Property", "អចលនទ្រព្យ"),
    "unit": ("Unit", "បន្ទប់"), "tax_id": ("Tax ID", "លេខអត្តសញ្ញាណពន្ធ"), "description": ("Description", "បរិយាយ"), "qty": ("Quantity", "ចំនួន"), "price": ("Price", "តម្លៃ"), "amount": ("Amount", "ទឹកប្រាក់"),
    "subtotal": ("Subtotal", "សរុបរង"), "discount": ("Discount", "បញ្ចុះតម្លៃ"), "tax": ("Tax", "ពន្ធ"), "total": ("TOTAL", "សរុប"), "paid": ("Paid", "បានបង់"), "credited": ("Credited", "បានឥណទាន"), "outstanding": ("Outstanding", "នៅជំពាក់"),
    "khr": ("KHR equivalent at {v} (information only)", "សមមូលជារៀល តាមអត្រា {v} (សម្រាប់ជាព័ត៌មាន)"), "pay_to": ("Bank transfer to", "ផ្ទេរប្រាក់ទៅ"), "quote": ("Please give the invoice number as the reference.", "សូមសរសេរលេខវិក្កយបត្រជាលេខយោង។"),
    "method": ("Method", "វិធីបង់"), "reference": ("Reference", "លេខយោង"), "cashier": ("Cashier", "បេឡាករ"), "session": ("Session", "វេន"), "applied": ("Applied to", "ទូទាត់លើ"), "left": ("Still owed", "នៅសល់"), "received": ("TOTAL RECEIVED", "ប្រាក់ទទួលសរុប"),
    "tendered": ("Paid in", "បានបង់ជា"), "rate": ("Exchange rate", "អត្រាប្តូរប្រាក់"), "credit": ("Kept as tenant credit", "ទុកជាឥណទានអ្នកជួល"), "thanks": ("Thank you", "សូមអរគុណ"), "for_invoice": ("For invoice", "សម្រាប់វិក្កយបត្រ"), "reason": ("Reason", "មូលហេតុ"),
    "type": ("Type", "ប្រភេទ"), "balance": ("Balance", "សមតុល្យ"), "deductions": ("Deductions", "ការកាត់ប្រាក់"), "approved": ("Approved", "បានអនុម័ត"), "evidence": ("Evidence", "ភស្តុតាង"), "movements": ("Movements", "ចលនា"), "refunds": ("Refunds", "ការសងប្រាក់វិញ"),
    "status": ("Status", "ស្ថានភាព"), "held": ("Deposit held", "ប្រាក់កក់ដែលកាន់កាប់"), "document": ("Document", "ឯកសារ"), "charge": ("Charge", "បន្ទុក"), "payment": ("Payment", "ការទូទាត់"), "opening": ("Balance brought forward", "សមតុល្យយកមក"),
    "closing": ("Amount owed", "ចំនួននៅជំពាក់"), "landlord": ("For the landlord", "តំណាងម្ចាស់"), "tenant_sign": ("Tenant", "អ្នកជួល"), "refund_due": ("Refund due", "ប្រាក់ត្រូវសងវិញ"), "currency": ("Currency", "រូបិយប័ណ្ណ"),
}
VALUES: Dict[str, tuple[str, str]] = {
    "CASH": ("Cash", "សាច់ប្រាក់"), "BANK_TRANSFER": ("Bank transfer", "ផ្ទេរតាមធនាគារ"), "CARD": ("Card", "កាត"), "E_PAYMENT": ("E-payment", "ការទូទាត់អេឡិចត្រូនិក"), "OTHER": ("Other", "ផ្សេងៗ"),
    "RECEIPT": ("Received", "ទទួល"), "TOP_UP": ("Top-up", "បន្ថែម"), "TRANSFER_IN": ("Transferred in", "ផ្ទេរចូល"), "TRANSFER_OUT": ("Transferred out", "ផ្ទេរចេញ"), "DEDUCTION_APPLIED": ("Deduction", "ការកាត់"), "REFUND": ("Refund", "សងវិញ"), "FORFEIT": ("Forfeited", "រឹបអូស"), "ADJUSTMENT": ("Correction", "កែតម្រូវ"),
    "UNPAID_INVOICE": ("Unpaid invoice", "វិក្កយបត្រមិនទាន់បង់"), "DAMAGE": ("Damage", "ការខូចខាត"), "CLEANING": ("Cleaning", "សម្អាត"), "TERMINATION_FEE": ("Termination fee", "ថ្លៃបញ្ចប់"),
    "PENDING": ("Waiting", "កំពុងរង់ចាំ"), "APPROVED": ("Approved", "បានអនុម័ត"), "PAID": ("Paid", "បានបង់"), "REJECTED": ("Rejected", "បានបដិសេធ"), "APPLIED": ("Applied", "បានកាត់"), "DISPUTED": ("Disputed", "មានជម្លោះ"),
    "INVOICE": ("Invoice", "វិក្កយបត្រ"), "CREDIT_NOTE": ("Credit note", "កំណត់ឥណទាន"), "WRITE_OFF": ("Write-off", "លុបបំណុល"), "PAYMENT": ("Payment", "ការទូទាត់"), "CREDIT": ("Tenant credit", "ឥណទាន"), "ADVANCE": ("Advance rent", "ថ្លៃជួលបង់មុន"), "DEPOSIT": ("Deposit applied", "កាត់ពីប្រាក់កក់"), "REVERSAL": ("Reversal", "ការត្រឡប់"),
}


def day(d: Optional[date]) -> str:
    return f"{d:%d/%m/%Y}" if d else ""


class Words:
    def __init__(self, language: str):
        self.langs = ["KM", "EN"] if language == "BILINGUAL" else [language]

    def both(self, fn: Callable[[str], Any], sep: str = " / ") -> str:
        return sep.join(dict.fromkeys(str(fn(x)) for x in self.langs if fn(x)))

    def __call__(self, key: str, **kw: Any) -> str:
        return self.both(lambda x: W[key][x == "KM"].format(**kw))

    def value(self, key: str) -> str:
        return self.both(lambda x: VALUES.get(key, (key.replace("_", " ").capitalize(),) * 2)[x == "KM"])

    def name(self, obj: Any, field: str = "name") -> str:
        return self.both(lambda x: getattr(obj, f"{field}_{x.lower()}") or getattr(obj, f"{field}_en")) if obj else ""


def amt(v: Any, currency: str) -> str:
    return f"{Decimal(v):,.0f}" if currency == "KHR" else f"{Decimal(v):,.2f}"


async def _head(db: AsyncSession, w: Words, company_id: uuid.UUID, property_id: uuid.UUID, title: str) -> tuple[List[tuple], Company, Property]:
    company, prop = await db.get(Company, company_id), await db.get(Property, property_id)
    branch = await db.get(Branch, prop.branch_id)
    lines = [w.name(company, "legal_name"), w.both(lambda x: _address(branch.address or company.address, x), "\n"), "  ".join(x for x in (branch.phone or company.phone, company.email) if x)]
    if company.tax_identifier:
        lines.append(f"{w('tax_id')}: {company.tax_identifier}")
    return [("text", "\n".join(x for x in lines if x)), ("title", title)], company, prop


def _facts(rows: List[tuple[str, Any]]) -> tuple:
    return ("facts", [(k, str(v)) for k, v in rows if v])


async def invoice_pdf(db: AsyncSession, inv: Invoice, language: str) -> bytes:
    w, c = Words(language), inv.currency
    blocks, company, prop = await _head(db, w, inv.company_id, inv.property_id, w(inv.invoice_type if inv.invoice_type in W else "INVOICE"))
    tenant = await db.get(Tenant, inv.tenant_id)
    a = await db.get(RentalAgreement, inv.agreement_id) if inv.agreement_id else None
    units = (await db.execute(select(RentableUnit.code).join(AgreementUnit, AgreementUnit.unit_id == RentableUnit.id).where(AgreementUnit.agreement_id == a.id).order_by(RentableUnit.code))).scalars().all() if a else []
    names = await charge_names(db, inv.company_id)
    codes = dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.property_id == inv.property_id))).tuples().all())
    blocks.append(_facts([(w("no"), inv.invoice_no), (w("date"), day(inv.issue_date)), (w("due"), day(inv.due_date)), (w("tenant"), f"{w.name(tenant)} ({tenant.tenant_code})"), (w("agreement"), a.agreement_no if a else None),
                          (w("period"), f"{day(inv.period_start)} - {day(inv.period_end)}" if inv.period_start else None), (w("property"), w.name(prop)), (w("unit"), ", ".join(units))]))
    rows = []
    for ln in (await db.execute(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id).order_by(InvoiceLine.line_no))).scalars():
        name = names.get(ln.charge_code, (ln.charge_code, ln.charge_code))
        text = ln.description
        if ln.source == "SCHEDULE" and ln.description.startswith(name[0]):
            text = " ".join(x for x in (w.both(lambda x: name[x == "KM"]), codes.get(ln.unit_id), f"{day(ln.period_start)} - {day(ln.period_end)}") if x)
        elif "KM" in w.langs and name[1] and ln.charge_code != "OTHER":
            text = name[1] if ln.description == name[0] else f"{name[1]}: {ln.description}"
        rows.append([text, f"{ln.quantity.normalize():f}", f"{ln.unit_price:,.4f}".rstrip("0").rstrip(".") if ln.unit_price % Decimal("0.01") else amt(ln.unit_price, c), amt(ln.amount, c)])
    blocks.append(("table", [w("description"), w("qty"), w("price"), w("amount")], rows, {"widths": (54, 12, 16, 18), "right": (1, 2, 3)}))
    totals = [(w("subtotal"), amt(inv.subtotal, c))] + ([(w("discount"), "-" + amt(inv.discount, c))] if inv.discount else []) + ([(w("tax"), amt(inv.tax_total, c))] if inv.tax_total else [])
    totals += [(f"{w('total')} ({c})", amt(inv.total, c))] + ([(w("paid"), amt(inv.settled, c))] if inv.settled else []) + ([(w("credited"), amt(inv.credited, c))] if inv.credited else []) + ([(w("outstanding"), amt(inv.outstanding, c))] if inv.status not in ("DRAFT", "CANCELLED") else [])
    if inv.khr_rate and c != "KHR":
        totals.append((w("khr", v=f"{inv.khr_rate.normalize():,f}"), amt(money(inv.outstanding * inv.khr_rate, 0), "KHR")))
    blocks.append(("totals", totals))
    banks = (await db.execute(select(BankAccount).where(BankAccount.company_id == company.id, BankAccount.is_active.is_(True), BankAccount.show_on_invoice.is_(True)).order_by(BankAccount.name))).scalars().all()
    if banks:
        blocks.append(("text", f"{w('pay_to')}: " + "; ".join(f"{b.bank_name} {b.account_number} ({b.currency}{', ' + b.account_holder if b.account_holder else ''})" for b in banks)))
    blocks.append(("text", w("quote")))
    if inv.notes:
        blocks.append(("text", inv.notes))
    mark = w("draft") if inv.status == "DRAFT" else w("cancelled") if inv.status == "CANCELLED" else w("copy") if inv.print_count else ""
    return render_blocks_pdf(blocks, inv.invoice_no or "", mark)


async def receipt_pdf(db: AsyncSession, r: Receipt, p: Payment, language: str, size: str) -> bytes:
    """Prints what was true when the money came in, so a copy shows the same as the original."""
    w, s, c = Words(language), r.snapshot, p.currency
    blocks, _, _ = await _head(db, w, p.company_id, p.property_id, w("RECEIPT"))
    tenant = await db.get(Tenant, p.tenant_id) if p.tenant_id else None
    who = f"{w.both(lambda x: s.get('tenant_' + x.lower()) or s.get('tenant_en'))} ({s['tenant_code']})" if s.get("tenant_code") else f"{w.name(tenant)} ({tenant.tenant_code})" if tenant else "-"
    blocks.append(_facts([(w("no"), r.receipt_no), (w("date"), day(p.payment_date)), (w("tenant"), who), (w("method"), w.value(p.method)), (w("reference"), p.reference), (w("cashier"), s.get("cashier")), (w("session"), s.get("session_no")),
                          (w("tendered"), f"{amt(p.tendered_amount, p.tendered_currency)} {p.tendered_currency}" if p.tendered_currency != c else None), (w("rate"), f"{p.exchange_rate.normalize():,f} - {p.rate_source}" if p.exchange_rate else None)]))
    if s["lines"]:
        blocks.append(("table", [w("applied"), w("amount"), w("left")], [[x["invoice_no"], amt(x["amount"], c), amt(x["outstanding"], c)] for x in s["lines"]], {"widths": (46, 27, 27), "right": (1, 2)}))
    totals = [(w("credit"), amt(s["credit"], c))] if Decimal(s["credit"]) else []
    blocks += [("totals", [*totals, (f"{w('received')} ({c})", amt(p.amount, c))]), ("text", w("thanks"))]
    return render_blocks_pdf(blocks, "", w("reversed") if p.status == "REVERSED" else w("copy") if r.print_count else "", size)


async def credit_note_pdf(db: AsyncSession, cn: CreditNote, language: str) -> bytes:
    w, c = Words(language), cn.currency
    blocks, _, _ = await _head(db, w, cn.company_id, cn.property_id, w("CREDIT_NOTE"))
    tenant, inv = await db.get(Tenant, cn.tenant_id), await db.get(Invoice, cn.invoice_id)
    blocks.append(_facts([(w("no"), cn.credit_note_no), (w("date"), day(cn.issue_date)), (w("for_invoice"), inv.invoice_no), (w("tenant"), f"{w.name(tenant)} ({tenant.tenant_code})"), (w("reason"), cn.reason)]))
    q = select(CreditNoteLine, InvoiceLine.description).join(InvoiceLine, InvoiceLine.id == CreditNoteLine.invoice_line_id).where(CreditNoteLine.credit_note_id == cn.id).order_by(InvoiceLine.line_no)
    blocks.append(("table", [w("description"), w("amount")], [[text, amt(x.amount, c)] for x, text in (await db.execute(q)).all()], {"widths": (78, 22), "right": (1,)}))
    blocks.append(("totals", ([(w("tax"), amt(cn.tax_total, c))] if cn.tax_total else []) + [(f"{w('total')} ({c})", amt(cn.total, c))] + ([(w("credit"), amt(cn.to_tenant_credit, c))] if cn.to_tenant_credit else [])))
    return render_blocks_pdf(blocks, cn.credit_note_no or "", "")


async def settlement_pdf(db: AsyncSession, d: SecurityDeposit, language: str) -> bytes:
    """11.4: what was held, what was taken and why, and what goes back."""
    w, c = Words(language), d.currency
    blocks, _, prop = await _head(db, w, d.company_id, d.property_id, w("SETTLEMENT"))
    tenant, a = await db.get(Tenant, d.tenant_id), await db.get(RentalAgreement, d.agreement_id)
    units = (await db.execute(select(RentableUnit.code).join(AgreementUnit, AgreementUnit.unit_id == RentableUnit.id).where(AgreementUnit.agreement_id == a.id).order_by(RentableUnit.code))).scalars().all()
    blocks.append(_facts([(w("tenant"), f"{w.name(tenant)} ({tenant.tenant_code})"), (w("agreement"), a.agreement_no), (w("property"), w.name(prop)), (w("unit"), ", ".join(units)), (w("period"), f"{day(a.start_date)} - {day(a.end_date)}"), (w("date"), day(date.today())), (w("currency"), c)]))
    numbers = dict((await db.execute(select(Invoice.id, Invoice.invoice_no).where(Invoice.agreement_id == a.id))).tuples().all())
    left, taken_in, rows = Decimal("0"), Decimal("0"), []
    for t in (await db.execute(select(DepositTransaction).where(DepositTransaction.deposit_id == d.id).order_by(DepositTransaction.created_at))).scalars():
        left, taken_in = left + t.amount, taken_in + max(t.amount, Decimal("0"))
        rows.append([day(t.txn_date), w.value(t.txn_type), numbers.get(t.invoice_id) or t.note or "", amt(t.amount, c), amt(left, c)])
    blocks += [("heading", w("movements")), ("table", [w("date"), w("type"), w("reference"), w("amount"), w("balance")], rows, {"widths": (15, 25, 28, 16, 16), "right": (3, 4)})]
    deductions = (await db.execute(select(DepositDeduction).where(DepositDeduction.deposit_id == d.id).order_by(DepositDeduction.created_at))).scalars().all()
    if deductions:
        blocks += [("heading", w("deductions")), ("table", [w("type"), w("reason"), w("evidence"), w("status"), w("amount"), w("approved")],
                                                 [[w.value(x.category), x.reason, x.evidence or numbers.get(x.invoice_id) or "", w.value(x.status), amt(x.proposed_amount, c), amt(x.approved_amount or 0, c)] for x in deductions], {"widths": (17, 28, 19, 14, 11, 11), "right": (4, 5)})]
    refunds = (await db.execute(select(Refund).where(Refund.deposit_id == d.id, Refund.status != "REJECTED").order_by(Refund.created_at))).scalars().all()
    if refunds:
        blocks += [("heading", w("refunds")), ("table", [w("no"), w("status"), w("date"), w("method"), w("reference"), w("amount")], [[r.refund_no, w.value(r.status), day(r.paid_on), w.value(r.method) if r.method else "", r.reference or "", amt(r.amount, c)] for r in refunds], {"right": (5,)})]
    blocks += [("totals", [(f"{w('held')} ({c})", amt(taken_in, c)),
                           (f"{w('deductions')} ({c})", amt(sum((x.applied_amount for x in deductions), Decimal("0")), c)), (f"{w('refund_due')} ({c})", amt(d.balance, c))]), ("signatures", [w("landlord"), w("tenant_sign")])]
    return render_blocks_pdf(blocks, a.agreement_no or "", "")


async def final_statement_pdf(db: AsyncSession, a: RentalAgreement, s: Dict[str, Any], language: str) -> bytes:
    """The end of a tenancy on one page: what is owed, what is held, and who pays whom (WF-15)."""
    w, c = Words(language), a.currency
    two = lambda en, km: w.both(lambda x: km if x == "KM" else en)  # noqa: E731
    blocks, _, prop = await _head(db, w, a.company_id, a.property_id, two("Final settlement", "ការទូទាត់ចុងក្រោយ"))
    tenant = await db.get(Tenant, a.primary_tenant_id)
    units = (await db.execute(select(RentableUnit.code).join(AgreementUnit, AgreementUnit.unit_id == RentableUnit.id).where(AgreementUnit.agreement_id == a.id).order_by(RentableUnit.code))).scalars().all()
    blocks.append(_facts([(w("tenant"), f"{w.name(tenant)} ({tenant.tenant_code})"), (w("agreement"), a.agreement_no), (w("property"), w.name(prop)), (w("unit"), ", ".join(units)), (w("period"), f"{day(a.start_date)} - {day(a.end_date)}"), (w("date"), day(date.today())), (w("currency"), c)]))
    rows = [[i["invoice_no"], amt(i["outstanding"], c)] for i in s["invoices"] if i["invoice_type"] not in ("DEPOSIT_REQUEST", "ADVANCE_RENT")]
    rows += [[x["notes"] or two("Draft invoice", "វិក្កយបត្រព្រាង"), amt(x["total"], c)] for x in s["drafts"]] + [[x["description"], amt(x["amount"], c)] for x in s["unbilled"]]
    if rows:
        blocks += [("heading", two("Owed by the tenant", "អ្នកជួលជំពាក់")), ("table", [w("reference"), w("amount")], rows, {"widths": (75, 25), "right": (1,)})]
    held = [(two("Security deposit held", "ប្រាក់កក់ដែលកាន់កាប់"), s["deposit_held"]), (two("Unused advance rent", "ថ្លៃជួលបង់មុនដែលនៅសល់"), s["advance_balance"]), (two("Credit notes in approval", "កំណត់ឥណទានកំពុងអនុម័ត"), s["pending_credits"])]
    owed = Decimal(s["outstanding"]) + Decimal(s["drafts_total"]) + Decimal(s["unbilled_total"])
    blocks += [("totals", [(f"{two('Owed', 'ជំពាក់')} ({c})", amt(owed, c)), *((f"{k} ({c})", amt(v, c)) for k, v in held if Decimal(v)),
                           (f"{two('To refund', 'ត្រូវសងវិញ')} ({c})", amt(s["to_refund"], c)) if Decimal(s["to_refund"]) or not Decimal(s["to_pay"]) else (f"{two('To pay', 'ត្រូវបង់')} ({c})", amt(s["to_pay"], c))]), ("signatures", [w("landlord"), w("tenant_sign")])]
    return render_blocks_pdf(blocks, a.agreement_no or "", "")


# ------------------------------------------------------------------------------- statement of account (FR-BILL-013)
async def statement(db: AsyncSession, tenant: Tenant, scope: Any, currency: str, since: Optional[date], until: Optional[date]) -> Dict[str, Any]:
    """Charges and payments in date order. Requests for deposits and advance rent are not debts, so they are not listed."""
    until = until or date.today()
    mine = [Invoice.tenant_id == tenant.id, Invoice.currency == currency, Invoice.property_id.in_(select(Property.id).where(scope)), Invoice.invoice_type.notin_(("DEPOSIT_REQUEST", "ADVANCE_RENT"))]
    rows: List[Dict[str, Any]] = []

    def add(on: date, at: Any, document: Optional[str], kind: str, text: str, value: Decimal) -> None:
        rows.append({"date": on, "at": at, "document": document or "", "kind": kind, "text": text, "debit": value if value > 0 else Decimal("0"), "credit": -value if value < 0 else Decimal("0")})

    for i in (await db.execute(select(Invoice).where(*mine, Invoice.invoice_no.is_not(None)))).scalars():
        add(i.issue_date, i.issued_at, i.invoice_no, "INVOICE", f"{day(i.period_start)} - {day(i.period_end)}" if i.period_start else "", i.total)
        if i.status == "CANCELLED":
            add(i.cancelled_at.date(), i.cancelled_at, i.invoice_no, "REVERSAL", i.cancel_reason or "", -i.total)
    for x, p, no in (await db.execute(select(PaymentAllocation, Payment, Invoice.invoice_no).join(Invoice, Invoice.id == PaymentAllocation.invoice_id).outerjoin(Payment, Payment.id == PaymentAllocation.payment_id).where(*mine))).all():
        add(x.allocated_on, x.created_at, p.payment_no if p else no, x.source if x.amount > 0 else "REVERSAL", no, -x.amount)
    for n, no in (await db.execute(select(CreditNote, Invoice.invoice_no).join(Invoice, Invoice.id == CreditNote.invoice_id).where(*mine, CreditNote.status == "ISSUED", CreditNote.applied_to_invoice > 0))).all():
        add(n.issue_date, n.created_at, n.credit_note_no, "WRITE_OFF" if n.kind == "WRITE_OFF" else "CREDIT_NOTE", no, -n.applied_to_invoice)
    rows.sort(key=lambda r: (r["date"], str(r["at"])))
    opening = sum((r["debit"] - r["credit"] for r in rows if since and r["date"] < since), Decimal("0"))
    balance, out = opening, []
    for r in rows:
        if (since and r["date"] < since) or r["date"] > until:
            continue
        balance += r["debit"] - r["credit"]
        out.append({**{k: v for k, v in r.items() if k != "at"}, "id": str(len(out)), "balance": balance})
    return {"currency": currency, "date_from": since, "date_to": until, "opening": opening, "closing": balance, "rows": out}


async def statement_pdf(db: AsyncSession, tenant: Tenant, data: Dict[str, Any], language: str) -> bytes:
    w, c = Words(language), data["currency"]
    company = await db.get(Company, tenant.company_id)
    blocks: List[tuple] = [("text", w.name(company, "legal_name")), ("title", w("STATEMENT")), _facts([(w("tenant"), f"{w.name(tenant)} ({tenant.tenant_code})"), (w("period"), f"{day(data['date_from'])} - {day(data['date_to'])}"), (w("currency"), c)])]
    rows = [["", w("opening"), "", "", "", amt(data["opening"], c)]] + [[day(r["date"]), w.value(r["kind"]), " ".join(dict.fromkeys(x for x in (r["document"], r["text"]) if x)), amt(r["debit"], c) if r["debit"] else "", amt(r["credit"], c) if r["credit"] else "", amt(r["balance"], c)] for r in data["rows"]]
    blocks += [("table", [w("date"), w("type"), w("document"), w("charge"), w("payment"), w("balance")], rows, {"widths": (13, 18, 33, 12, 12, 12), "right": (3, 4, 5)}), ("totals", [(f"{w('closing')} ({c})", amt(data["closing"], c))])]
    return render_blocks_pdf(blocks, tenant.tenant_code, "")
