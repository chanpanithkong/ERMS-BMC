"""Vehicle and equipment rental (SRS module AST). An asset is a rentable unit whose type has an AssetType row."""
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import CheckConstraint, DateTime, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin
from app.models.org import _fk


class AssetType(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "asset_types"
    __table_args__ = (UniqueConstraint("unit_type_id", name="uq_asset_type"),)

    unit_type_id: Mapped[uuid.UUID] = _fk("unit_types.id")
    meter_unit: Mapped[str] = mapped_column(String(5), default="KMS", nullable=False)  # KMS HOURS NONE
    buffer_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)  # free time between two rentals
    grace_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)  # a return this late costs nothing


class AssetBooking(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "asset_bookings"
    __table_args__ = (CheckConstraint("end_at > start_at", name="ck_booking_dates"), CheckConstraint("rate >= 0 AND deposit >= 0", name="ck_booking_money"))

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id")
    booking_no: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="BOOKED", nullable=False, index=True)  # BOOKED CHECKED_OUT RETURNED CANCELLED
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    rate_period: Mapped[str] = mapped_column(String(5), default="DAY", nullable=False)  # HOUR DAY
    daily_limit: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)  # km or hours included per day; None = no limit
    overage_rate: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    late_rate: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)  # per started hour
    deposit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cancel_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    invoice_id: Mapped[Optional[uuid.UUID]] = _fk("invoices.id", nullable=True)
    charges: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)  # as proposed at the return


class UsageReading(Base, UUIDMixin, TimestampMixin):
    """The state of the asset when it leaves and when it comes back (FR-AST-003). Never changed afterwards."""

    __tablename__ = "usage_readings"
    __table_args__ = (UniqueConstraint("booking_id", "kind", name="uq_usage_reading"),)

    booking_id: Mapped[uuid.UUID] = _fk("asset_bookings.id")
    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    kind: Mapped[str] = mapped_column(String(3), nullable=False)  # OUT IN
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reading: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    fuel_pct: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # fuel or battery
    condition: Mapped[str] = mapped_column(String(10), nullable=False)  # GOOD FAIR DAMAGED
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    signatory: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
