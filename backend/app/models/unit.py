"""Rentable units (SRS module PROP, Phase 2)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin, utc_now
from app.models.org import _fk


class UnitType(Base, UUIDMixin, TimestampMixin):
    """FR-PROP-004. capacity > 1 means shared occupancy, such as dormitory beds (BR-AGR-002)."""

    __tablename__ = "unit_types"

    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(80), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    capacity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class UnitAttributeDefinition(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "unit_attribute_definitions"
    __table_args__ = (UniqueConstraint("unit_type_id", "key", name="uq_unit_attribute_key"),)

    unit_type_id: Mapped[uuid.UUID] = _fk("unit_types.id")
    key: Mapped[str] = mapped_column(String(30), nullable=False)
    name_en: Mapped[str] = mapped_column(String(80), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    data_type: Mapped[str] = mapped_column(String(10), nullable=False)  # TEXT NUMBER BOOLEAN CHOICE
    unit_label: Mapped[Optional[str]] = mapped_column(String(15), nullable=True)
    required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    options: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    min_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 4), nullable=True)
    max_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 4), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class RentableUnit(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "rentable_units"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_unit_code"),  # BR-PROP-001; units are never deleted
        CheckConstraint("size > 0", name="ck_unit_size"),
        CheckConstraint("base_price >= 0 AND default_deposit >= 0", name="ck_unit_money"),
    )

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    building_id: Mapped[Optional[uuid.UUID]] = _fk("buildings.id", nullable=True)
    unit_type_id: Mapped[uuid.UUID] = _fk("unit_types.id")
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    floor: Mapped[Optional[str]] = mapped_column(String(15), nullable=True)
    size: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    size_unit: Mapped[str] = mapped_column(String(5), default="SQM", nullable=False)  # SQM SQFT
    furnishing: Mapped[str] = mapped_column(String(15), default="UNFURNISHED", nullable=False)  # UNFURNISHED PARTLY FURNISHED
    base_price: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    price_period: Mapped[str] = mapped_column(String(10), default="MONTHLY", nullable=False)  # DAILY WEEKLY MONTHLY QUARTERLY ANNUAL
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    default_deposit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="UNAVAILABLE", nullable=False, index=True)
    electricity_meter: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    water_meter: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class UnitAttributeValue(Base, UUIDMixin):
    __tablename__ = "unit_attribute_values"
    __table_args__ = (UniqueConstraint("unit_id", "definition_id", name="uq_unit_attribute_value"),)

    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    definition_id: Mapped[uuid.UUID] = _fk("unit_attribute_definitions.id")
    value: Mapped[str] = mapped_column(String(300), nullable=False)
    value_num: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 4), nullable=True)  # for number searches


class UnitStatusHistory(Base, UUIDMixin):
    __tablename__ = "unit_status_history"

    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    from_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    user_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)  # NULL = the system
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class UnitBasePrice(Base, UUIDMixin, TimestampMixin):
    """FR-PROP-010: every base price with its start date. Agreements keep their own amounts."""

    __tablename__ = "unit_base_prices"
    __table_args__ = (UniqueConstraint("unit_id", "effective_from", name="uq_unit_price_date"),)

    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    approved_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)


class UnitInventoryItem(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "unit_inventory_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_inventory_quantity"),)

    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    condition: Mapped[str] = mapped_column(String(10), default="GOOD", nullable=False)  # GOOD FAIR DAMAGED MISSING
    serial_no: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
