"""Phase 5: bank statements, reconciliations, journal exports, report files (new tables only)

Revision ID: 0005_finance_reports
Revises: 0004_operations
Create Date: 2026-12-24
"""
from alembic import op
from app.core.database import Base
from app.models import ledger

revision = "0005_finance_reports"
down_revision = "0004_operations"
branch_labels = None
depends_on = None


def _tables():
    names = {m.__name__ for m in (ledger,)}
    return [m.local_table for m in Base.registry.mappers if m.class_.__module__ in names]


def upgrade() -> None:
    # Also creates the triggers and indexes of these tables.
    Base.metadata.create_all(bind=op.get_bind(), tables=_tables(), checkfirst=True)


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind(), tables=_tables(), checkfirst=True)
