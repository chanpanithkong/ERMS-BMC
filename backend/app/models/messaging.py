"""Notification rules, templates and deliveries (SRS module NTF). The staff inbox itself is models.auth.Notification."""
import uuid
from datetime import datetime
from typing import Optional
from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin
from app.models.org import _fk


class NotificationTemplate(Base, UUIDMixin, TimestampMixin, VersionMixin):
    """FR-NTF-009: one text per event in both languages; {name} marks a merge field."""

    __tablename__ = "notification_templates"

    event: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    subject_en: Mapped[str] = mapped_column(String(200), nullable=False)
    subject_km: Mapped[str] = mapped_column(String(200), nullable=False)
    body_en: Mapped[str] = mapped_column(Text, nullable=False)
    body_km: Mapped[str] = mapped_column(Text, nullable=False)


class NotificationRule(Base, UUIDMixin, TimestampMixin, VersionMixin):
    """FR-NTF-011. Offsets are days from the date of the event (negative = before), or hours for waiting approvals."""

    __tablename__ = "notification_rules"

    event: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    offsets: Mapped[list[int]] = mapped_column(JSONType, default=list, nullable=False)
    channels: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)  # INAPP EMAIL SMS TELEGRAM
    to_tenant: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    staff_roles: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class NotificationDelivery(Base, UUIDMixin, TimestampMixin):
    """FR-NTF-010: one row per message, recipient and channel."""

    __tablename__ = "notification_deliveries"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_delivery_once"),)

    event: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    tenant_id: Mapped[Optional[uuid.UUID]] = _fk("tenants.id", nullable=True)
    user_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    property_id: Mapped[Optional[uuid.UUID]] = _fk("properties.id", nullable=True)
    address: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    language: Mapped[str] = mapped_column(String(2), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    href: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="QUEUED", nullable=False, index=True)  # QUEUED SENT DELIVERED FAILED
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    provider_ref: Mapped[Optional[str]] = mapped_column(String(120), nullable=True, index=True)


class MessagePreference(Base, UUIDMixin, TimestampMixin):
    """Alternative A1: a tenant can refuse messages that are not essential."""

    __tablename__ = "message_preferences"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_message_preference"),)

    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id")
    essential_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
