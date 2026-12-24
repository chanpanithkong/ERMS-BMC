"""Rental agreements, their versions and rental schedules (SRS modules AGR and PRC, Phase 2)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import DDL, Boolean, CheckConstraint, Date, DateTime, Index, Integer, Numeric, String, Text, UniqueConstraint, Uuid, event, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin
from app.models.org import _fk

# Statuses in which an agreement holds its units (BR-AGR-002).
BLOCKING = ("PENDING_APPROVAL", "APPROVED", "AWAITING_SIGNATURE", "SCHEDULED", "ACTIVE")


class RentalAgreement(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "rental_agreements"
    __table_args__ = (UniqueConstraint("company_id", "agreement_no", name="uq_agreement_no"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")  # all units belong to it; gives the record scope
    agreement_no: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)  # assigned at approval
    family_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)  # shared by renewal terms
    term_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    agreement_type: Mapped[str] = mapped_column(String(15), nullable=False)  # FIXED_TERM MONTH_TO_MONTH SHORT_TERM COMMERCIAL
    primary_tenant_id: Mapped[Optional[uuid.UUID]] = _fk("tenants.id", nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT", nullable=False, index=True)
    current_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)  # copies of the current version, for lists
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    submitted_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    activation_block: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)  # why it is not Active yet
    deposit_waived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    advance_waived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    term_alert: Mapped[Optional[str]] = mapped_column(String(15), nullable=True)  # last alert sent: DAYS_90 DAYS_60 DAYS_30 END_REACHED
    internal_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class AgreementVersion(Base, UUIDMixin, TimestampMixin):
    """BR-AGR-001: once EXECUTED the terms cannot change; the triggers below refuse it."""

    __tablename__ = "agreement_versions"
    __table_args__ = (
        UniqueConstraint("agreement_id", "version_no", name="uq_agreement_version"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="ck_version_dates"),
        CheckConstraint("due_day BETWEEN 1 AND 31", name="ck_version_due_day"),
        CheckConstraint("deposit_required >= 0 AND advance_rent >= 0", name="ck_version_money"),
    )

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    agreement_type: Mapped[str] = mapped_column(String(15), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    due_day: Mapped[int] = mapped_column(Integer, nullable=False)
    grace_days: Mapped[int] = mapped_column(Integer, nullable=False)
    notice_days: Mapped[int] = mapped_column(Integer, nullable=False)
    proration_method: Mapped[str] = mapped_column(String(15), nullable=False)  # ACTUAL_DAYS DAYS_30 DAILY_RATE
    billing_anchor: Mapped[str] = mapped_column(String(12), nullable=False)  # CALENDAR ANNIVERSARY
    deposit_required: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    advance_rent: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    late_fee_rule: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    terms: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)  # texts: renewal, utilities, maintenance ...
    units: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False)  # [{unit_id, start, end}]
    pricing: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)  # charges, escalations, promotions, rent_free
    version_status: Mapped[str] = mapped_column(String(12), default="DRAFT", nullable=False)  # DRAFT APPROVED EXECUTED SUPERSEDED
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approved_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    executed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    signed_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    signatory: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    sign_method: Mapped[Optional[str]] = mapped_column(String(15), nullable=True)  # SIGNED_COPY ACKNOWLEDGEMENT AMENDMENT
    signed_attachment_id: Mapped[Optional[uuid.UUID]] = _fk("attachments.id", nullable=True)
    document_attachment_id: Mapped[Optional[uuid.UUID]] = _fk("attachments.id", nullable=True)
    template_ref: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)  # template and version used for the document
    content_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


_FROZEN = ("version_no", "agreement_type", "start_date", "end_date", "due_day", "grace_days", "notice_days", "proration_method", "billing_anchor", "deposit_required",
           "advance_rent", "late_fee_rule", "terms", "units", "pricing", "effective_from", "signed_on", "signatory", "content_hash")
_LOCKED = "OLD.version_status IN ('EXECUTED', 'SUPERSEDED')"
event.listen(AgreementVersion.__table__, "after_create", DDL(
    f"CREATE TRIGGER agreement_versions_frozen BEFORE UPDATE ON agreement_versions WHEN {_LOCKED} AND ("
    + " OR ".join(f"OLD.{c} IS NOT NEW.{c}" for c in _FROZEN)
    + " OR (OLD.version_status IS NOT NEW.version_status AND NOT (OLD.version_status = 'EXECUTED' AND NEW.version_status = 'SUPERSEDED')))"
    " BEGIN SELECT RAISE(ABORT, 'executed agreement versions cannot change'); END").execute_if(dialect="sqlite"))
event.listen(AgreementVersion.__table__, "after_create", DDL(
    f"CREATE TRIGGER agreement_versions_kept BEFORE DELETE ON agreement_versions WHEN {_LOCKED} "
    "BEGIN SELECT RAISE(ABORT, 'executed agreement versions cannot change'); END").execute_if(dialect="sqlite"))
event.listen(AgreementVersion.__table__, "after_create", DDL(
    "CREATE OR REPLACE FUNCTION agreement_versions_frozen() RETURNS trigger AS $$ BEGIN "
    "RAISE EXCEPTION 'executed agreement versions cannot change'; END; $$ LANGUAGE plpgsql").execute_if(dialect="postgresql"))
event.listen(AgreementVersion.__table__, "after_create", DDL(
    f"CREATE TRIGGER agreement_versions_frozen BEFORE UPDATE ON agreement_versions FOR EACH ROW WHEN ({_LOCKED} AND ("
    + " OR ".join(f"OLD.{c} IS DISTINCT FROM NEW.{c}" for c in _FROZEN)
    + " OR (OLD.version_status <> NEW.version_status AND NOT (OLD.version_status = 'EXECUTED' AND NEW.version_status = 'SUPERSEDED'))))"
    " EXECUTE FUNCTION agreement_versions_frozen()").execute_if(dialect="postgresql"))
event.listen(AgreementVersion.__table__, "after_create", DDL(
    f"CREATE TRIGGER agreement_versions_kept BEFORE DELETE ON agreement_versions FOR EACH ROW WHEN ({_LOCKED}) "
    "EXECUTE FUNCTION agreement_versions_frozen()").execute_if(dialect="postgresql"))


class AgreementUnit(Base, UUIDMixin, TimestampMixin):
    """The dates a unit is held. On PostgreSQL an exclusion constraint refuses overlaps even when requests race."""

    __tablename__ = "agreement_units"
    __table_args__ = (
        UniqueConstraint("agreement_id", "unit_id", name="uq_agreement_unit"),
        CheckConstraint("occupancy_end IS NULL OR occupancy_end >= occupancy_start", name="ck_occupancy"),
    )

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    occupancy_start: Mapped[date] = mapped_column(Date, nullable=False)
    occupancy_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)  # NULL = open-ended
    blocking: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    shared_capacity: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    moved_in_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


event.listen(AgreementUnit.__table__, "before_create", DDL("CREATE EXTENSION IF NOT EXISTS btree_gist").execute_if(dialect="postgresql"))
event.listen(AgreementUnit.__table__, "after_create", DDL(
    "ALTER TABLE agreement_units ADD CONSTRAINT ex_unit_overlap EXCLUDE USING gist (unit_id WITH =, "
    "daterange(occupancy_start, COALESCE(occupancy_end, 'infinity'::date), '[]') WITH &&) WHERE (blocking AND NOT shared_capacity)"
).execute_if(dialect="postgresql"))


class AgreementTenant(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "agreement_tenants"
    __table_args__ = (
        UniqueConstraint("agreement_id", "tenant_id", "role", name="uq_agreement_tenant"),
        # BR-AGR-003: never two primary tenants
        Index("uq_primary_tenant", "agreement_id", unique=True, postgresql_where=text("role = 'PRIMARY'"), sqlite_where=text("role = 'PRIMARY'")),
    )

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id")
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # PRIMARY CO_TENANT GUARANTOR AUTHORISED_CONTACT
    responsibilities: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)


class AgreementAmendment(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "agreement_amendments"
    __table_args__ = (UniqueConstraint("agreement_id", "amendment_no", name="uq_amendment_no"),)

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    amendment_no: Mapped[int] = mapped_column(Integer, nullable=False)
    from_version_id: Mapped[uuid.UUID] = _fk("agreement_versions.id")
    to_version_id: Mapped[Optional[uuid.UUID]] = _fk("agreement_versions.id", nullable=True)
    changes: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    impact: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False)  # PENDING APPROVED REJECTED


class AgreementFund(Base, UUIDMixin, TimestampMixin):
    """Confirmation that a deposit or advance rent arrived (BR-AGR-004). Payments and the deposit ledger replace it in Phase 3."""

    __tablename__ = "agreement_funds"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_fund_amount"),)

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # DEPOSIT ADVANCE
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    received_on: Mapped[date] = mapped_column(Date, nullable=False)
    reference: Mapped[str] = mapped_column(String(80), nullable=False)
    voided: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    void_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)


class RentalSchedule(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "rental_schedules"
    __table_args__ = (UniqueConstraint("agreement_id", name="uq_schedule_agreement"),)

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")


class RentalScheduleVersion(Base, UUIDMixin, TimestampMixin):
    """BR-PRC-001: a change adds a version; earlier versions stay readable."""

    __tablename__ = "rental_schedule_versions"
    __table_args__ = (UniqueConstraint("schedule_id", "version_no", name="uq_schedule_version"),)

    schedule_id: Mapped[uuid.UUID] = _fk("rental_schedules.id")
    agreement_version_id: Mapped[uuid.UUID] = _fk("agreement_versions.id")
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approved_by: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)


class ScheduleChargeLine(Base, UUIDMixin):
    """One amount for one charge, unit and date range. Increases, promotions and rent-free periods are lines of their own."""

    __tablename__ = "schedule_charge_lines"
    __table_args__ = (CheckConstraint("amount >= 0", name="ck_charge_amount"),)

    schedule_version_id: Mapped[uuid.UUID] = _fk("rental_schedule_versions.id")
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_id: Mapped[Optional[uuid.UUID]] = _fk("rentable_units.id", nullable=True)  # NULL = the whole agreement
    charge_code: Mapped[str] = mapped_column(String(30), nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)  # BASE ESCALATION PROMOTION RENT_FREE
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    daily_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    frequency: Mapped[str] = mapped_column(String(10), nullable=False)  # DAILY WEEKLY MONTHLY QUARTERLY ANNUAL
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    tax_code_id: Mapped[Optional[uuid.UUID]] = _fk("tax_codes.id", nullable=True)
