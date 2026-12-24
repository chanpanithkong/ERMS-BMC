"""Import every model module here so Base.metadata sees all tables (used by create_all and Alembic)."""
from app.models import agreement, asset, auth, billing, document, expense, finance, inspection, lease_end, ledger, maintenance, messaging, org, portal, property, tenant, unit, utility  # noqa: F401
# __MODULE_MODEL_IMPORTS__
