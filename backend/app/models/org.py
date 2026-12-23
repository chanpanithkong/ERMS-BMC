"""Company, branch and system configuration (SRS module ORG)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin


def _fk(target: str, nullable: bool = False, ondelete: str = "RESTRICT"):
    return mapped_column(Uuid(as_uuid=True), ForeignKey(target, ondelete=ondelete), nullable=nullable, index=True)


class Company(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "companies"

    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    legal_name_en: Mapped[str] = mapped_column(String(150), nullable=False)
    legal_name_km: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    trading_name_en: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    trading_name_km: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    registration_no: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    tax_identifier: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    address: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)  # schemas.common.Address
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    base_currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    accounting_currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    fiscal_year_start_month: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Branch(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "branches"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_branch_code"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    address: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    manager_user_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Currency(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "currencies"

    code: Mapped[str] = mapped_column(String(3), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(60), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    symbol: Mapped[str] = mapped_column(String(5), nullable=False)
    minor_units: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    cash_rounding: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0.01"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ExchangeRate(Base, UUIDMixin, TimestampMixin):
    """Append-only: a correction is a new row; the latest row for a date wins (BR-PAY-007)."""

    __tablename__ = "exchange_rates"
    __table_args__ = (CheckConstraint("rate > 0", name="ck_rate_positive"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    from_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    to_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(100), nullable=False)


class DocumentSequence(Base, UUIDMixin, TimestampMixin):
    """FR-ORG-005. A changed pattern is a new version; issued numbers never change."""

    __tablename__ = "document_sequences"
    __table_args__ = (UniqueConstraint("company_id", "doc_type", "version", name="uq_sequence_version"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    doc_type: Mapped[str] = mapped_column(String(20), nullable=False)
    pattern: Mapped[str] = mapped_column(String(60), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class SequenceCounter(Base, UUIDMixin):
    __tablename__ = "sequence_counters"
    __table_args__ = (UniqueConstraint("company_id", "doc_type", "scope_key", name="uq_counter_scope"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    doc_type: Mapped[str] = mapped_column(String(20), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(80), nullable=False)
    last_number: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TaxCode(Base, UUIDMixin, TimestampMixin):
    """FR-ORG-006 / CN-6: no rate is pre-loaded; activation needs a verification reference."""

    __tablename__ = "tax_codes"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_tax_code"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name_en: Mapped[str] = mapped_column(String(100), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    rate_pct: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    tax_base: Mapped[str] = mapped_column(String(100), nullable=False)
    is_inclusive: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    verification_reference: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="DRAFT", nullable=False)  # DRAFT ACTIVE INACTIVE


class FeeCode(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "fee_codes"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_fee_code"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name_en: Mapped[str] = mapped_column(String(100), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    default_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DocumentTemplate(Base, UUIDMixin, TimestampMixin):
    """FR-ORG-009. Saved versions are never edited; one ACTIVE version per company, type and language."""

    __tablename__ = "document_templates"
    __table_args__ = (UniqueConstraint("company_id", "template_type", "language", "version", name="uq_template_version"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    template_type: Mapped[str] = mapped_column(String(25), nullable=False)
    language: Mapped[str] = mapped_column(String(9), nullable=False)  # EN KM BILINGUAL
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="DRAFT", nullable=False)  # DRAFT ACTIVE ARCHIVED


class RentalTermDefault(Base, UUIDMixin, TimestampMixin):
    """FR-ORG-010. property_id NULL = company default; a property row overrides it."""

    __tablename__ = "rental_term_defaults"
    __table_args__ = (UniqueConstraint("company_id", "property_id", name="uq_rental_defaults"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[Optional[uuid.UUID]] = _fk("properties.id", nullable=True)
    due_day: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    grace_days: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    notice_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    proration_method: Mapped[str] = mapped_column(String(15), default="ACTUAL_DAYS", nullable=False)
    late_fee_rule: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)


class SystemSetting(Base, UUIDMixin, TimestampMixin):
    """Single row: installation-wide localisation and policy switches."""

    __tablename__ = "system_settings"

    default_lang: Mapped[str] = mapped_column(String(5), default="en", nullable=False)
    date_format: Mapped[str] = mapped_column(String(12), default="DD/MM/YYYY", nullable=False)
    number_format: Mapped[str] = mapped_column(String(12), default="1,234.56", nullable=False)
    timezone: Mapped[str] = mapped_column(String(40), default="Asia/Phnom_Penh", nullable=False)
    collect_gender: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # FR-TEN-001
    collect_date_of_birth: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    duplicate_rules: Mapped[list[str]] = mapped_column(JSONType, default=lambda: list(DUPLICATE_RULES), nullable=False)
    max_upload_mb: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    business_hours_start: Mapped[int] = mapped_column(Integer, default=7, nullable=False)  # for FR-AUD-006
    business_hours_end: Mapped[int] = mapped_column(Integer, default=19, nullable=False)
    reduced_sod_mode: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # D-11


DUPLICATE_RULES = ("IDENTIFICATION", "PHONE", "EMAIL", "NAME_DOB", "REGISTRATION_NO")
