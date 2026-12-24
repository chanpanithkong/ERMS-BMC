import uuid
from datetime import date, timedelta
from typing import Any, Literal, Optional
from fastapi import APIRouter, Depends
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.reports import Filters, company_of
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import forbidden, not_found
from app.models.agreement import AgreementUnit, RentalAgreement
from app.models.auth import ApprovalRequest, AuditLog, User
from app.models.property import Property, PropertyType
from app.models.tenant import Tenant
from app.models.unit import RentableUnit
from app.schemas.common import ok
from app.services import dashboards
from app.services.common import row
from app.services.agreement_service import EXPIRY_ALERT_DAYS
from app.services.report_base import Ctx
from app.services.tenant_service import tenant_filter

router = APIRouter(tags=["Dashboard"])


@router.get("/dashboard/summary")
async def dashboard_summary(branch_id: Optional[uuid.UUID] = None, cu: CurrentUser = Depends(require_permission("dashboard", "view")), db: AsyncSession = Depends(get_db)):
    """Counts for users without a dashboard of their own. Money figures are on /dashboards/{type}, each with its definition."""

    async def count(stmt) -> int:
        return (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0

    in_property = and_(cu.property_filter(), Property.branch_id == branch_id if branch_id else True)
    mine = and_(tenant_filter(cu), Tenant.branch_id == branch_id if branch_id else True)
    kpis, charts = [], {}
    if cu.has_permission("properties", "view"):
        kpis.append({"key": "properties", "label": "Active Properties", "value": await count(select(Property.id).where(in_property, Property.status == "ACTIVE")), "href": "/properties"})
        q = select(PropertyType.name_en, PropertyType.name_km, func.count(Property.id)).join(Property, Property.property_type_id == PropertyType.id).where(in_property).group_by(PropertyType.id)
        charts["properties_by_type"] = [{"label_en": en, "label_km": km or en, "value": n} for en, km, n in (await db.execute(q)).all()]
    within = select(Property.id).where(in_property)
    if cu.has_permission("units", "view"):
        q = select(RentableUnit.status, func.count(RentableUnit.id)).where(RentableUnit.property_id.in_(within), RentableUnit.status != "RETIRED").group_by(RentableUnit.status)
        by_status = dict((await db.execute(q)).tuples().all())
        charts["units_by_status"] = [{"status": s, "value": n} for s, n in by_status.items()]
        total, let = sum(by_status.values()), by_status.get("OCCUPIED", 0)
        kpis.append({"key": "vacant", "label": "Available Units", "value": by_status.get("AVAILABLE", 0), "href": "/units?status=AVAILABLE"})
        # Occupied units out of all units that are not retired.
        kpis.append({"key": "occupancy", "label": "Occupancy", "value": f"{round(let * 100 / total) if total else 0}%", "href": "/units?status=OCCUPIED"})
    if cu.has_permission("agreements", "view"):
        mine_a = and_(RentalAgreement.property_id.in_(within), RentalAgreement.status == "ACTIVE")
        kpis.append({"key": "agreements", "label": "Active Agreements", "value": await count(select(RentalAgreement.id).where(mine_a)), "href": "/agreements?status=ACTIVE"})
        kpis.append({"key": "expiring", "label": "Ending within 60 days", "value": await count(select(RentalAgreement.id).where(mine_a, RentalAgreement.end_date >= date.today(), RentalAgreement.end_date <= date.today() + timedelta(days=EXPIRY_ALERT_DAYS))), "href": "/agreements?flag=EXPIRING"})
    if cu.has_permission("inspections", "view"):
        waiting = select(AgreementUnit.id).join(RentalAgreement, RentalAgreement.id == AgreementUnit.agreement_id).where(
            RentalAgreement.property_id.in_(within), RentalAgreement.status.in_(("SCHEDULED", "ACTIVE")), AgreementUnit.moved_in_on.is_(None), RentalAgreement.start_date <= date.today() + timedelta(days=30))
        kpis.append({"key": "move_ins", "label": "Upcoming Move-ins", "value": await count(waiting), "href": "/inspections"})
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


@router.get("/dashboards")
async def my_dashboards(cu: CurrentUser = Depends(require_permission("dashboard", "view"))):
    return ok(dashboards.boards(cu))


def _plain(v: Any) -> Any:
    if isinstance(v, tuple):
        return {"en": v[0], "km": v[1]}
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v if v is None or isinstance(v, (bool, int, str)) else v.isoformat() if isinstance(v, date) else str(v)


@router.get("/dashboards/{board}")
async def get_dashboard(board: Literal["management", "property", "cashier"], date_from: Optional[date] = None, date_to: Optional[date] = None, branch_id: Optional[uuid.UUID] = None, property_id: Optional[uuid.UUID] = None, currency: Optional[Literal["USD", "KHR"]] = None,
                        cu: CurrentUser = Depends(require_permission("dashboard", "view")), db: AsyncSession = Depends(get_db)):
    """FR-DSH-001..006: the same functions as the reports, so both show the same figures."""
    if board not in dashboards.boards(cu):
        raise forbidden("This dashboard is not for your role")
    f = Filters(date_from=date_from, date_to=date_to, branch_id=branch_id, property_id=property_id)
    c = await Ctx(db, cu, await company_of(db, cu, None), f, dashboards.frame(dashboards.ACCESS[board])).load()
    if property_id and property_id not in c.properties:
        raise not_found("Property")
    return ok(_plain(await dashboards.build(c, board, currency)))
