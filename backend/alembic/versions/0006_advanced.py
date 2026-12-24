"""Phase 6: notification rules and deliveries, tenant portal, online payments, asset rental (new tables only)

Revision ID: 0006_advanced
Revises: 0005_finance_reports
Create Date: 2026-12-24
"""
from alembic import op
from app.core.database import Base
from app.models import asset, messaging, portal

revision = "0006_advanced"
down_revision = "0005_finance_reports"
branch_labels = None
depends_on = None


def _tables():
    names = {m.__name__ for m in (asset, messaging, portal)}
    return [m.local_table for m in Base.registry.mappers if m.class_.__module__ in names]


def upgrade() -> None:
    # Also creates the triggers and indexes of these tables.
    Base.metadata.create_all(bind=op.get_bind(), tables=_tables(), checkfirst=True)


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind(), tables=_tables(), checkfirst=True)
