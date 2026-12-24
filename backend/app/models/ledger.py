"""Bank statements, bank reconciliations, journal exports, report files (Phase 5)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin
from app.models.org import _fk


class BankReconciliation(Base, UUIDMixin, TimestampMixin):
    """FR-ACC-010: who compared which statement with the ledger, and who checked it."""

    __tablename__ = "bank_reconciliations"
    __table_args__ = (UniqueConstraint("bank_account_id", "statement_date", name="uq_reconciliation_day"),)

    bank_account_id: Mapped[uuid.UUID] = _fk("bank_accounts.id")
    statement_date: Mapped[date] = mapped_column(Date, nullable=False)
    statement_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    ledger_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    outstanding: Mapped[list[Any]] = mapped_column(JSONType, nullable=False)  # ledger items the bank does not show yet
    matched_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="PREPARED", nullable=False)  # PREPARED REVIEWED
    reviewed_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class BankTransaction(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "bank_transactions"
    __table_args__ = (UniqueConstraint("bank_account_id", "line_key", name="uq_bank_line"), CheckConstraint("amount <> 0", name="ck_bank_amount"))

    bank_account_id: Mapped[uuid.UUID] = _fk("bank_accounts.id")
    txn_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)  # positive: money in
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    reference: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    line_key: Mapped[str] = mapped_column(String(64), nullable=False)  # the same statement line is imported once
    is_matched: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reconciliation_id: Mapped[Optional[uuid.UUID]] = _fk("bank_reconciliations.id", nullable=True)


class BankMatch(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "bank_matches"
    __table_args__ = (UniqueConstraint("journal_line_id", name="uq_bank_match_line"),)

    transaction_id: Mapped[uuid.UUID] = _fk("bank_transactions.id")
    journal_line_id: Mapped[uuid.UUID] = _fk("journal_lines.id")


class JournalExport(Base, UUIDMixin, TimestampMixin):
    """13.7: numbered batches for an external accounting system."""

    __tablename__ = "journal_exports"
    __table_args__ = (UniqueConstraint("company_id", "batch_no", name="uq_export_batch"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    batch_no: Mapped[int] = mapped_column(Integer, nullable=False)
    repeats_no: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # an explicit second export of that batch
    date_from: Mapped[date] = mapped_column(Date, nullable=False)
    date_to: Mapped[date] = mapped_column(Date, nullable=False)
    entry_count: Mapped[int] = mapped_column(Integer, nullable=False)
    control_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)  # sum of the debits in the accounting currency
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class ReportFile(Base, UUIDMixin, TimestampMixin):
    """A large report made in the background, for the person who asked for it."""

    __tablename__ = "report_files"

    user_id: Mapped[uuid.UUID] = _fk("users.id")
    report_code: Mapped[str] = mapped_column(String(10), nullable=False)
    file_name: Mapped[str] = mapped_column(String(120), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    filters: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="WORKING", nullable=False)  # WORKING READY FAILED
    row_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    storage_backend: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    object_key: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
