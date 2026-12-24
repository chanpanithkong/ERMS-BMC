"""Ledger: chart of accounts, mappings, periods, journals (SRS module ACC, section 13)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import DDL, Boolean, CheckConstraint, Date, DateTime, Index, Integer, Numeric, String, UniqueConstraint, Uuid, event, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin
from app.models.org import _fk


class Account(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "chart_of_accounts"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_account_code"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    account_type: Mapped[str] = mapped_column(String(10), nullable=False)  # ASSET LIABILITY EQUITY REVENUE EXPENSE
    parent_id: Mapped[Optional[uuid.UUID]] = _fk("chart_of_accounts.id", nullable=True)
    is_postable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_control: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # fed by a subledger: no manual journals
    currency: Mapped[Optional[str]] = mapped_column(String(3), nullable=True)  # None = any
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class AccountMapping(Base, UUIDMixin, TimestampMixin):
    """FR-ACC-003. Keys such as AR, DEPOSIT, CHARGE:RENT, PAYMENT:CASH, EXPENSE:REPAIR. A property row overrides the company row."""

    __tablename__ = "account_mappings"
    __table_args__ = (
        Index("uq_mapping_company", "company_id", "mapping_key", unique=True, postgresql_where=text("property_id IS NULL"), sqlite_where=text("property_id IS NULL")),
        Index("uq_mapping_property", "company_id", "property_id", "mapping_key", unique=True, postgresql_where=text("property_id IS NOT NULL"), sqlite_where=text("property_id IS NOT NULL")),
    )

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[Optional[uuid.UUID]] = _fk("properties.id", nullable=True)
    mapping_key: Mapped[str] = mapped_column(String(50), nullable=False)
    account_id: Mapped[uuid.UUID] = _fk("chart_of_accounts.id")


class AccountingPeriod(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "accounting_periods"
    __table_args__ = (UniqueConstraint("company_id", "start_date", name="uq_period"), CheckConstraint("end_date >= start_date", name="ck_period_dates"))

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="OPEN", nullable=False)  # OPEN CLOSED
    closed_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    checks: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)


class JournalEntry(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "journal_entries"
    __table_args__ = (
        UniqueConstraint("company_id", "entry_no", name="uq_journal_no"),
        UniqueConstraint("source_type", "source_id", "source_event", name="uq_journal_source"),  # one event posts once
    )

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    period_id: Mapped[uuid.UUID] = _fk("accounting_periods.id")
    entry_no: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)  # at posting
    entry_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), default="AUTO", nullable=False)  # AUTO MANUAL
    status: Mapped[str] = mapped_column(String(10), default="POSTED", nullable=False, index=True)  # DRAFT PENDING POSTED REJECTED
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    source_event: Mapped[str] = mapped_column(String(40), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    fx_rate: Mapped[Decimal] = mapped_column(Numeric(18, 8), default=Decimal("1"), nullable=False)  # to the accounting currency
    property_id: Mapped[Optional[uuid.UUID]] = _fk("properties.id", nullable=True)
    reversal_of_id: Mapped[Optional[uuid.UUID]] = _fk("journal_entries.id", nullable=True)
    posted_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    export_batch: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)


class JournalLine(Base, UUIDMixin):
    __tablename__ = "journal_lines"
    __table_args__ = (
        UniqueConstraint("entry_id", "line_no", name="uq_journal_line"),
        CheckConstraint("debit >= 0 AND credit >= 0 AND (debit = 0 OR credit = 0) AND debit + credit > 0", name="ck_journal_side"),
    )

    entry_id: Mapped[uuid.UUID] = _fk("journal_entries.id")
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    account_id: Mapped[uuid.UUID] = _fk("chart_of_accounts.id")
    debit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    credit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    base_debit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    base_credit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    property_id: Mapped[Optional[uuid.UUID]] = _fk("properties.id", nullable=True)
    unit_id: Mapped[Optional[uuid.UUID]] = _fk("rentable_units.id", nullable=True)
    agreement_id: Mapped[Optional[uuid.UUID]] = _fk("rental_agreements.id", nullable=True)
    tenant_id: Mapped[Optional[uuid.UUID]] = _fk("tenants.id", nullable=True)
    memo: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)


class BankAccount(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "bank_accounts"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_bank_account"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    bank_name: Mapped[str] = mapped_column(String(100), nullable=False)
    account_holder: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    account_number: Mapped[str] = mapped_column(String(40), nullable=False)  # the company's own account, printed on invoices
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    account_id: Mapped[uuid.UUID] = _fk("chart_of_accounts.id")
    show_on_invoice: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class IdempotencyKey(Base, UUIDMixin):
    """SRS 17.1: a repeated request with the same key gets the first answer again."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_idempotency"),)

    user_id: Mapped[uuid.UUID] = _fk("users.id")
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(200), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


# ------------------------------------------------------------------------------- the database guards the ledger too
def protect(table: Any, name: str, message: str, update: str = "", delete: str = "", sqlite_update: str = "", sqlite_delete: str = "") -> None:
    """Triggers that refuse UPDATE/DELETE when the condition holds. Conditions use OLD/NEW; "TRUE" = always."""
    listen = lambda ddl, dialect: event.listen(table, "after_create", DDL(ddl.replace("%", "%%")).execute_if(dialect=dialect))  # noqa: E731
    listen(f"CREATE OR REPLACE FUNCTION {name}_fn() RETURNS trigger AS $$ BEGIN RAISE EXCEPTION '{message}'; END; $$ LANGUAGE plpgsql", "postgresql")
    for verb, cond, lite in (("UPDATE", update, sqlite_update or update), ("DELETE", delete, sqlite_delete or delete)):
        if cond:
            listen(f"CREATE TRIGGER {name}_{verb.lower()} BEFORE {verb} ON {table.name} FOR EACH ROW WHEN ({cond}) EXECUTE FUNCTION {name}_fn()", "postgresql")
            listen(f"CREATE TRIGGER {name}_{verb.lower()} BEFORE {verb} ON {table.name} WHEN {lite.replace('TRUE', '1')} BEGIN SELECT RAISE(ABORT, '{message}'); END", "sqlite")


_FIXED = ("entry_no", "entry_date", "period_id", "status", "source_type", "source_id", "source_event", "currency", "fx_rate", "reversal_of_id", "description")
protect(JournalEntry.__table__, "journal_entries_posted", "posted journals cannot change",
        update="OLD.status = 'POSTED' AND (" + " OR ".join(f"OLD.{c} IS DISTINCT FROM NEW.{c}" for c in _FIXED) + ")", delete="OLD.status = 'POSTED'",
        sqlite_update="OLD.status = 'POSTED' AND (" + " OR ".join(f"OLD.{c} IS NOT NEW.{c}" for c in _FIXED) + ")")
protect(JournalLine.__table__, "journal_lines_fixed", "journal lines cannot change", update="TRUE")
for _ddl in (
    # Lines of a posted journal stay; every posted journal balances when the transaction commits (BR-ACC-001).
    "CREATE OR REPLACE FUNCTION journal_lines_kept() RETURNS trigger AS $$ BEGIN IF EXISTS (SELECT 1 FROM journal_entries WHERE id = OLD.entry_id AND status = 'POSTED') "
    "THEN RAISE EXCEPTION 'posted journals cannot change'; END IF; RETURN OLD; END; $$ LANGUAGE plpgsql",
    "CREATE TRIGGER journal_lines_kept BEFORE DELETE ON journal_lines FOR EACH ROW EXECUTE FUNCTION journal_lines_kept()",
    "CREATE OR REPLACE FUNCTION journal_balanced() RETURNS trigger AS $$ BEGIN IF (SELECT COALESCE(SUM(debit - credit), 0) <> 0 OR COALESCE(SUM(base_debit - base_credit), 0) <> 0 "
    "FROM journal_lines WHERE entry_id = NEW.entry_id) THEN RAISE EXCEPTION 'unbalanced journal'; END IF; RETURN NULL; END; $$ LANGUAGE plpgsql",
    "CREATE CONSTRAINT TRIGGER journal_balanced AFTER INSERT ON journal_lines DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION journal_balanced()",
    "CREATE OR REPLACE FUNCTION journal_period_open() RETURNS trigger AS $$ BEGIN IF NEW.status = 'POSTED' AND EXISTS (SELECT 1 FROM accounting_periods WHERE id = NEW.period_id AND status = 'CLOSED') "
    "THEN RAISE EXCEPTION 'accounting period is closed'; END IF; RETURN NEW; END; $$ LANGUAGE plpgsql",
):
    event.listen(JournalLine.__table__, "after_create", DDL(_ddl).execute_if(dialect="postgresql"))
event.listen(JournalLine.__table__, "after_create", DDL(
    "CREATE TRIGGER journal_period_open BEFORE INSERT ON journal_entries FOR EACH ROW EXECUTE FUNCTION journal_period_open()").execute_if(dialect="postgresql"))
event.listen(JournalLine.__table__, "after_create", DDL(
    "CREATE TRIGGER journal_lines_kept BEFORE DELETE ON journal_lines WHEN (SELECT status FROM journal_entries WHERE id = OLD.entry_id) = 'POSTED' "
    "BEGIN SELECT RAISE(ABORT, 'posted journals cannot change'); END").execute_if(dialect="sqlite"))
