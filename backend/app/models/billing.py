"""Invoices, payments, tenant credits and deposits (SRS modules BILL, PAY, DEP; sections 10 and 11)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import DDL, Boolean, CheckConstraint, Date, DateTime, Index, Integer, Numeric, String, Text, UniqueConstraint, event, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin
from app.models.finance import protect
from app.models.org import _fk

NON_POSTING = ("DEPOSIT_REQUEST", "ADVANCE_RENT")  # requests for money that is a liability, not income (13.2)
OPEN_INVOICE = ("ISSUED", "PARTIALLY_PAID")


def _money(default: Any = Decimal("0"), nullable: bool = False):
    return mapped_column(Numeric(18, 2), default=default, nullable=nullable)


def _where(sql: str) -> dict[str, Any]:
    return {"postgresql_where": text(sql), "sqlite_where": text(sql)}


class BillingRun(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "billing_runs"

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[Optional[uuid.UUID]] = _fk("properties.id", nullable=True)  # None = every property in the user's scope
    kind: Mapped[str] = mapped_column(String(10), default="RENT", nullable=False)  # RENT UTILITY
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="PREVIEW", nullable=False)  # PREVIEW COMMITTED PARTIAL
    invoice_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    totals: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    committed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class Invoice(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("company_id", "invoice_no", name="uq_invoice_no"),
        CheckConstraint("outstanding >= 0", name="ck_invoice_outstanding"),
        CheckConstraint("ROUND(total, 2) = ROUND(subtotal - discount + tax_total, 2)", name="ck_invoice_total"),
        CheckConstraint("issue_date IS NULL OR due_date >= issue_date", name="ck_invoice_due"),
    )

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id")
    agreement_id: Mapped[Optional[uuid.UUID]] = _fk("rental_agreements.id", nullable=True)
    billing_run_id: Mapped[Optional[uuid.UUID]] = _fk("billing_runs.id", nullable=True)
    invoice_no: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)  # assigned at issue
    invoice_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(15), default="DRAFT", nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    issue_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    due_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    grace_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    period_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    period_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    subtotal: Mapped[Decimal] = _money()
    discount: Mapped[Decimal] = _money()
    tax_total: Mapped[Decimal] = _money()
    total: Mapped[Decimal] = _money()
    settled: Mapped[Decimal] = _money()  # payments, credits, advance rent and deposit applied
    credited: Mapped[Decimal] = _money()  # credit notes that reduced this invoice
    written_off: Mapped[Decimal] = _money()
    outstanding: Mapped[Decimal] = _money()
    khr_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 6), nullable=True)  # for the information line on the invoice
    related_invoice_id: Mapped[Optional[uuid.UUID]] = _fk("invoices.id", nullable=True)  # late fee or adjustment of
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    issued_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    issued_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    print_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reminder_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class InvoiceLine(Base, UUIDMixin):
    __tablename__ = "invoice_lines"
    __table_args__ = (
        UniqueConstraint("invoice_id", "line_no", name="uq_invoice_line"),
        # BR-BILL-001: the same charge of the same period, or the same meter reading, is billed once.
        Index("uq_invoice_line_once", "dedupe_key", unique=True, **_where("dedupe_key IS NOT NULL AND NOT is_cancelled")),
        CheckConstraint("credited >= 0 AND ROUND(credited, 2) <= ROUND(amount - discount, 2)", name="ck_line_credited"),
    )

    invoice_id: Mapped[uuid.UUID] = _fk("invoices.id")
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # SCHEDULE UTILITY MANUAL ADJUSTMENT
    charge_code: Mapped[str] = mapped_column(String(30), nullable=False)
    agreement_id: Mapped[Optional[uuid.UUID]] = _fk("rental_agreements.id", nullable=True)
    unit_id: Mapped[Optional[uuid.UUID]] = _fk("rentable_units.id", nullable=True)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("1"), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    amount: Mapped[Decimal] = _money()  # without tax
    discount: Mapped[Decimal] = _money()
    tax_code_id: Mapped[Optional[uuid.UUID]] = _fk("tax_codes.id", nullable=True)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(9, 6), default=Decimal("0"), nullable=False)
    tax_amount: Mapped[Decimal] = _money()
    period_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    period_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    credited: Mapped[Decimal] = _money()  # by credit notes, without tax
    recognise_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)  # billed before its period (D-17)
    recognised: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    dedupe_key: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    is_cancelled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class CreditNote(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "credit_notes"
    __table_args__ = (UniqueConstraint("company_id", "credit_note_no", name="uq_credit_note_no"), CheckConstraint("total > 0", name="ck_credit_total"))

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    invoice_id: Mapped[uuid.UUID] = _fk("invoices.id")
    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id")
    credit_note_no: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False)  # PENDING ISSUED REJECTED
    kind: Mapped[str] = mapped_column(String(10), default="CREDIT", nullable=False)  # CREDIT WRITE_OFF
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    total: Mapped[Decimal] = _money()
    tax_total: Mapped[Decimal] = _money()
    applied_to_invoice: Mapped[Decimal] = _money()
    to_tenant_credit: Mapped[Decimal] = _money()
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    issue_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


class CreditNoteLine(Base, UUIDMixin):
    __tablename__ = "credit_note_lines"

    credit_note_id: Mapped[uuid.UUID] = _fk("credit_notes.id")
    invoice_line_id: Mapped[uuid.UUID] = _fk("invoice_lines.id")
    amount: Mapped[Decimal] = _money()  # without tax
    tax_amount: Mapped[Decimal] = _money()


# ------------------------------------------------------------------------------- payments
class CashierSession(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "cashier_sessions"
    __table_args__ = (Index("uq_open_session", "cashier_id", unique=True, **_where("status = 'OPEN'")),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    branch_id: Mapped[uuid.UUID] = _fk("branches.id")
    cashier_id: Mapped[uuid.UUID] = _fk("users.id")
    session_no: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="OPEN", nullable=False)  # OPEN CLOSED REVIEWED
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    opening_float: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)  # {"USD": "50.00", "KHR": "0"}
    expected: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    counted: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    variance: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    review_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class Payment(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("company_id", "payment_no", name="uq_payment_no"),
        UniqueConstraint("company_id", "idempotency_key", name="uq_payment_key"),
        CheckConstraint("amount > 0 AND tendered_amount > 0", name="ck_payment_amount"),
        CheckConstraint("method <> 'CASH' OR cashier_session_id IS NOT NULL", name="ck_cash_session"),
        CheckConstraint("method = 'CASH' OR (reference IS NOT NULL AND reference <> '')", name="ck_payment_reference"),
        Index("ix_payment_reference", "company_id", "method", "reference"),
    )

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    tenant_id: Mapped[Optional[uuid.UUID]] = _fk("tenants.id", nullable=True)  # None = sender not known yet
    payment_no: Mapped[str] = mapped_column(String(40), nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    method: Mapped[str] = mapped_column(String(15), nullable=False)
    bank_account_id: Mapped[Optional[uuid.UUID]] = _fk("bank_accounts.id", nullable=True)
    reference: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    tendered_amount: Mapped[Decimal] = _money()
    tendered_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)  # of the invoices it settles
    amount: Mapped[Decimal] = _money()
    exchange_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 6), nullable=True)
    rate_source: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    rounding_difference: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="COMPLETED", nullable=False, index=True)  # PENDING COMPLETED REVERSED
    unidentified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cashier_session_id: Mapped[Optional[uuid.UUID]] = _fk("cashier_sessions.id", nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(80), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reversed_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    reversal_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class PaymentAllocation(Base, UUIDMixin, TimestampMixin):
    """What settled an invoice. Rows are never changed: an undo is a second row with the opposite sign."""

    __tablename__ = "payment_allocations"
    __table_args__ = (CheckConstraint("amount <> 0", name="ck_allocation_amount"),)

    invoice_id: Mapped[uuid.UUID] = _fk("invoices.id")
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # PAYMENT CREDIT ADVANCE DEPOSIT
    payment_id: Mapped[Optional[uuid.UUID]] = _fk("payments.id", nullable=True)
    credit_id: Mapped[Optional[uuid.UUID]] = _fk("tenant_credits.id", nullable=True)
    advance_id: Mapped[Optional[uuid.UUID]] = _fk("advance_rent_balances.id", nullable=True)
    deposit_id: Mapped[Optional[uuid.UUID]] = _fk("security_deposits.id", nullable=True)
    amount: Mapped[Decimal] = _money()
    allocated_on: Mapped[date] = mapped_column(Date, nullable=False)


class Receipt(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "receipts"
    __table_args__ = (UniqueConstraint("company_id", "receipt_no", name="uq_receipt_no"), UniqueConstraint("payment_id", name="uq_receipt_payment"))

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    payment_id: Mapped[uuid.UUID] = _fk("payments.id")
    receipt_no: Mapped[str] = mapped_column(String(40), nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)  # what was printed first; later moves do not change it
    print_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TenantCredit(Base, UUIDMixin, TimestampMixin):
    """Money that belongs to the tenant and is not applied yet."""

    __tablename__ = "tenant_credits"
    __table_args__ = (CheckConstraint("remaining >= 0 AND remaining <= amount", name="ck_credit_remaining"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    tenant_id: Mapped[Optional[uuid.UUID]] = _fk("tenants.id", nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    source: Mapped[str] = mapped_column(String(12), nullable=False)  # PAYMENT CREDIT_NOTE UNIDENTIFIED DEPOSIT
    payment_id: Mapped[Optional[uuid.UUID]] = _fk("payments.id", nullable=True)
    credit_note_id: Mapped[Optional[uuid.UUID]] = _fk("credit_notes.id", nullable=True)
    amount: Mapped[Decimal] = _money()
    remaining: Mapped[Decimal] = _money()


class Refund(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "refunds"
    __table_args__ = (UniqueConstraint("company_id", "refund_no", name="uq_refund_no"), CheckConstraint("amount > 0", name="ck_refund_amount"))

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id")
    refund_no: Mapped[str] = mapped_column(String(40), nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # CREDIT DEPOSIT ADVANCE
    credit_id: Mapped[Optional[uuid.UUID]] = _fk("tenant_credits.id", nullable=True)
    deposit_id: Mapped[Optional[uuid.UUID]] = _fk("security_deposits.id", nullable=True)
    advance_id: Mapped[Optional[uuid.UUID]] = _fk("advance_rent_balances.id", nullable=True)
    amount: Mapped[Decimal] = _money()
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False, index=True)  # PENDING APPROVED PAID REJECTED
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    method: Mapped[Optional[str]] = mapped_column(String(15), nullable=True)
    bank_account_id: Mapped[Optional[uuid.UUID]] = _fk("bank_accounts.id", nullable=True)
    reference: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    cashier_session_id: Mapped[Optional[uuid.UUID]] = _fk("cashier_sessions.id", nullable=True)
    paid_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


# ------------------------------------------------------------------------------- deposits and advance rent
class SecurityDeposit(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "security_deposits"
    __table_args__ = (UniqueConstraint("agreement_id", "currency", name="uq_deposit_agreement"), CheckConstraint("balance >= 0", name="ck_deposit_balance"))

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id")
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    required: Mapped[Decimal] = _money()
    balance: Mapped[Decimal] = _money()
    status: Mapped[str] = mapped_column(String(15), default="REQUIRED", nullable=False, index=True)
    settled_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


class DepositTransaction(Base, UUIDMixin, TimestampMixin):
    """BR-DEP-002: append-only; the balance is the sum of the rows."""

    __tablename__ = "deposit_transactions"
    __table_args__ = (
        CheckConstraint("(txn_type IN ('RECEIPT', 'TOP_UP', 'TRANSFER_IN') AND amount > 0) OR (txn_type IN ('TRANSFER_OUT', 'DEDUCTION_APPLIED', 'REFUND', 'FORFEIT') AND amount < 0) OR (txn_type = 'ADJUSTMENT' AND amount <> 0)", name="ck_deposit_sign"),
        CheckConstraint("txn_type NOT IN ('DEDUCTION_APPLIED', 'REFUND', 'FORFEIT', 'ADJUSTMENT') OR approval_request_id IS NOT NULL", name="ck_deposit_approval"),
    )

    deposit_id: Mapped[uuid.UUID] = _fk("security_deposits.id")
    txn_type: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = _money()
    txn_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_id: Mapped[Optional[uuid.UUID]] = _fk("payments.id", nullable=True)
    invoice_id: Mapped[Optional[uuid.UUID]] = _fk("invoices.id", nullable=True)
    refund_id: Mapped[Optional[uuid.UUID]] = _fk("refunds.id", nullable=True)
    deduction_id: Mapped[Optional[uuid.UUID]] = _fk("deposit_deductions.id", nullable=True)
    other_deposit_id: Mapped[Optional[uuid.UUID]] = _fk("security_deposits.id", nullable=True)
    approval_request_id: Mapped[Optional[uuid.UUID]] = _fk("approval_requests.id", nullable=True)
    note: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)


class DepositDeduction(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "deposit_deductions"
    __table_args__ = (CheckConstraint("proposed_amount > 0 AND (approved_amount IS NULL OR approved_amount <= proposed_amount)", name="ck_deduction_amount"),)

    deposit_id: Mapped[uuid.UUID] = _fk("security_deposits.id")
    category: Mapped[str] = mapped_column(String(20), nullable=False)  # UNPAID_INVOICE DAMAGE CLEANING TERMINATION_FEE OTHER
    proposed_amount: Mapped[Decimal] = _money()
    approved_amount: Mapped[Optional[Decimal]] = _money(None, True)
    applied_amount: Mapped[Decimal] = _money()  # taken from the deposit; the rest stays on the invoice
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    invoice_id: Mapped[Optional[uuid.UUID]] = _fk("invoices.id", nullable=True)  # the unpaid invoice, or the one made for the charge
    inspection_id: Mapped[Optional[uuid.UUID]] = _fk("inspections.id", nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False)  # PENDING APPLIED REJECTED DISPUTED
    decision_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approval_request_id: Mapped[Optional[uuid.UUID]] = _fk("approval_requests.id", nullable=True)


class AdvanceRent(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "advance_rent_balances"
    __table_args__ = (
        UniqueConstraint("agreement_id", "currency", name="uq_advance_agreement"),
        CheckConstraint("balance >= 0 AND ROUND(balance, 2) = ROUND(received - applied - refunded, 2)", name="ck_advance_balance"),
    )

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id")
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    received: Mapped[Decimal] = _money()
    applied: Mapped[Decimal] = _money()
    refunded: Mapped[Decimal] = _money()
    balance: Mapped[Decimal] = _money()
    keep_for_last_period: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


# What was issued stays as it was: amounts, number and dates of an issued invoice (BR-BILL-004), ledger rows.
_INVOICE = ("company_id", "tenant_id", "agreement_id", "invoice_no", "invoice_type", "currency", "issue_date", "due_date", "subtotal", "discount", "tax_total", "total")
protect(Invoice.__table__, "invoices_issued", "issued invoices cannot change", update="OLD.status <> 'DRAFT' AND (" + " OR ".join(f"OLD.{c} IS DISTINCT FROM NEW.{c}" for c in _INVOICE) + ")",
        delete="OLD.invoice_no IS NOT NULL", sqlite_update="OLD.status <> 'DRAFT' AND (" + " OR ".join(f"OLD.{c} IS NOT NEW.{c}" for c in _INVOICE) + ")")
# Money on the lines of an issued invoice is fixed; only the credited and recognised marks move.
_LINE = ("invoice_id", "charge_code", "description", "quantity", "unit_price", "discount", "tax_rate", "tax_amount", "amount")
for _ddl in (
    "CREATE OR REPLACE FUNCTION invoice_lines_kept() RETURNS trigger AS $$ BEGIN IF (SELECT status FROM invoices WHERE id = OLD.invoice_id) <> 'DRAFT' THEN RAISE EXCEPTION 'issued invoices cannot change'; END IF; "
    "IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; RETURN NEW; END; $$ LANGUAGE plpgsql",
    "CREATE TRIGGER invoice_lines_kept_update BEFORE UPDATE ON invoice_lines FOR EACH ROW WHEN (" + " OR ".join(f"OLD.{c} IS DISTINCT FROM NEW.{c}" for c in _LINE) + ") EXECUTE FUNCTION invoice_lines_kept()",
    "CREATE TRIGGER invoice_lines_kept_delete BEFORE DELETE ON invoice_lines FOR EACH ROW EXECUTE FUNCTION invoice_lines_kept()",
):
    event.listen(InvoiceLine.__table__, "after_create", DDL(_ddl).execute_if(dialect="postgresql"))
for _verb, _cond in (("UPDATE", "(" + " OR ".join(f"OLD.{c} IS NOT NEW.{c}" for c in _LINE) + ") AND "), ("DELETE", "")):
    event.listen(InvoiceLine.__table__, "after_create", DDL(f"CREATE TRIGGER invoice_lines_kept_{_verb.lower()} BEFORE {_verb} ON invoice_lines WHEN {_cond}(SELECT status FROM invoices WHERE id = OLD.invoice_id) <> 'DRAFT' "
                                                            "BEGIN SELECT RAISE(ABORT, 'issued invoices cannot change'); END").execute_if(dialect="sqlite"))
protect(Payment.__table__, "payments_kept", "payments cannot be changed or deleted",
        update="OLD.amount <> NEW.amount OR OLD.tendered_amount <> NEW.tendered_amount OR OLD.payment_no <> NEW.payment_no OR OLD.payment_date <> NEW.payment_date OR (OLD.status = 'REVERSED' AND NEW.status <> 'REVERSED')", delete="TRUE")
protect(PaymentAllocation.__table__, "allocations_kept", "allocations are never changed", update="TRUE", delete="TRUE")
protect(DepositTransaction.__table__, "deposit_transactions_kept", "deposit transactions are never changed", update="TRUE", delete="TRUE")
