"""Approval engine (BR-SEC-003): routing by role and limit, separation of duties, handlers per request type.

A module registers a handler with @on_decision("TYPE") and calls create_request(). The handler runs in the
deciding transaction with approved=True/False.
"""
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Awaitable, Callable, Dict, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.exceptions import conflict, forbidden, not_found
from app.core.rbac import APPROVER_CHAIN
from app.models.auth import ApprovalHistory, ApprovalLimit, ApprovalRequest, Notification, Role, UserRole
from app.models.property import Property
from app.services.common import audit, get_system_settings

LIMIT_TYPES: Dict[str, str] = {
    "RENT_DISCOUNT_PCT": "Rent discount (%)",
    "CREDIT_NOTE": "Credit note amount (USD)",
    "REFUND": "Refund amount (USD)",
    "DEPOSIT_DEDUCTION": "Deposit deduction amount (USD)",
    "EXPENSE": "Expense amount (USD)",
    "WRITE_OFF": "Write-off amount (USD)",
}

Handler = Callable[[AsyncSession, CurrentUser, ApprovalRequest, bool], Awaitable[None]]
_handlers: Dict[str, Handler] = {}


def on_decision(request_type: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        _handlers[request_type] = fn
        return fn

    return register


async def limit_for(db: AsyncSession, cu: CurrentUser, limit_type: str) -> Optional[Decimal]:
    """The user's own limit, else the highest of their roles. None = unlimited, 0 = no authority."""
    rows = (await db.execute(select(ApprovalLimit).where(ApprovalLimit.limit_type == limit_type))).scalars().all()
    own = [r for r in rows if r.user_id == cu.id]
    candidates = own or [r for r in rows if r.role_id in cu.role_ids]
    if not candidates:
        return Decimal("0")
    if any(c.amount is None for c in candidates):
        return None
    return max(c.amount for c in candidates)


async def notify_roles(db: AsyncSession, role_codes: list[str], title: str, message: str = "", href: str = "/", severity: str = "WARNING") -> None:
    """One notification per active holder of any of the roles."""
    users = (
        await db.execute(
            select(UserRole.user_id).join(Role, Role.id == UserRole.role_id)
            .where(Role.code.in_(role_codes), UserRole.status == "ACTIVE").distinct()
        )
    ).scalars().all()
    for uid in users:
        db.add(Notification(user_id=uid, severity=severity, title=title[:300], message=message, href=href))


async def create_request(
    db: AsyncSession, cu: CurrentUser, *, request_type: str, title: str, entity_type: str, entity_id: Any,
    approver_roles: list[str], payload: Optional[Dict[str, Any]] = None, reason: Optional[str] = None,
    limit_type: Optional[str] = None, amount: Optional[Decimal] = None, subject_user_id: Optional[uuid.UUID] = None,
    property_id: Optional[uuid.UUID] = None,
) -> ApprovalRequest:
    req = ApprovalRequest(
        request_type=request_type, title=title[:250], entity_type=entity_type, entity_id=str(entity_id), payload=payload or {},
        approver_roles=approver_roles, limit_type=limit_type, amount=amount, subject_user_id=subject_user_id,
        property_id=property_id, requested_by=cu.id, reason=reason, created_by=cu.id,
    )
    db.add(req)
    await db.flush()
    db.add(ApprovalHistory(request_id=req.id, user_id=cu.id, action="REQUESTED", comment=reason))
    await notify_roles(db, req.approver_roles, f"Approval needed: {req.title}", req.reason or "", "/approvals")
    await audit(db, cu, "approval.requested", "ApprovalRequest", req.id, new={"type": request_type, "title": title, "amount": amount}, reason=reason)
    return req


async def in_request_scope(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest) -> bool:
    if req.property_id is None:
        return True
    return (await db.execute(select(Property.id).where(Property.id == req.property_id, cu.property_filter()))).first() is not None


async def decide(db: AsyncSession, cu: CurrentUser, request_id: uuid.UUID, approve: bool, comment: Optional[str]) -> Dict[str, Any]:
    req = (await db.execute(select(ApprovalRequest).where(ApprovalRequest.id == request_id).with_for_update())).scalar_one_or_none()
    if req is None or not await in_request_scope(db, cu, req):
        raise not_found("Approval request")
    if req.status != "PENDING":
        raise conflict("INVALID_STATE_TRANSITION", "This request was already decided", "សំណើនេះត្រូវបានសម្រេចរួចហើយ")
    if not set(req.approver_roles) & set(cu.role_codes):
        raise forbidden("This request is waiting for: " + ", ".join(req.approver_roles), "APPROVAL_REQUIRED")
    if req.subject_user_id == cu.id:
        raise forbidden("You cannot approve your own access", "SOD_VIOLATION")
    self_approval = req.requested_by == cu.id
    if self_approval:
        # D-11: only the Owner, only while reduced separation of duties is on, and always flagged.
        if not (approve and "OWNER" in cu.role_codes and (await get_system_settings(db)).reduced_sod_mode):
            raise forbidden("You cannot decide a request you made", "SOD_VIOLATION")

    action = "APPROVED" if approve else "REJECTED"
    if approve and req.limit_type:
        limit = await limit_for(db, cu, req.limit_type)
        if limit is not None and (req.amount or 0) > limit:
            highest = max(APPROVER_CHAIN.index(r) for r in cu.role_codes if r in APPROVER_CHAIN)
            next_roles = APPROVER_CHAIN[highest + 1:highest + 2]
            if not next_roles:
                raise forbidden("The amount is above your approval limit", "LIMIT_EXCEEDED")
            req.approver_roles = next_roles
            action = "ROUTED"
            await notify_roles(db, req.approver_roles, f"Approval needed: {req.title}", req.reason or "", "/approvals")

    db.add(ApprovalHistory(request_id=req.id, user_id=cu.id, action=action, comment=comment, self_approved=self_approval))
    if action != "ROUTED":
        req.status, req.decided_by, req.decided_at = action, cu.id, datetime.now(timezone.utc)
        handler = _handlers.get(req.request_type)
        if handler:
            await handler(db, cu, req, approve)
        db.add(Notification(user_id=req.requested_by, title=f"{req.title}: {action.lower()}"[:300], message=comment or "", href="/approvals"))
    await audit(db, cu, f"approval.{action.lower()}", "ApprovalRequest", req.id,
                new={"type": req.request_type, "title": req.title, "amount": req.amount, "waiting_for": req.approver_roles if action == "ROUTED" else None},
                reason=comment)
    return {"id": str(req.id), "status": req.status, "outcome": action, "approver_roles": req.approver_roles}
