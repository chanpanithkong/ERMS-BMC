import uuid
from typing import Optional
from fastapi import APIRouter, Depends
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.models.auth import ApprovalRequest, AuditLog, User
from app.models.property import Property, PropertyType
from app.models.tenant import Tenant
from app.schemas.common import ok
from app.services.common import row

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/summary")
async def dashboard_summary(branch_id: Optional[uuid.UUID] = None, cu: CurrentUser = Depends(require_permission("dashboard", "view")), db: AsyncSession = Depends(get_db)):
    """Figures the user may see, within their scope. Occupancy and income KPIs arrive with their modules (Phases 2-5)."""

    async def count(stmt) -> int:
        return (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0

    in_property = and_(cu.property_filter(), Property.branch_id == branch_id if branch_id else True)
    mine = and_(Tenant.branch_id.in_(cu.branch_ids()), Tenant.branch_id == branch_id if branch_id else True)
    kpis, charts = [], {}
    if cu.has_permission("properties", "view"):
        kpis.append({"key": "properties", "label": "Active Properties", "value": await count(select(Property.id).where(in_property, Property.status == "ACTIVE")), "href": "/properties"})
        q = select(PropertyType.name_en, PropertyType.name_km, func.count(Property.id)).join(Property, Property.property_type_id == PropertyType.id).where(in_property).group_by(PropertyType.id)
        charts["properties_by_type"] = [{"label_en": en, "label_km": km or en, "value": n} for en, km, n in (await db.execute(q)).all()]
    if cu.has_permission("tenants", "view"):
        kpis.append({"key": "tenants", "label": "Registered Tenants", "value": await count(select(Tenant.id).where(mine)), "href": "/tenants"})
        kpis.append({"key": "flagged", "label": "Flagged Tenants", "value": await count(select(Tenant.id).where(mine, Tenant.status == "FLAGGED")), "href": "/tenants"})
        q = select(Tenant.status, func.count(Tenant.id)).where(mine).group_by(Tenant.status)
        charts["tenants_by_status"] = [{"status": s, "value": n} for s, n in (await db.execute(q)).all()]
    if cu.has_permission("approvals", "view"):
        kpis.append({"key": "approvals", "label": "Pending Approvals", "value": await count(select(ApprovalRequest.id).where(ApprovalRequest.status == "PENDING")), "href": "/approvals"})
    if cu.has_permission("users", "view"):
        kpis.append({"key": "users", "label": "Active Users", "value": await count(select(User.id).where(User.status == "ACTIVE")), "href": "/users"})
    recent = []
    if cu.has_permission("audit", "view"):
        rows = (await db.execute(select(AuditLog).order_by(AuditLog.seq.desc()).limit(8))).scalars()
        recent = [row(a, "old_values", "new_values", "prev_hash", "row_hash") for a in rows]
    return ok({"kpis": kpis, "charts": charts, "recent_activity": recent})
