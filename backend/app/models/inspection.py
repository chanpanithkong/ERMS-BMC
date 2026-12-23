"""Move-in inspections (SRS module INS, Phase 2). Move-out and settlement follow in Phase 4."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Index, Integer, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin, VersionMixin
from app.models.org import _fk


class ChecklistTemplateItem(Base, UUIDMixin, TimestampMixin):
    """The checklist of a unit type; rows without a type are the default checklist."""

    __tablename__ = "checklist_template_items"

    unit_type_id: Mapped[Optional[uuid.UUID]] = _fk("unit_types.id", nullable=True)
    area_en: Mapped[str] = mapped_column(String(80), nullable=False)
    area_km: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    name_en: Mapped[str] = mapped_column(String(150), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Inspection(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "inspections"
    __table_args__ = (
        # one open or completed move-in per agreement and unit
        Index("uq_move_in", "agreement_id", "unit_id", unique=True, postgresql_where=text("inspection_type = 'MOVE_IN' AND status <> 'CANCELLED'"),
              sqlite_where=text("inspection_type = 'MOVE_IN' AND status <> 'CANCELLED'")),
    )

    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    inspection_type: Mapped[str] = mapped_column(String(10), default="MOVE_IN", nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="SCHEDULED", nullable=False, index=True)  # SCHEDULED IN_PROGRESS COMPLETED CANCELLED
    scheduled_on: Mapped[date] = mapped_column(Date, nullable=False)
    scheduled_time: Mapped[Optional[str]] = mapped_column(String(5), nullable=True)
    inspector_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    move_in_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    acknowledged_by: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    acknowledged_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    acknowledge_method: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)  # SIGNATURE SIGNED_FORM
    signature_attachment_id: Mapped[Optional[uuid.UUID]] = _fk("attachments.id", nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    cancel_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)


class InspectionItem(Base, UUIDMixin):
    __tablename__ = "inspection_items"

    inspection_id: Mapped[uuid.UUID] = _fk("inspections.id")
    section: Mapped[str] = mapped_column(String(10), nullable=False)  # CONDITION INVENTORY
    area_en: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    area_km: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    name_en: Mapped[str] = mapped_column(String(150), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    condition: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # GOOD FAIR DAMAGED MISSING
    expected_quantity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    quantity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    inventory_item_id: Mapped[Optional[uuid.UUID]] = _fk("unit_inventory_items.id", nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class InspectionPhoto(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "inspection_photos"

    inspection_id: Mapped[uuid.UUID] = _fk("inspections.id")
    item_id: Mapped[Optional[uuid.UUID]] = _fk("inspection_items.id", nullable=True)  # NULL = general or meter photo
    attachment_id: Mapped[uuid.UUID] = _fk("attachments.id")


class OpeningReading(Base, UUIDMixin):
    """The first meter reading of a tenancy; utilities (Phase 3) start from it."""

    __tablename__ = "opening_readings"
    __table_args__ = (CheckConstraint("reading >= 0", name="ck_opening_reading"),)

    inspection_id: Mapped[uuid.UUID] = _fk("inspections.id")
    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    utility: Mapped[str] = mapped_column(String(12), nullable=False)  # ELECTRICITY WATER
    meter_no: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    reading: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    read_on: Mapped[date] = mapped_column(Date, nullable=False)


class KeyHandover(Base, UUIDMixin):
    __tablename__ = "key_handover_records"
    __table_args__ = (CheckConstraint("quantity_issued > 0 AND quantity_returned >= 0 AND quantity_returned <= quantity_issued", name="ck_key_quantity"),)

    inspection_id: Mapped[uuid.UUID] = _fk("inspections.id")
    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    key_type: Mapped[str] = mapped_column(String(10), nullable=False)  # KEY CARD REMOTE
    description: Mapped[str] = mapped_column(String(120), nullable=False)
    quantity_issued: Mapped[int] = mapped_column(Integer, nullable=False)
    issued_on: Mapped[date] = mapped_column(Date, nullable=False)
    quantity_returned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    returned_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)  # filled by the move-out (Phase 4)


class InspectionNote(Base, UUIDMixin, TimestampMixin):
    """BR-INS-002: the only way to add something after completion."""

    __tablename__ = "inspection_notes"

    inspection_id: Mapped[uuid.UUID] = _fk("inspections.id")
    body: Mapped[str] = mapped_column(Text, nullable=False)
