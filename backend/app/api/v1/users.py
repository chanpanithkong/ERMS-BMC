"""Users, roles, scope, approval limits, access review (FR-AUTH-004..008, 013)."""
import uuid
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import EmailStr, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import USER_LOAD, CurrentUser, require_permission, session_alive
from app.core.exceptions import conflict, forbidden, not_found, unprocessable
from app.core.rbac import FINANCIAL_MODULES, MODULES, PERMISSION_FLAGS, is_financial
from app.models.auth import AccessReview, ApprovalLimit, ApprovalRequest, Role, RolePermission, User, UserPropertyAccess, UserRole, UserSession
from app.models.base import as_utc, utc_now
from app.models.org import Branch, Company
from app.models.property import Property
from app.schemas.common import Code, Phone, StrictModel, ok
from app.services.approval_service import LIMIT_TYPES, create_request, on_decision
from app.services.common import apply_changes, audit, log_export, row
from app.services.export_service import render_excel_workbook
from app.services.user_service import needs_approval, revoke_sessions, role_flags, send_link

router = APIRouter(tags=["Users & Access Control"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ScopeItem(StrictModel):
    scope_type: Literal["COMPANY", "BRANCH", "PROPERTY"]
    scope_id: uuid.UUID


class UserCreate(StrictModel):
    username: str = Field(..., min_length=3, max_length=50, pattern=r"^[a-zA-Z0-9._-]+$")
    email: EmailStr
    full_name_en: str = Field(..., min_length=2, max_length=120)
    full_name_km: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[Phone] = None
    preferred_lang: Literal["en", "km"] = "en"
    role_ids: List[uuid.UUID] = Field(default_factory=list, max_length=11)
    scopes: List[ScopeItem] = Field(default_factory=list, max_length=500)


class UserUpdate(StrictModel):
    email: Optional[EmailStr] = None
    full_name_en: Optional[str] = Field(default=None, min_length=2, max_length=120)
    full_name_km: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[Phone] = None


class ReasonBody(StrictModel):
    reason: str = Field(..., min_length=3, max_length=500)


class GrantBody(StrictModel):
    role_id: uuid.UUID
    reason: Optional[str] = Field(default=None, max_length=500)


class ScopesBody(StrictModel):
    scopes: List[ScopeItem] = Field(..., max_length=500)


class PermissionItem(StrictModel):
    module: Literal[tuple(MODULES)]  # type: ignore[valid-type]
    can_view: bool = False
    can_create: bool = False
    can_update: bool = False
    can_delete: bool = False
    can_approve: bool = False
    can_reject: bool = False
    can_process: bool = False
    can_reverse: bool = False
    can_cancel: bool = False
    can_export: bool = False
    can_manage: bool = False


class RoleCreate(StrictModel):
    code: Code
    name_en: str = Field(..., min_length=2, max_length=80)
    name_km: Optional[str] = Field(default=None, max_length=80)
    description: Optional[str] = Field(default=None, max_length=500)


class RoleUpdate(StrictModel):
    name_en: Optional[str] = Field(default=None, min_length=2, max_length=80)
    name_km: Optional[str] = Field(default=None, max_length=80)
    description: Optional[str] = Field(default=None, max_length=500)
    mfa_required: Optional[bool] = None


class RolePermissionsBody(StrictModel):
    permissions: List[PermissionItem]


class LimitBody(StrictModel):
    role_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None
    limit_type: Literal[tuple(LIMIT_TYPES)]  # type: ignore[valid-type]
    amount: Optional[Decimal] = Field(default=None, ge=0, max_digits=18, decimal_places=2)  # null = unlimited

    @model_validator(mode="after")
    def _one_target(self):
        if (self.role_id is None) == (self.user_id is None):
            raise ValueError("Give either role_id or user_id")
        if self.limit_type.endswith("_PCT") and self.amount is not None and self.amount > 100:
            raise ValueError("A percentage limit cannot be above 100")
        return self


class ReviewBody(StrictModel):
    comment: Optional[str] = Field(default=None, max_length=1000)


async def _user(db: AsyncSession, user_id: uuid.UUID) -> User:
    u = (await db.execute(select(User).options(USER_LOAD).where(User.id == user_id).execution_options(populate_existing=True))).scalar_one_or_none()
    if u is None:
        raise not_found("User")
    return u


async def _role(db: AsyncSession, role_id: uuid.UUID) -> Role:
    r = (
        await db.execute(select(Role).options(selectinload(Role.permissions)).where(Role.id == role_id).execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if r is None:
        raise not_found("Role")
    return r


def _not_self(cu: CurrentUser, user_id: uuid.UUID) -> None:
    if cu.id == user_id:
        raise forbidden("You cannot change your own access", "SOD_VIOLATION")


def _serialize(u: User, scopes: list[dict]) -> Dict[str, Any]:
    return {
        "id": str(u.id), "username": u.username, "email": u.email, "full_name_en": u.full_name_en, "full_name_km": u.full_name_km,
        "phone": u.phone, "status": u.status, "mfa_enabled": u.mfa_enabled,
        "last_login_at": as_utc(u.last_login_at).isoformat() if u.last_login_at else None,
        "roles": [{"grant_id": str(g.id), "role_id": str(g.role_id), "code": g.role.code, "name_en": g.role.name_en, "name_km": g.role.name_km, "status": g.status}
                  for g in sorted(u.role_grants, key=lambda g: g.role.code)],
        "scopes": scopes,
    }


async def _scope_labels(db: AsyncSession) -> Dict[uuid.UUID, list[dict]]:
    names = {c.id: c.code for c in (await db.execute(select(Company))).scalars()}
    names |= {b.id: b.code for b in (await db.execute(select(Branch))).scalars()}
    names |= dict((await db.execute(select(Property.id, Property.code))).tuples().all())
    out: Dict[uuid.UUID, list[dict]] = {}
    for a in (await db.execute(select(UserPropertyAccess))).scalars():
        out.setdefault(a.user_id, []).append({"scope_type": a.scope_type, "scope_id": str(a.scope_id), "code": names.get(a.scope_id, "?")})
    return out


async def _set_scopes(db: AsyncSession, user_id: uuid.UUID, scopes: List[ScopeItem]) -> None:
    models = {"COMPANY": Company, "BRANCH": Branch, "PROPERTY": Property}
    wanted = {(s.scope_type, s.scope_id) for s in scopes}
    for kind, model in models.items():
        ids = {i for t, i in wanted if t == kind}
        found = set((await db.execute(select(model.id).where(model.id.in_(ids)))).scalars()) if ids else set()
        if ids - found:
            raise unprocessable("INVALID_SCOPE", f"Unknown {kind.lower()} in the access list")
    for a in (await db.execute(select(UserPropertyAccess).where(UserPropertyAccess.user_id == user_id))).scalars().all():
        if (a.scope_type, a.scope_id) in wanted:
            wanted.discard((a.scope_type, a.scope_id))
        else:
            await db.delete(a)
    db.add_all(UserPropertyAccess(user_id=user_id, scope_type=t, scope_id=i) for t, i in wanted)


async def _grant(db: AsyncSession, cu: CurrentUser, user: User, role: Role, reason: Optional[str]) -> UserRole:
    pending = needs_approval(role_flags(role), cu.permissions)
    grant = UserRole(user_id=user.id, role_id=role.id, status="PENDING" if pending else "ACTIVE", granted_by=cu.id)
    db.add(grant)
    await db.flush()
    await audit(db, cu, "user.role_granted", "User", user.id, new={"role": role.code, "status": grant.status}, reason=reason)
    if pending:
        await create_request(db, cu, request_type="ROLE_GRANT", title=f"Role {role.name_en} for {user.username}", entity_type="UserRole",
                             entity_id=grant.id, approver_roles=["GM", "OWNER"], reason=reason, subject_user_id=user.id,
                             payload={"username": user.username, "role": role.code,
                                      "financial": sorted({m for m, f in role_flags(role) if is_financial(m, f)})})
    return grant


@on_decision("ROLE_GRANT")
async def _decide_grant(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    grant = await db.get(UserRole, uuid.UUID(req.entity_id))
    if grant is None:
        return
    if approved:
        grant.status, grant.approved_by = "ACTIVE", cu.id
    else:
        await db.delete(grant)
    await audit(db, cu, "user.role_activated" if approved else "user.role_rejected", "User", grant.user_id, new={"role": req.payload.get("role")})


# ------------------------------------------------------------------------------------- users
@router.get("/users")
async def list_users(cu: CurrentUser = Depends(require_permission("users", "view")), db: AsyncSession = Depends(get_db)):
    users = (await db.execute(select(User).options(USER_LOAD).order_by(User.username))).scalars().all()
    scopes = await _scope_labels(db)
    return ok([_serialize(u, scopes.get(u.id, [])) for u in users], total=len(users))


@router.post("/users", status_code=201)
async def create_user(payload: UserCreate, cu: CurrentUser = Depends(require_permission("users", "create")), db: AsyncSession = Depends(get_db)):
    dup = (
        await db.execute(select(User.id).where(or_(func.lower(User.username) == payload.username.lower(), func.lower(User.email) == payload.email.lower())))
    ).first()
    if dup:
        raise conflict("DUPLICATE_USER", "Username or e-mail already exists", "ឈ្មោះអ្នកប្រើ ឬអ៊ីមែលមានរួចហើយ")
    user = User(**payload.model_dump(exclude={"role_ids", "scopes"}), created_by=cu.id)
    db.add(user)
    await db.flush()
    await _set_scopes(db, user.id, payload.scopes)
    await audit(db, cu, "user.created", "User", user.id, new=payload.model_dump())
    for role_id in dict.fromkeys(payload.role_ids):
        await _grant(db, cu, user, await _role(db, role_id), None)
    delivery = await send_link(db, user, "INVITE")
    return ok({"id": str(user.id), "username": user.username, "invitation": delivery})


@router.patch("/users/{user_id}")
async def update_user(user_id: uuid.UUID, payload: UserUpdate, cu: CurrentUser = Depends(require_permission("users", "update")), db: AsyncSession = Depends(get_db)):
    user = await _user(db, user_id)
    values = payload.model_dump(exclude_unset=True)
    for k in ("email", "full_name_en"):
        if k in values and values[k] is None:
            values.pop(k)
    if "email" in values:
        taken = (await db.execute(select(User.id).where(func.lower(User.email) == values["email"].lower(), User.id != user_id))).first()
        if taken:
            raise conflict("DUPLICATE_USER", "E-mail already exists")
    old, new = apply_changes(user, values)
    await audit(db, cu, "user.updated", "User", user.id, old=old, new=new)
    await db.commit()
    return ok({"id": str(user.id)})


@router.post("/users/{user_id}/deactivate")
async def deactivate_user(user_id: uuid.UUID, payload: ReasonBody, cu: CurrentUser = Depends(require_permission("users", "update")), db: AsyncSession = Depends(get_db)):
    _not_self(cu, user_id)
    user = await _user(db, user_id)
    if user.status == "INACTIVE":
        raise conflict("INVALID_STATE_TRANSITION", "The user is already inactive")
    old = user.status
    user.status = "INACTIVE"
    await revoke_sessions(db, user.id, "USER_DEACTIVATED")
    await audit(db, cu, "user.deactivated", "User", user.id, old={"status": old}, new={"status": "INACTIVE"}, reason=payload.reason)
    await db.commit()
    return ok({"id": str(user.id), "status": user.status})


@router.post("/users/{user_id}/reactivate")
async def reactivate_user(user_id: uuid.UUID, payload: ReasonBody, cu: CurrentUser = Depends(require_permission("users", "update")), db: AsyncSession = Depends(get_db)):
    _not_self(cu, user_id)
    user = await _user(db, user_id)
    if user.status != "INACTIVE":
        raise conflict("INVALID_STATE_TRANSITION", "Only an inactive user can be reactivated")
    user.status = "ACTIVE" if user.password_hash else "INVITED"
    await audit(db, cu, "user.reactivated", "User", user.id, new={"status": user.status}, reason=payload.reason)
    await db.commit()
    return ok({"id": str(user.id), "status": user.status})


@router.post("/users/{user_id}/invite")
async def resend_invitation(user_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("users", "create")), db: AsyncSession = Depends(get_db)):
    user = await _user(db, user_id)
    if user.status != "INVITED":
        raise conflict("INVALID_STATE_TRANSITION", "The user has already activated the account")
    await audit(db, cu, "user.invited", "User", user.id)
    return ok({"invitation": await send_link(db, user, "INVITE")})


@router.put("/users/{user_id}/scopes")
async def set_user_scopes(user_id: uuid.UUID, payload: ScopesBody, cu: CurrentUser = Depends(require_permission("users", "update")), db: AsyncSession = Depends(get_db)):
    _not_self(cu, user_id)
    user = await _user(db, user_id)
    before = (await _scope_labels(db)).get(user.id, [])
    await _set_scopes(db, user.id, payload.scopes)
    await audit(db, cu, "user.scope_changed", "User", user.id, old={"scopes": before}, new=payload.model_dump())
    await db.commit()
    return ok({"id": str(user.id)})


@router.post("/users/{user_id}/roles", status_code=201)
async def grant_role(user_id: uuid.UUID, payload: GrantBody, cu: CurrentUser = Depends(require_permission("users", "update")), db: AsyncSession = Depends(get_db)):
    if cu.id == user_id:  # BR-SEC-002: rejected and logged
        await audit(db, cu, "user.self_grant_blocked", "User", cu.id, new={"role_id": payload.role_id})
        await db.commit()
        raise forbidden("You cannot grant a role to yourself", "SOD_VIOLATION")
    user = await _user(db, user_id)
    role = await _role(db, payload.role_id)
    if any(g.role_id == role.id for g in user.role_grants):
        raise conflict("DUPLICATE_GRANT", "The user already has this role or it is waiting for approval")
    grant = await _grant(db, cu, user, role, payload.reason)
    await db.commit()
    return ok({"grant_id": str(grant.id), "status": grant.status})


@router.delete("/users/{user_id}/roles/{role_id}")
async def remove_role(user_id: uuid.UUID, role_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("users", "update")), db: AsyncSession = Depends(get_db)):
    _not_self(cu, user_id)
    grant = (await db.execute(select(UserRole).options(selectinload(UserRole.role)).where(UserRole.user_id == user_id, UserRole.role_id == role_id))).scalar_one_or_none()
    if grant is None:
        raise not_found("Role grant")
    if grant.status == "ACTIVE" and grant.role.code == "OWNER":
        others = (await db.execute(
            select(func.count(UserRole.id)).join(User, User.id == UserRole.user_id)
            .where(UserRole.role_id == role_id, UserRole.status == "ACTIVE", UserRole.user_id != user_id, User.status == "ACTIVE"))).scalar()
        if not others:
            raise conflict("LAST_OWNER", "At least one active Business Owner is required")
    for r in (await db.execute(select(ApprovalRequest).where(ApprovalRequest.entity_id == str(grant.id), ApprovalRequest.status == "PENDING"))).scalars():
        r.status = "CANCELLED"
    await audit(db, cu, "user.role_removed", "User", user_id, old={"role": grant.role.code, "status": grant.status})
    await db.delete(grant)
    await db.commit()
    return ok({"removed": True})


@router.get("/users/{user_id}/sessions")
async def user_sessions(user_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("users", "update")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None)).order_by(UserSession.created_at.desc()))).scalars().all()
    return ok([row(r, "revoked_at", "revoke_reason") for r in rows if session_alive(r, utc_now())])


@router.post("/users/{user_id}/sessions/revoke")
async def revoke_user_sessions(user_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("users", "update")), db: AsyncSession = Depends(get_db)):
    await _user(db, user_id)
    await revoke_sessions(db, user_id, "REVOKED_BY_ADMIN")
    await audit(db, cu, "session.revoked_all", "User", user_id)
    await db.commit()
    return ok({"revoked": True})


# ------------------------------------------------------------------------------------- roles
@router.get("/roles")
async def list_roles(cu: CurrentUser = Depends(require_permission("roles", "view")), db: AsyncSession = Depends(get_db)):
    roles = (await db.execute(select(Role).options(selectinload(Role.permissions)).order_by(Role.is_system.desc(), Role.name_en))).scalars().all()
    order = {m: i for i, m in enumerate(MODULES)}
    return ok([
        {"id": str(r.id), "code": r.code, "name_en": r.name_en, "name_km": r.name_km, "description": r.description, "is_system": r.is_system,
         "mfa_required": r.mfa_required,
         "permissions": [{"module": p.module, "financial": p.module in FINANCIAL_MODULES, **{f: getattr(p, f) for f in PERMISSION_FLAGS}}
                         for p in sorted(r.permissions, key=lambda p: order.get(p.module, 999))]}
        for r in roles
    ])


@router.post("/roles", status_code=201)
async def create_role(payload: RoleCreate, cu: CurrentUser = Depends(require_permission("roles", "create")), db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(Role.id).where(Role.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", "Role code already exists")
    role = Role(**payload.model_dump(), is_system=False, created_by=cu.id)
    role.permissions = [RolePermission(module=m) for m in MODULES]
    db.add(role)
    await audit(db, cu, "role.created", "Role", role.id, new=payload.model_dump())
    await db.commit()
    return ok({"id": str(role.id), "code": role.code})


@router.patch("/roles/{role_id}")
async def update_role(role_id: uuid.UUID, payload: RoleUpdate, cu: CurrentUser = Depends(require_permission("roles", "update")), db: AsyncSession = Depends(get_db)):
    role = await _role(db, role_id)
    old, new = apply_changes(role, {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None or k not in ("name_en", "mfa_required")})
    await audit(db, cu, "role.updated", "Role", role.id, old=old, new=new)
    await db.commit()
    return ok({"id": str(role.id)})


def _set_flags(role: Role, flags: list, value: bool) -> None:
    by_module = {p.module: p for p in role.permissions}
    for module, flag in flags:
        if module not in by_module:
            by_module[module] = RolePermission(module=module, **dict.fromkeys(PERMISSION_FLAGS, False))
            role.permissions.append(by_module[module])
        setattr(by_module[module], flag, value)


@router.put("/roles/{role_id}/permissions")
async def set_role_permissions(role_id: uuid.UUID, payload: RolePermissionsBody, cu: CurrentUser = Depends(require_permission("roles", "update")), db: AsyncSession = Depends(get_db)):
    """Removals apply at once. Additions the editor does not hold, or financial ones, wait for Owner/GM (FR-AUTH-008)."""
    role = await _role(db, role_id)
    sent = {i.module for i in payload.permissions}
    current = {(m, f) for m, f in role_flags(role) if m in sent}
    wanted = {(i.module, f) for i in payload.permissions for f in PERMISSION_FLAGS if getattr(i, f)}
    added, removed = wanted - current, current - wanted
    if added and role.id in cu.role_ids:
        await audit(db, cu, "role.self_grant_blocked", "Role", role.id, new={"added": sorted(added)})
        await db.commit()
        raise forbidden("You cannot add permissions to a role you hold", "SOD_VIOLATION")
    waiting = sorted(a for a in added if needs_approval([a], cu.permissions))
    now = sorted(added - set(waiting))
    _set_flags(role, now, True)
    _set_flags(role, list(removed), False)
    if now or removed:
        await audit(db, cu, "role.permissions_changed", "Role", role.id, old={"removed": sorted(removed)}, new={"added": now})
    if waiting:
        await create_request(db, cu, request_type="ROLE_PERMISSION", title=f"New permissions for role {role.name_en}", entity_type="Role",
                             entity_id=role.id, approver_roles=["GM", "OWNER"], payload={"role": role.code, "add": waiting})
    await db.commit()
    return ok({"applied": len(now) + len(removed), "pending": [f"{m}.{f[4:]}" for m, f in waiting]})


@on_decision("ROLE_PERMISSION")
async def _decide_role_permission(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    role = await _role(db, uuid.UUID(req.entity_id))
    if approved:
        if role.id in cu.role_ids:
            raise forbidden("You cannot approve permissions for a role you hold", "SOD_VIOLATION")
        _set_flags(role, req.payload["add"], True)
        await audit(db, cu, "role.permissions_changed", "Role", role.id, new={"added": req.payload["add"]})


# --------------------------------------------------------------------------- approval limits
@router.get("/approval-limits")
async def list_limits(cu: CurrentUser = Depends(require_permission("approval_limits", "view")), db: AsyncSession = Depends(get_db)):
    roles = dict((await db.execute(select(Role.id, Role.name_en))).tuples().all())
    users = dict((await db.execute(select(User.id, User.username))).tuples().all())
    rows = (await db.execute(select(ApprovalLimit).order_by(ApprovalLimit.limit_type))).scalars().all()
    return ok({
        "types": [{"code": k, "label": v} for k, v in LIMIT_TYPES.items()],
        "items": [{**row(r), "target": roles.get(r.role_id) or users.get(r.user_id), "target_type": "ROLE" if r.role_id else "USER"} for r in rows],
    })


@router.put("/approval-limits")
async def set_limit(payload: LimitBody, cu: CurrentUser = Depends(require_permission("approval_limits", "update")), db: AsyncSession = Depends(get_db)):
    if payload.user_id:
        _not_self(cu, payload.user_id)
        await _user(db, payload.user_id)
    else:
        await _role(db, payload.role_id)
    limit = (
        await db.execute(select(ApprovalLimit).where(ApprovalLimit.limit_type == payload.limit_type, ApprovalLimit.role_id == payload.role_id, ApprovalLimit.user_id == payload.user_id))
    ).scalar_one_or_none()
    old = {"amount": limit.amount} if limit else None
    if limit is None:
        limit = ApprovalLimit(**payload.model_dump(), created_by=cu.id)
        db.add(limit)
    limit.amount = payload.amount
    await audit(db, cu, "approval_limit.changed", "ApprovalLimit", limit.id, old=old, new=payload.model_dump())
    await db.commit()
    return ok({"id": str(limit.id)})


@router.delete("/approval-limits/{limit_id}")
async def delete_limit(limit_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("approval_limits", "delete")), db: AsyncSession = Depends(get_db)):
    limit = await db.get(ApprovalLimit, limit_id)
    if limit is None:
        raise not_found("Approval limit")
    await audit(db, cu, "approval_limit.removed", "ApprovalLimit", limit.id, old=row(limit))
    await db.delete(limit)
    await db.commit()
    return ok({"removed": True})


# ----------------------------------------------------------------------------- access review
def _period() -> str:
    n = utc_now()
    return f"{n.year}-Q{(n.month - 1) // 3 + 1}"


async def _review_rows(db: AsyncSession) -> list[dict]:
    users = (await db.execute(select(User).options(USER_LOAD).order_by(User.username))).scalars().all()
    scopes = await _scope_labels(db)
    return [
        {
            "username": u.username, "full_name": u.full_name_en, "status": u.status,
            "roles": [f"{g.role.code}{'' if g.status == 'ACTIVE' else ' (pending)'}" for g in u.role_grants],
            "scopes": [f"{s['scope_type']}:{s['code']}" for s in scopes.get(u.id, [])],
            "financial": sorted({m for g in u.role_grants if g.status == "ACTIVE" for m, f in role_flags(g.role) if is_financial(m, f)}),
            "mfa": u.mfa_enabled, "last_sign_in": as_utc(u.last_login_at).isoformat() if u.last_login_at else None,
        }
        for u in users
    ]


@router.get("/access-review")
async def access_review(cu: CurrentUser = Depends(require_permission("users", "view")), db: AsyncSession = Depends(get_db)):
    done = (await db.execute(select(AccessReview, User.username).join(User, User.id == AccessReview.reviewer_id).order_by(AccessReview.period.desc()).limit(12))).all()
    history = [{"period": r.period, "reviewer": name, "comment": r.comment, "confirmed_at": as_utc(r.created_at).isoformat()} for r, name in done]
    return ok({"period": _period(), "confirmed": any(h["period"] == _period() for h in history), "rows": await _review_rows(db), "history": history})


@router.post("/access-review/confirm", status_code=201)
async def confirm_review(payload: ReviewBody, cu: CurrentUser = Depends(require_permission("users", "approve")), db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(AccessReview.id).where(AccessReview.period == _period()))).first():
        raise conflict("ALREADY_CONFIRMED", f"The access review for {_period()} is already confirmed")
    review = AccessReview(period=_period(), reviewer_id=cu.id, comment=payload.comment, snapshot=await _review_rows(db))
    db.add(review)
    await audit(db, cu, "access_review.confirmed", "AccessReview", review.id, new={"period": review.period}, reason=payload.comment)
    await db.commit()
    return ok({"period": review.period})


@router.get("/access-review/export")
async def export_review(cu: CurrentUser = Depends(require_permission("users", "export")), db: AsyncSession = Depends(get_db)):
    rows = await _review_rows(db)
    await log_export(db, cu, "ACCESS_REVIEW", {"period": _period()}, len(rows))
    await db.commit()
    data = render_excel_workbook(
        sheet_title=f"Access review {_period()}",
        headers=["Username", "Name", "Status", "Roles", "Scope", "Financial permissions", "MFA", "Last sign-in (UTC)"],
        rows=[[r["username"], r["full_name"], r["status"], ", ".join(r["roles"]), ", ".join(r["scopes"]), ", ".join(r["financial"]), "Yes" if r["mfa"] else "No", r["last_sign_in"] or ""] for r in rows],
    )
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="access_review_{_period()}.xlsx"'})
