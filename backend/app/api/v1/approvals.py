"""Approvals inbox (PG-30)."""
import uuid
from typing import Literal, Optional
from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.models.auth import ApprovalHistory, ApprovalRequest, User
from app.models.property import Property
from app.schemas.common import StrictModel, ok
from app.services.approval_service import decide
from app.services.common import paginate, row

router = APIRouter(prefix="/approvals", tags=["Approvals"])


class Decision(StrictModel):
    comment: Optional[str] = Field(default=None, max_length=1000)


class Rejection(StrictModel):
    comment: str = Field(..., min_length=3, max_length=1000)


@router.get("")
async def list_approvals(
    status: Literal["PENDING", "APPROVED", "REJECTED", "CANCELLED", "ALL"] = "PENDING", page: int = 1, page_size: int = 25,
    cu: CurrentUser = Depends(require_permission("approvals", "view")), db: AsyncSession = Depends(get_db),
):
    stmt = select(ApprovalRequest).where(
        or_(ApprovalRequest.property_id.is_(None), ApprovalRequest.property_id.in_(select(Property.id).where(cu.property_filter())))
    ).order_by(ApprovalRequest.created_at.desc())
    if status != "ALL":
        stmt = stmt.where(ApprovalRequest.status == status)
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    ids = [r.id for r in rows]
    names = dict((await db.execute(select(User.id, User.username))).tuples().all())
    history: dict[uuid.UUID, list] = {}
    for h in (await db.execute(select(ApprovalHistory).where(ApprovalHistory.request_id.in_(ids)).order_by(ApprovalHistory.created_at))).scalars():
        history.setdefault(h.request_id, []).append({**row(h, "id", "request_id", "user_id"), "username": names.get(h.user_id)})
    can_act = cu.has_permission("approvals", "approve")
    return ok(
        [
            {
                **row(r), "requested_by_name": names.get(r.requested_by), "decided_by_name": names.get(r.decided_by), "history": history.get(r.id, []),
                "can_decide": can_act and r.status == "PENDING" and bool(set(r.approver_roles) & set(cu.role_codes)) and cu.id != r.subject_user_id,
            }
            for r in rows
        ],
        page=page, page_size=page_size, total=total,
    )


@router.post("/{request_id}/approve")
async def approve(request_id: uuid.UUID, payload: Decision, cu: CurrentUser = Depends(require_permission("approvals", "approve")), db: AsyncSession = Depends(get_db)):
    """AT-AUTH-03: above the user's limit the request moves to the next approver and stays pending (outcome ROUTED)."""
    result = await decide(db, cu, request_id, True, payload.comment)
    await db.commit()
    return ok(result)


@router.post("/{request_id}/reject")
async def reject(request_id: uuid.UUID, payload: Rejection, cu: CurrentUser = Depends(require_permission("approvals", "reject")), db: AsyncSession = Depends(get_db)):
    result = await decide(db, cu, request_id, False, payload.comment)
    await db.commit()
    return ok(result)
