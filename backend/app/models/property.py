"""Property structure (SRS module PROP, Phase 1: properties and buildings; units come in Phase 2)."""
import uuid
from datetime import date
from typing import Any, Optional
from sqlalchemy import Boolean, Date, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, VersionMixin
from app.models.org import _fk


class PropertyType(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "property_types"

    code: Mapped[str] = mapped_column(String(25), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(80), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Property(Base, UUIDMixin, TimestampMixin, VersionMixin):
    __tablename__ = "properties"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_property_code"),)  # BR-PROP-001

    company_id: Mapped[uuid.UUID] = _fk("companies.id")
    branch_id: Mapped[uuid.UUID] = _fk("branches.id")
    property_type_id: Mapped[uuid.UUID] = _fk("property_types.id")
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    name_en: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    name_km: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    address: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    owner_entity: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    manager_user_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", nullable=True)
    floors: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    acquisition_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    registration_no: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(15), default="ACTIVE", nullable=False, index=True)  # ACTIVE INACTIVE


class Building(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "buildings"
    __table_args__ = (UniqueConstraint("property_id", "code", name="uq_building_code"),)

    property_id: Mapped[uuid.UUID] = _fk("properties.id")
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    floor_labels: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
