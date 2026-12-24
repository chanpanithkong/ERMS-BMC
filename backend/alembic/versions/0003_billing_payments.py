"""Phase 3: ledger, invoices, payments, receipts, deposits (new tables only)

Revision ID: 0003_billing_payments
Revises: 0002_units_agreements
Create Date: 2026-12-23
"""
from alembic import op
from app.core.database import Base
from app.models import billing, finance

revision = "0003_billing_payments"
down_revision = "0002_units_agreements"
branch_labels = None
depends_on = None


def _tables():
    names = {m.__name__ for m in (billing, finance)}
    return [m.local_table for m in Base.registry.mappers if m.class_.__module__ in names]


def upgrade() -> None:
    # Also creates the triggers that protect posted journals and issued invoices.
    Base.metadata.create_all(bind=op.get_bind(), tables=_tables(), checkfirst=True)


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind(), tables=_tables(), checkfirst=True)
