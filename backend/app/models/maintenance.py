"""Maintenance requests, work orders, contractors, preventive schedules (SRS module MNT)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin, VersionMixin, utc_now
from app.models.org import _fk


class MaintenanceCategory(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "maintenance_categories"

    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(100), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Contractor(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "contractors"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_contractor"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    services: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    vendor_id: Mapped[Optional[uuid.UUID]] = _fk("vendors.id", nullable=True)  # who gets the money: see Expenses
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class MaintenanceSchedule(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "maintenance_schedules"
    __table_args__ = (CheckConstraint("every_months BETWEEN 1 AND 60", name="ck_schedule_interval"),)

    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    unit_id: Mapped[Optional[uuid.UUID]] = _fk("rentable_units.id", nullable=True)
    category_id: Mapped[uuid.UUID] = _fk("maintenance_categories.id")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    every_months: Mapped[int] = mapped_column(Integer, nullable=False)
    next_due: Mapped[date] = mapped_column(Date, nullable=False)
    estimated_cost: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class MaintenanceRequest(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "maintenance_requests"
    __table_args__ = (UniqueConstraint("schedule_id", "schedule_due", name="uq_schedule_due"),)  # a schedule never makes a request twice

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    unit_id: Mapped[Optional[uuid.UUID]] = _fk("rentable_units.id", nullable=True)
    tenant_id: Mapped[Optional[uuid.UUID]] = _fk("tenants.id", nullable=True)
    agreement_id: Mapped[Optional[uuid.UUID]] = _fk("rental_agreements.id", nullable=True)
    request_no: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    category_id: Mapped[uuid.UUID] = _fk("maintenance_categories.id")
    priority: Mapped[str] = mapped_column(String(8), default="NORMAL", nullable=False)  # LOW NORMAL HIGH URGENT
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(10), default="STAFF", nullable=False)  # STAFF TENANT SCHEDULE
    schedule_id: Mapped[Optional[uuid.UUID]] = _fk("maintenance_schedules.id", nullable=True)
    schedule_due: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(15), default="SUBMITTED", nullable=False, index=True)
    responsibility: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # LANDLORD TENANT SHARED
    tenant_share_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), nullable=False)
    responsibility_basis: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)  # the agreement term it rests on
    is_emergency: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    emergency_since: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    emergency_alerted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    estimated_cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    approved_cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    reviewed_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    costs_status: Mapped[str] = mapped_column(String(10), default="OPEN", nullable=False)  # OPEN FINAL
    tenant_charge_status: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # PENDING APPROVED REJECTED
    tenant_charge: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    tenant_invoice_id: Mapped[Optional[uuid.UUID]] = _fk("invoices.id", nullable=True)
    expense_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)  # expenses already point here, so no second foreign key


class WorkOrder(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "work_orders"

    request_id: Mapped[uuid.UUID] = _fk("maintenance_requests.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    work_order_no: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    assignee_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    contractor_id: Mapped[Optional[uuid.UUID]] = _fk("contractors.id", nullable=True)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    visit_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    visit_time: Mapped[Optional[str]] = mapped_column(String(5), nullable=True)
    instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(15), default="ASSIGNED", nullable=False, index=True)  # ASSIGNED IN_PROGRESS AWAITING_PARTS COMPLETED VERIFIED CANCELLED
    parts_expected_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    labour_cost: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    materials_cost: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    vendor_invoice_no: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def actual_cost(self) -> Decimal:
        return self.labour_cost + self.materials_cost


class WorkOrderMaterial(Base, UUIDMixin):
    __tablename__ = "work_order_materials"
    __table_args__ = (CheckConstraint("quantity > 0 AND unit_cost >= 0", name="ck_material"),)

    work_order_id: Mapped[uuid.UUID] = _fk("work_orders.id")
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)


class MaintenanceHistory(Base, UUIDMixin):
    __tablename__ = "maintenance_history"

    request_id: Mapped[uuid.UUID] = _fk("maintenance_requests.id")
    from_status: Mapped[Optional[str]] = mapped_column(String(15), nullable=True)
    to_status: Mapped[str] = mapped_column(String(15), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    user_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
