"""Tenant portal accounts and online payments (Phase 6). Portal accounts are separate from staff users: they have no role and see one tenant."""
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import CheckConstraint, DateTime, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin
from app.models.org import _fk


class PortalAccount(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "portal_accounts"

    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id")
    email: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)  # lower case
    password_hash: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="INVITED", nullable=False)  # INVITED ACTIVE SUSPENDED
    failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class PortalToken(Base, UUIDMixin, TimestampMixin):
    """Session cookies and one-time links; only the hash is stored."""

    __tablename__ = "portal_tokens"

    account_id: Mapped[uuid.UUID] = _fk("portal_accounts.id", ondelete="CASCADE")
    purpose: Mapped[str] = mapped_column(String(10), nullable=False)  # SESSION INVITE RESET
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class OnlinePayment(Base, UUIDMixin, TimestampMixin):
    """An attempt to pay at the provider. The money counts only when the provider confirms it with a signed message."""

    __tablename__ = "online_payments"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_online_amount"),)

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id")
    account_id: Mapped[uuid.UUID] = _fk("portal_accounts.id")
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_ref: Mapped[Optional[str]] = mapped_column(String(120), nullable=True, index=True)
    checkout_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    invoices: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)  # [{invoice_id, invoice_no, amount}]
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False, index=True)  # PENDING PAID FAILED EXPIRED REVIEW CHECKED
    payment_id: Mapped[Optional[uuid.UUID]] = _fk("payments.id", nullable=True)
    note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    settled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class OnlinePaymentEvent(Base, UUIDMixin, TimestampMixin):
    """Every accepted message of the provider, once."""

    __tablename__ = "online_payment_events"
    __table_args__ = (UniqueConstraint("provider", "event_id", name="uq_online_event"),)

    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    event_id: Mapped[str] = mapped_column(String(120), nullable=False)
    online_payment_id: Mapped[Optional[uuid.UUID]] = _fk("online_payments.id", nullable=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
