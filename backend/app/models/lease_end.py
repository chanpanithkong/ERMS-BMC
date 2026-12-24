"""Renewal offers, notices, terminations, move-outs, closure (SRS modules REN and INS, Phase 4)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import Boolean, Date, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin
from app.models.org import _fk


class RenewalOffer(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "renewal_offers"
    __table_args__ = (
        UniqueConstraint("agreement_id", "offer_no", name="uq_offer_no"),
        Index("uq_open_offer", "agreement_id", unique=True, postgresql_where=text("status IN ('OFFERED', 'ACCEPTED')"), sqlite_where=text("status IN ('OFFERED', 'ACCEPTED')")),
    )

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    offer_no: Mapped[int] = mapped_column(Integer, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    rents: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False)  # [{unit_id, amount, before}]
    deposit_required: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    terms: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    valid_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="OFFERED", nullable=False)  # OFFERED ACCEPTED DECLINED WITHDRAWN CONVERTED
    response_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    responded_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    new_agreement_id: Mapped[Optional[uuid.UUID]] = _fk("rental_agreements.id", nullable=True)


class AgreementNotice(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "agreement_notices"

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    party: Mapped[str] = mapped_column(String(10), nullable=False)  # TENANT LANDLORD MUTUAL
    received_on: Mapped[date] = mapped_column(Date, nullable=False)
    intended_end: Mapped[date] = mapped_column(Date, nullable=False)
    days_required: Mapped[int] = mapped_column(Integer, nullable=False)
    days_given: Mapped[int] = mapped_column(Integer, nullable=False)
    compliant: Mapped[bool] = mapped_column(Boolean, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class TerminationRequest(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "termination_requests"
    __table_args__ = (Index("uq_open_termination", "agreement_id", unique=True, postgresql_where=text("status IN ('PENDING', 'APPROVED')"), sqlite_where=text("status IN ('PENDING', 'APPROVED')")),)

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    notice_id: Mapped[uuid.UUID] = _fk("agreement_notices.id")
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    fee_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    fee_basis: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    credit_unused_rent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # D-08
    impact: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    legal_review: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)  # V-01
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False)  # PENDING APPROVED REJECTED


class MoveOut(Base, UUIDMixin, TimestampMixin):
    """The hand-back of a unit. It frees the unit and ends the use of its meters by the tenant."""

    __tablename__ = "move_outs"
    __table_args__ = (UniqueConstraint("agreement_id", "unit_id", name="uq_move_out"),)

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    unit_id: Mapped[uuid.UUID] = _fk("rentable_units.id")
    inspection_id: Mapped[Optional[uuid.UUID]] = _fk("inspections.id", nullable=True)
    moved_out_on: Mapped[date] = mapped_column(Date, nullable=False)


class MoveOutWaiver(Base, UUIDMixin, TimestampMixin):
    """BR-INS-001: a mandatory step can be left out only with approval."""

    __tablename__ = "move_out_waivers"

    inspection_id: Mapped[uuid.UUID] = _fk("inspections.id")
    steps: Mapped[list[str]] = mapped_column(JSONType, nullable=False)  # KEYS READING ACKNOWLEDGEMENT
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False)


class AgreementClosure(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "agreement_closures"
    __table_args__ = (UniqueConstraint("agreement_id", name="uq_closure"),)

    agreement_id: Mapped[uuid.UUID] = _fk("rental_agreements.id")
    closed_on: Mapped[date] = mapped_column(Date, nullable=False)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
