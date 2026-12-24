"""Phase 4: utilities, maintenance, expenses, renewals, terminations, move-outs (new tables only)

Revision ID: 0004_operations
Revises: 0003_billing_payments
Create Date: 2026-12-24
"""
from alembic import op
from app.core.database import Base
from app.models import expense, lease_end, maintenance, utility

revision = "0004_operations"
down_revision = "0003_billing_payments"
branch_labels = None
depends_on = None


def _tables():
    names = {m.__name__ for m in (expense, lease_end, maintenance, utility)}
    return [m.local_table for m in Base.registry.mappers if m.class_.__module__ in names]


def upgrade() -> None:
    # Also creates the triggers and indexes of these tables.
    Base.metadata.create_all(bind=op.get_bind(), tables=_tables(), checkfirst=True)


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind(), tables=_tables(), checkfirst=True)
