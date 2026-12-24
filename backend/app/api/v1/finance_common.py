"""Shared by the invoice, payment and deposit routers: scope, names and request plumbing."""
import uuid
from decimal import Decimal
from typing import Annotated, Any, Dict, Iterable, List, Optional
from fastapi.responses import Response
from pydantic import AfterValidator, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.exceptions import conflict
from app.models.agreement import RentalAgreement
from app.models.auth import ApprovalRequest, User
from app.models.property import Property
from app.models.tenant import Tenant
from app.services.common import deny_as_missing

Amount = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2), AfterValidator(lambda v: v.quantize(Decimal("0.01")))]
Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2), AfterValidator(lambda v: v.quantize(Decimal("0.01")))]
Currency3 = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Reason = Annotated[str, Field(min_length=3, max_length=1000)]


def in_scope(cu: CurrentUser, column: Any):
    return column.in_(select(Property.id).where(cu.property_filter()))


async def scoped(db: AsyncSession, cu: CurrentUser, model: Any, record_id: uuid.UUID, label: str, lock: bool = False) -> Any:
    """A record with a property_id that lies in the user's scope; anything else looks missing (BR-SEC-001)."""
    q = select(model).where(model.id == record_id, in_scope(cu, model.property_id))
    r = (await db.execute(q.with_for_update().execution_options(populate_existing=True) if lock else q)).scalar_one_or_none()
    if r is None:
        raise await deny_as_missing(db, cu, model.__name__, record_id, label)
    return r


async def labels(db: AsyncSession, rows: Iterable[Any]) -> List[Dict[str, Any]]:
    """Tenant, property and agreement names for rows that carry those ids."""
    rows = list(rows)

    def ids(name: str) -> set:
        return {x for x in (getattr(r, name, None) for r in rows) if x}

    tenants = {t.id: t for t in (await db.execute(select(Tenant).where(Tenant.id.in_(ids("tenant_id"))))).scalars()}
    props = {p.id: p for p in (await db.execute(select(Property).where(Property.id.in_(ids("property_id"))))).scalars()}
    agreements = dict((await db.execute(select(RentalAgreement.id, RentalAgreement.agreement_no).where(RentalAgreement.id.in_(ids("agreement_id"))))).tuples().all())
    out = []
    for r in rows:
        t, p = tenants.get(getattr(r, "tenant_id", None)), props.get(getattr(r, "property_id", None))
        out.append({"tenant_code": t.tenant_code if t else None, "tenant_en": t.name_en if t else None, "tenant_km": t.name_km if t else None, "property_code": p.code if p else None,
                    "property_en": p.name_en if p else None, "property_km": p.name_km if p else None, "agreement_no": agreements.get(getattr(r, "agreement_id", None))})
    return out


async def usernames(db: AsyncSession) -> Dict[Any, str]:
    return dict((await db.execute(select(User.id, User.username))).tuples().all())


async def pending_request(db: AsyncSession, entity_type: str, entity_id: Any) -> Optional[ApprovalRequest]:
    return (await db.execute(select(ApprovalRequest).where(ApprovalRequest.entity_type == entity_type, ApprovalRequest.entity_id == str(entity_id), ApprovalRequest.status == "PENDING").limit(1))).scalar_one_or_none()


async def nothing_pending(db: AsyncSession, entity_type: str, entity_id: Any) -> None:
    if await pending_request(db, entity_type, entity_id):
        raise conflict("REQUEST_PENDING", "Another request for this record is waiting for approval", "សំណើផ្សេងសម្រាប់កំណត់ត្រានេះកំពុងរង់ចាំការអនុម័ត")


def request_view(cu: CurrentUser, r: Optional[ApprovalRequest]) -> Optional[Dict[str, Any]]:
    if r is None:
        return None
    return {"id": str(r.id), "request_type": r.request_type, "reason": r.reason, "approver_roles": r.approver_roles, "amount": str(r.amount) if r.amount is not None else None,
            "can_decide": cu.has_permission("approvals", "approve") and bool(set(r.approver_roles) & set(cu.role_codes)) and r.requested_by != cu.id}


def pdf_response(data: bytes, name: str) -> Response:
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})
