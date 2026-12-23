"""Tenant and customer management (SRS module TEN)."""
import uuid
from datetime import date
from typing import Any, Optional
from sqlalchemy import Boolean, Date, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin
from app.models.org import _fk


class Tenant(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "tenants"
    __table_args__ = (UniqueConstraint("company_id", "tenant_code", name="uq_tenant_code"),)  # BR-TEN-001

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    branch_id: Mapped[uuid.UUID] = _fk("branches.id")  # registering branch: gives scope until agreements exist
    tenant_code: Mapped[str] = mapped_column(String(30), nullable=False)
    tenant_type: Mapped[str] = mapped_column(String(10), nullable=False)  # INDIVIDUAL BUSINESS
    name_en: Mapped[str] = mapped_column(String(150), nullable=False, index=True)  # legal name for a business
    name_km: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    name_key: Mapped[str] = mapped_column(String(150), nullable=False, index=True)  # normalised, for duplicate search
    name_km_key: Mapped[Optional[str]] = mapped_column(String(150), nullable=True, index=True)
    trading_name_en: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    trading_name_km: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    registration_no: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    tax_identifier: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    gender: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    date_of_birth: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    nationality: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    preferred_lang: Mapped[str] = mapped_column(String(5), default="km", nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="PROSPECT", nullable=False, index=True)
    status_before_flag: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)


class TenantContact(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "tenant_contacts"

    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id", ondelete="CASCADE")
    contact_type: Mapped[str] = mapped_column(String(10), nullable=False)  # PHONE EMAIL MESSAGING
    label: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    value: Mapped[str] = mapped_column(String(150), nullable=False)
    value_key: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class TenantAddress(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "tenant_addresses"

    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id", ondelete="CASCADE")
    address_type: Mapped[str] = mapped_column(String(12), nullable=False)  # RESIDENTIAL BUSINESS BILLING
    address: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class TenantIdentification(Base, UUIDMixin, TimestampMixin):
    """BR-SEC-004: the number is encrypted; the keyed hash finds duplicates; only the mask is shown by default."""

    __tablename__ = "tenant_identifications"

    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id", ondelete="CASCADE")
    id_type: Mapped[str] = mapped_column(String(20), nullable=False)
    number_enc: Mapped[str] = mapped_column(Text, nullable=False)
    number_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    number_masked: Mapped[str] = mapped_column(String(60), nullable=False)
    issuing_country: Mapped[str] = mapped_column(String(60), nullable=False)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


class TenantRelationship(Base, UUIDMixin, TimestampMixin):
    """Emergency contacts, representatives, guarantors, co-tenants, occupants (linked to agreements in Phase 2)."""

    __tablename__ = "tenant_relationships"

    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id", ondelete="CASCADE")
    relation_type: Mapped[str] = mapped_column(String(20), nullable=False)
    related_tenant_id: Mapped[Optional[uuid.UUID]] = _fk("tenants.id", nullable=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class TenantNote(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "tenant_notes"

    tenant_id: Mapped[uuid.UUID] = _fk("tenants.id", ondelete="CASCADE")
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # NOTE COMPLAINT
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    note_date: Mapped[date] = mapped_column(Date, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="OPEN", nullable=False)  # OPEN RESOLVED
