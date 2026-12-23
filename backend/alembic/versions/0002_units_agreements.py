"""Phase 2: units, agreements, rental schedules, move-in inspections (new tables only)

Revision ID: 0002_units_agreements
Revises: 0001_baseline
Create Date: 2026-12-23
"""
from alembic import op
from app.core.database import Base
from app.models import agreement, inspection, unit

revision = "0002_units_agreements"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def _tables():
    names = {m.__name__ for m in (agreement, inspection, unit)}
    return [m.local_table for m in Base.registry.mappers if m.class_.__module__ in names]


def upgrade() -> None:
    # Also creates the overlap constraint and the triggers that protect signed versions.
    Base.metadata.create_all(bind=op.get_bind(), tables=_tables(), checkfirst=True)


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind(), tables=_tables(), checkfirst=True)
