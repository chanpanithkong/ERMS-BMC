from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional
import uuid
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import false, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.database import get_db
from app.core.exceptions import forbidden, unauthorized
from app.core.rbac import PERMISSION_FLAGS
from app.core.security import decode_token
from app.models.auth import Role, User, UserPropertyAccess, UserRole, UserSession
from app.models.base import as_utc
from app.models.org import Branch, Company
from app.models.property import Property

bearer_scheme = HTTPBearer(auto_error=False)


class CurrentUser:
    """Signed-in user with the union of the permissions of all ACTIVE role grants, plus record scope."""

    def __init__(self, user: User, session_id: Optional[uuid.UUID], scopes: Dict[str, set[uuid.UUID]]):
        self.user = user
        self.id: uuid.UUID = user.id
        self.username: str = user.username
        self.session_id = session_id
        self.scopes = scopes
        roles = [g.role for g in user.role_grants if g.status == "ACTIVE"]
        self.role_codes: list[str] = sorted(r.code for r in roles)
        self.role_ids = {r.id for r in roles}
        self.role_code: str = ",".join(self.role_codes)[:40] or "NONE"
        self.mfa_missing = any(r.mfa_required for r in roles) and not user.mfa_enabled
        self.permissions: Dict[str, Dict[str, bool]] = {}
        for r in roles:
            for p in r.permissions:
                mod = self.permissions.setdefault(p.module, dict.fromkeys(PERMISSION_FLAGS, False))
                for flag in PERMISSION_FLAGS:
                    mod[flag] = mod[flag] or getattr(p, flag)

    def has_permission(self, module: str, action: str) -> bool:
        return bool(self.permissions.get(module, {}).get(f"can_{action}", False))

    # ---- scope conditions (BR-SEC-001). Every query on scoped data must use one of these.
    def property_filter(self):
        s = self.scopes
        conds = []
        if s["COMPANY"]:
            conds.append(Property.company_id.in_(s["COMPANY"]))
        if s["BRANCH"]:
            conds.append(Property.branch_id.in_(s["BRANCH"]))
        if s["PROPERTY"]:
            conds.append(Property.id.in_(s["PROPERTY"]))
        return or_(*conds) if conds else false()

    def branch_filter(self):
        """Branches in scope, including the branches of single assigned properties."""
        s = self.scopes
        conds = []
        if s["COMPANY"]:
            conds.append(Branch.company_id.in_(s["COMPANY"]))
        if s["BRANCH"]:
            conds.append(Branch.id.in_(s["BRANCH"]))
        if s["PROPERTY"]:
            conds.append(Branch.id.in_(select(Property.branch_id).where(Property.id.in_(s["PROPERTY"]))))
        return or_(*conds) if conds else false()

    def branch_ids(self):
        return select(Branch.id).where(self.branch_filter())

    def company_filter(self):
        return Company.id.in_(select(Branch.company_id).where(self.branch_filter())) | Company.id.in_(self.scopes["COMPANY"])


USER_LOAD = selectinload(User.role_grants).selectinload(UserRole.role).selectinload(Role.permissions)


async def load_current_user(db: AsyncSession, user_id: uuid.UUID, session_id: Optional[uuid.UUID] = None) -> Optional[CurrentUser]:
    user = (
        await db.execute(select(User).options(USER_LOAD).where(User.id == user_id).execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if user is None:
        return None
    scopes: Dict[str, set[uuid.UUID]] = {"COMPANY": set(), "BRANCH": set(), "PROPERTY": set()}
    for a in (await db.execute(select(UserPropertyAccess).where(UserPropertyAccess.user_id == user_id))).scalars():
        scopes[a.scope_type].add(a.scope_id)
    return CurrentUser(user, session_id, scopes)


def session_alive(s: UserSession, now: datetime) -> bool:
    idle = timedelta(minutes=get_settings().SESSION_IDLE_MINUTES)
    return s.revoked_at is None and as_utc(s.expires_at) > now and as_utc(s.last_seen_at) + idle > now


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    if credentials is None or not credentials.credentials:
        raise unauthorized("ERR_TOKEN_EXPIRED", "Missing Bearer access token")
    try:
        payload = decode_token(credentials.credentials)
        if payload.get("type") != "access":
            raise ValueError("wrong token type")
        user_id, session_id = uuid.UUID(payload["sub"]), uuid.UUID(payload["sid"])
    except Exception:
        raise unauthorized("ERR_TOKEN_EXPIRED", "Invalid or expired access token")

    now = datetime.now(timezone.utc)
    session = await db.get(UserSession, session_id)
    if session is None or session.user_id != user_id or not session_alive(session, now):
        raise unauthorized("ERR_SESSION_ENDED", "Your session has ended. Please sign in again.")
    if now - as_utc(session.last_seen_at) > timedelta(minutes=1):
        session.last_seen_at = now
        await db.commit()

    cu = await load_current_user(db, user_id, session_id)
    if cu is None or cu.user.status != "ACTIVE":
        raise unauthorized("ERR_SESSION_ENDED", "User account is inactive")
    # FR-AUTH-011: a role that needs MFA gives access only to the account pages until MFA is on.
    if cu.mfa_missing and "/auth/" not in request.url.path:
        raise forbidden("Set up two-step sign-in in My Account before continuing", "MFA_SETUP_REQUIRED")
    return cu


def require_permission(module: str, action: str) -> Callable[..., Any]:
    async def _checker(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not current_user.has_permission(module, action):
            raise forbidden(f"You do not have permission '{module}.{action}'")
        return current_user

    return _checker


def resolve_client_ip(request: Request) -> str:
    """Forwarded headers are client-controlled, so they count only behind the bundled nginx (which sets X-Real-IP)."""
    if get_settings().TRUST_PROXY_HEADERS:
        real = (request.headers.get("X-Real-IP") or "").strip()
        if real:
            return real[:64]
    return request.client.host if request.client else "127.0.0.1"
