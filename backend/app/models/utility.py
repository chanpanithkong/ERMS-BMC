"""Utilities: types, meters, readings, rates, shared costs, billing links (SRS module UTIL, section 12)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import Boolean, CheckConstraint, Date, Index, Integer, Numeric, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin
from app.models.org import _fk


class AppOption(Base, UUIDMixin, TimestampMixin):
    """Company-wide choices of the modules (abnormal reading factor, cost overrun, alerts). Defaults are in services/options.py."""

    __tablename__ = "app_options"

    key: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    value: Mapped[Any] = mapped_column(JSONType, nullable=True)


class UtilityType(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "utility_types"

    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(100), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    unit_of_measure: Mapped[str] = mapped_column(String(15), nullable=False)
    billing_method: Mapped[str] = mapped_column(String(10), nullable=False)  # METERED FIXED SHARED
    charge_code: Mapped[str] = mapped_column(String(30), nullable=False)  # on the invoice and in the account mapping
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class UtilityMeter(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "utility_meters"
    __table_args__ = (
        Index("uq_active_meter", "property_id", "utility_type_id", "meter_no", unique=True, postgresql_where=text("status = 'ACTIVE'"), sqlite_where=text("status = 'ACTIVE'")),
        CheckConstraint("multiplier > 0", name="ck_meter_multiplier"),
    )

    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    unit_id: Mapped[Optional[uuid.UUID]] = _fk("rentable_units.id", nullable=True)  # NULL = common area
    area: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    utility_type_id: Mapped[uuid.UUID] = _fk("utility_types.id")
    meter_no: Mapped[str] = mapped_column(String(40), nullable=False)
    multiplier: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("1"), nullable=False)
    max_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 3), nullable=True)  # largest number it can show, for the rollover
    installed_on: Mapped[date] = mapped_column(Date, nullable=False)
    removed_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="ACTIVE", nullable=False, index=True)  # ACTIVE REPLACED REMOVED
    replaced_by_id: Mapped[Optional[uuid.UUID]] = _fk("utility_meters.id", nullable=True)


class MeterReading(Base, UUIDMixin, TimestampMixin):
    """Never overwritten: a correction adds a row and marks the old one CORRECTED (BR-UTIL-002)."""

    __tablename__ = "meter_readings"
    __table_args__ = (
        Index("ix_meter_reading_date", "meter_id", "reading_date"),
        Index("uq_valid_reading", "meter_id", "reading_date", "kind", unique=True, postgresql_where=text("status = 'VALID'"), sqlite_where=text("status = 'VALID'")),
        CheckConstraint("value >= 0 AND consumption >= 0", name="ck_reading_positive"),
    )

    meter_id: Mapped[uuid.UUID] = _fk("utility_meters.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    unit_id: Mapped[Optional[uuid.UUID]] = _fk("rentable_units.id", nullable=True)
    agreement_id: Mapped[Optional[uuid.UUID]] = _fk("rental_agreements.id", nullable=True)  # who used it; NULL = vacant or common area
    reading_date: Mapped[date] = mapped_column(Date, nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    previous_id: Mapped[Optional[uuid.UUID]] = _fk("meter_readings.id", nullable=True)
    previous_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 3), nullable=True)
    previous_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    consumption: Mapped[Decimal] = mapped_column(Numeric(18, 3), default=Decimal("0"), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), default="REGULAR", nullable=False)  # OPENING REGULAR ESTIMATE ROLLOVER CLOSING
    status: Mapped[str] = mapped_column(String(10), default="VALID", nullable=False, index=True)  # PENDING VALID CORRECTED REJECTED
    source: Mapped[str] = mapped_column(String(10), default="MANUAL", nullable=False)  # MANUAL IMPORT INSPECTION SYSTEM
    flags: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)  # HIGH ZERO
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    corrects_id: Mapped[Optional[uuid.UUID]] = _fk("meter_readings.id", nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    photo_id: Mapped[Optional[uuid.UUID]] = _fk("attachments.id", nullable=True)
    bill_line_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)  # set while billed; cleared when the invoice is cancelled


class UtilityRate(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "utility_rates"
    __table_args__ = (CheckConstraint("price >= 0 AND minimum_charge >= 0", name="ck_rate_positive"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[Optional[uuid.UUID]] = _fk("properties.id", nullable=True)  # NULL = every property
    utility_type_id: Mapped[uuid.UUID] = _fk("utility_types.id")
    method: Mapped[str] = mapped_column(String(8), nullable=False)  # FLAT TIERED FIXED
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)  # per unit, or per month for FIXED
    tiers: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)  # [{upto: "10" | null, price: "0.30"}]
    minimum_charge: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    source_reference: Mapped[str] = mapped_column(String(300), nullable=False)  # BR-UTIL-004: where the price comes from
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False)  # PENDING ACTIVE REJECTED ENDED


class UtilityArrangement(Base, UUIDMixin, TimestampMixin):
    """What an agreement says about a utility: a fixed monthly charge, or included in the rent. Meters are billed without one."""

    __tablename__ = "utility_arrangements"
    __table_args__ = (UniqueConstraint("agreement_id", "unit_id", "utility_type_id", name="uq_arrangement"),)

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    utility_type_id: Mapped[uuid.UUID] = _fk("utility_types.id")
    arrangement: Mapped[str] = mapped_column(String(10), nullable=False)  # FIXED INCLUDED


class SharedCostPool(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "shared_cost_pools"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_pool_amount"), CheckConstraint("period_end >= period_start", name="ck_pool_dates"))

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    utility_type_id: Mapped[uuid.UUID] = _fk("utility_types.id")
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    basis: Mapped[str] = mapped_column(String(12), nullable=False)  # UNIT_COUNT OCCUPANCY AREA CONSUMPTION WEIGHTS
    weights: Mapped[Optional[dict[str, str]]] = mapped_column(JSONType, nullable=True)  # unit id -> weight, with the formula in method_note
    method_note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    unit_ids: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)  # NULL = every unit of the property
    vacant_policy: Mapped[str] = mapped_column(String(12), default="LANDLORD", nullable=False)  # LANDLORD REDISTRIBUTE (D-09)
    supplier_reference: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    expense_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="DRAFT", nullable=False)  # DRAFT PENDING APPROVED CANCELLED


class SharedCostAllocation(Base, UUIDMixin):
    __tablename__ = "shared_cost_allocations"

    pool_id: Mapped[uuid.UUID] = _fk("shared_cost_pools.id")
    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    agreement_id: Mapped[Optional[uuid.UUID]] = _fk("rental_agreements.id", nullable=True)  # NULL = the landlord bears it
    weight: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    bill_line_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)


class UtilityBillLine(Base, UUIDMixin, TimestampMixin):
    """How an invoice line was calculated, so that it can be worked out again (AC-12)."""

    __tablename__ = "utility_bill_lines"

    invoice_id: Mapped[uuid.UUID] = _fk("invoices.id")
    invoice_line_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    unit_id: Mapped[Optional[uuid.UUID]] = _fk("rentable_units.id", nullable=True)
    utility_type_id: Mapped[uuid.UUID] = _fk("utility_types.id")
    rate_id: Mapped[Optional[uuid.UUID]] = _fk("utility_rates.id", nullable=True)
    pool_id: Mapped[Optional[uuid.UUID]] = _fk("shared_cost_pools.id", nullable=True)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    consumption: Mapped[Decimal] = mapped_column(Numeric(18, 3), default=Decimal("0"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    calculation: Mapped[str] = mapped_column(Text, nullable=False)
    adjusts_id: Mapped[Optional[uuid.UUID]] = _fk("utility_bill_lines.id", nullable=True)
