"""Document management (SRS module DOC)."""
import uuid
from datetime import date, datetime
from typing import Optional
from sqlalchemy import Boolean, Date, DateTime, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin, utc_now
from app.models.org import _fk


class DocumentCategory(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "document_categories"

    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(100), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    classification: Mapped[str] = mapped_column(String(12), default="INTERNAL", nullable=False)  # RESTRICTED CONFIDENTIAL INTERNAL
    retention_months: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # NULL = keep
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Attachment(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "attachments"

    entity_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # COMPANY PROPERTY TENANT ...
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    category_id: Mapped[uuid.UUID] = _fk("document_categories.id")
    classification: Mapped[str] = mapped_column(String(12), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    document_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    legal_hold: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    delete_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class DocumentVersion(Base, UUIDMixin):
    """The stored file is encrypted; object_key is internal and never sent to clients."""

    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("attachment_id", "version_no", name="uq_document_version"),)

    attachment_id: Mapped[uuid.UUID] = _fk("attachments.id")
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    file_name: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    scan_status: Mapped[str] = mapped_column(String(15), nullable=False)  # CLEAN NOT_SCANNED
    storage_backend: Mapped[str] = mapped_column(String(20), nullable=False)
    object_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    uploaded_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class DocumentAccessLog(Base, UUIDMixin):
    __tablename__ = "document_access_logs"

    attachment_id: Mapped[uuid.UUID] = _fk("attachments.id")
    user_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    action: Mapped[str] = mapped_column(String(15), nullable=False)  # UPLOAD VIEW DOWNLOAD REPLACE DELETE DENIED
    version_no: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)
