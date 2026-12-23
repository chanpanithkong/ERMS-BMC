"""Import every model module here so Base.metadata sees all tables (used by create_all and Alembic)."""
from app.models import agreement, auth, document, inspection, org, property, tenant, unit  # noqa: F401
# __MODULE_MODEL_IMPORTS__
