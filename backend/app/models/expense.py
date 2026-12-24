"""Expenses, vendors, payments to them, budgets (SRS module EXP)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import Boolean, CheckConstraint, Date, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin
from app.models.org import _fk


class ExpenseCategory(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "expense_categories"

    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(100), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    mapping_key: Mapped[str] = mapped_column(String(50), nullable=False)  # EXPENSE:REPAIR ... -> account mapping
    is_capital: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # BR-EXP-002
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Vendor(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "vendors"
    __table_args__ = (UniqueConstraint("company_id", "vendor_code", name="uq_vendor_code"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    vendor_code: Mapped[str] = mapped_column(String(30), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    contact: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    tax_number: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    bank_details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # encrypted (BR-SEC-004)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Expense(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "expenses"
    __table_args__ = (
        Index("uq_vendor_invoice", "vendor_id", "vendor_invoice_key", unique=True, postgresql_where=text("status NOT IN ('REJECTED', 'CANCELLED') AND vendor_invoice_key IS NOT NULL"),
              sqlite_where=text("status NOT IN ('REJECTED', 'CANCELLED') AND vendor_invoice_key IS NOT NULL")),  # BR-EXP-001
        CheckConstraint("amount > 0 AND tax_amount >= 0 AND paid >= 0 AND paid <= total", name="ck_expense_money"),
    )

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    building_id: Mapped[Optional[uuid.UUID]] = _fk("buildings.id", nullable=True)
    unit_id: Mapped[Optional[uuid.UUID]] = _fk("rentable_units.id", nullable=True)
    expense_no: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    vendor_id: Mapped[Optional[uuid.UUID]] = _fk("vendors.id", nullable=True)
    vendor_invoice_no: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    vendor_invoice_key: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)  # upper case, without spaces
    category_id: Mapped[uuid.UUID] = _fk("expense_categories.id")
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    expense_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)  # the period it belongs to
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    tax_code_id: Mapped[Optional[uuid.UUID]] = _fk("tax_codes.id", nullable=True)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    paid: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    status: Mapped[str] = mapped_column(String(15), default="PENDING", nullable=False, index=True)  # PENDING APPROVED PARTIALLY_PAID PAID REJECTED CANCELLED
    maintenance_request_id: Mapped[Optional[uuid.UUID]] = _fk("maintenance_requests.id", nullable=True)
    allocation: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)  # method of a shared cost
    over_budget: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)


class ExpenseLine(Base, UUIDMixin):
    """The property and unit that bear the cost; one line for an ordinary expense, several for a shared one (FR-EXP-006)."""

    __tablename__ = "expense_lines"

    expense_id: Mapped[uuid.UUID] = _fk("expenses.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    unit_id: Mapped[Optional[uuid.UUID]] = _fk("rentable_units.id", nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)  # tax included: input tax is not split off (V-06)


class ExpensePayment(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "expense_payments"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_expense_payment"),)

    expense_id: Mapped[uuid.UUID] = _fk("expenses.id")
    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    paid_on: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    method: Mapped[str] = mapped_column(String(15), nullable=False)
    bank_account_id: Mapped[Optional[uuid.UUID]] = _fk("bank_accounts.id", nullable=True)
    session_id: Mapped[Optional[uuid.UUID]] = _fk("cashier_sessions.id", nullable=True)
    reference: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    reversed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class PropertyBudget(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "property_budgets"
    __table_args__ = (UniqueConstraint("property_id", "year", "category_id", name="uq_budget"),)

    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    category_id: Mapped[uuid.UUID] = _fk("expense_categories.id")
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    months: Mapped[list[str]] = mapped_column(JSONType, nullable=False)  # twelve amounts
