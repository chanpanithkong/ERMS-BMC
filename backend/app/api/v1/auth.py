"""Sign-in, sessions, password reset, activation, MFA (FR-AUTH-001..004, 009..011)."""
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from fastapi import APIRouter, Cookie, Depends, Request, Response
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import context
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, load_current_user, session_alive
from app.core.exceptions import forbidden, not_found, too_many, unauthorized, unprocessable
from app.core.security import (
    build_totp_uri, create_access_token, decrypt_text, encrypt_text, generate_totp_secret, hash_opaque_token,
    hash_password, new_opaque_token, verify_password, verify_totp_code,
)
from app.models.auth import LoginHistory, RefreshToken, User, UserSession, UserToken
from app.models.base import as_utc, utc_now
from app.schemas.common import StrictModel, ok
from app.services.common import audit, row
from app.services.user_service import revoke_sessions, send_link, set_password

router = APIRouter(prefix="/auth", tags=["Authentication"])
COOKIE = "refresh_token"
COOKIE_PATH = "/api/v1/auth"
REUSE_GRACE = timedelta(seconds=10)
_hits: Dict[str, list[float]] = {}
_DUMMY_HASH = hash_password("timing-equaliser")


def _rate_limit(bucket: str, per_minute: int) -> None:
    """NFR-SEC-006. In-memory per worker; nginx applies the shared limit in production."""
    now = time.monotonic()
    if len(_hits) > 10_000:
        _hits.clear()
    recent = [t for t in _hits.get(bucket, []) if now - t < 60]
    if len(recent) >= per_minute:
        raise too_many("RATE_LIMITED", "Too many attempts. Try again in a minute.")
    _hits[bucket] = recent + [now]


class LoginRequest(StrictModel):
    username: str = Field(..., min_length=2, max_length=150)
    password: str = Field(..., min_length=1, max_length=128)
    totp_code: Optional[str] = Field(default=None, max_length=12)


class LanguagePrefRequest(StrictModel):
    preferred_lang: str = Field(..., pattern="^(en|km)$")


class ChangePasswordRequest(StrictModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., max_length=128)


class PasswordResetRequest(StrictModel):
    email: str = Field(..., min_length=3, max_length=150)


class TokenPasswordRequest(StrictModel):
    token: str = Field(..., min_length=20, max_length=200)
    new_password: str = Field(..., max_length=128)


class MfaCodeRequest(StrictModel):
    code: str = Field(..., min_length=6, max_length=12)


class PasswordOnlyRequest(StrictModel):
    password: str = Field(..., min_length=1, max_length=128)


def profile(cu: CurrentUser) -> Dict[str, Any]:
    u = cu.user
    roles = [g.role for g in u.role_grants if g.status == "ACTIVE"]
    return {
        "id": str(u.id), "username": u.username, "email": u.email, "full_name_en": u.full_name_en, "full_name_km": u.full_name_km,
        "phone": u.phone, "preferred_lang": u.preferred_lang, "mfa_enabled": u.mfa_enabled, "mfa_setup_required": cu.mfa_missing,
        "role_codes": cu.role_codes,
        "role_name_en": ", ".join(r.name_en for r in roles) or "No active role",
        "role_name_km": ", ".join(r.name_km or r.name_en for r in roles) or None,
        "permissions": cu.permissions,
        "scopes": {k: [str(i) for i in v] for k, v in cu.scopes.items()},
    }


async def _issue_refresh(db: AsyncSession, response: Response, session: UserSession) -> None:
    raw, digest = new_opaque_token()
    db.add(RefreshToken(session_id=session.id, token_hash=digest))
    response.set_cookie(
        COOKIE, raw, httponly=True, samesite="strict", secure=get_settings().COOKIE_SECURE, path=COOKIE_PATH,
        max_age=max(0, int((as_utc(session.expires_at) - utc_now()).total_seconds())),
    )


@router.post("/login")
async def login(payload: LoginRequest, response: Response, db: AsyncSession = Depends(get_db)):
    s = get_settings()
    ip = context.client_ip.get()
    _rate_limit(f"login:{ip}", s.LOGIN_RATE_PER_MINUTE_IP)
    ident = payload.username.lower()
    user = (
        await db.execute(select(User).where(or_(func.lower(User.username) == ident, func.lower(User.email) == ident)))
    ).scalar_one_or_none()
    key = user.username.lower() if user else ident
    now = utc_now()

    # FR-AUTH-010: the same rule for known and unknown names, so a lock does not reveal an account.
    since = now - timedelta(minutes=s.LOGIN_FAILURE_WINDOW_MINUTES)
    last_ok = (
        await db.execute(select(func.max(LoginHistory.created_at)).where(LoginHistory.username_attempted == key, LoginHistory.success.is_(True)))
    ).scalar()
    floors = [since] + [as_utc(d) for d in (last_ok, user.password_changed_at if user else None) if d]
    failures = (
        await db.execute(
            select(func.count(LoginHistory.id)).where(
                LoginHistory.username_attempted == key, LoginHistory.success.is_(False), LoginHistory.created_at > max(floors))
        )
    ).scalar()
    if failures >= s.LOGIN_MAX_FAILURES:
        raise too_many("ACCOUNT_LOCKED", f"Too many failed attempts. Try again in {s.LOGIN_FAILURE_WINDOW_MINUTES} minutes.",
                       s.LOGIN_FAILURE_WINDOW_MINUTES * 60)

    def attempt(success: bool, reason: Optional[str] = None) -> None:
        db.add(LoginHistory(user_id=user.id if user else None, username_attempted=key, ip_address=ip,
                            user_agent=context.user_agent.get(), success=success, failure_reason=reason))

    password_ok = verify_password(payload.password, (user.password_hash if user else None) or _DUMMY_HASH)
    if user is None or not password_ok or user.status != "ACTIVE":
        attempt(False, "Invalid credentials" if not (user and password_ok) else "Account not active")
        await db.commit()
        raise unauthorized("INVALID_CREDS", "Invalid username or password")
    if user.mfa_enabled:
        if not payload.totp_code:
            return ok({"mfa_required": True})
        if not verify_totp_code(decrypt_text(user.mfa_secret_enc or ""), payload.totp_code):
            attempt(False, "Invalid MFA code")
            await db.commit()
            raise unauthorized("INVALID_MFA", "Invalid 6-digit authenticator code")

    session = UserSession(user_id=user.id, expires_at=now + timedelta(hours=s.SESSION_ABSOLUTE_HOURS), last_seen_at=now,
                          ip_address=ip, user_agent=context.user_agent.get())
    db.add(session)
    await db.flush()
    await _issue_refresh(db, response, session)
    user.last_login_at = now
    attempt(True)
    await db.commit()
    cu = await load_current_user(db, user.id, session.id)
    return ok({"access_token": create_access_token(str(user.id), str(session.id)), "token_type": "bearer", "user": profile(cu)})


@router.post("/refresh")
async def refresh_access_token(
    request: Request, response: Response, cookie: Optional[str] = Cookie(default=None, alias=COOKIE), db: AsyncSession = Depends(get_db),
):
    if not request.headers.get("X-Requested-With"):  # CSRF: a cross-site form cannot send a custom header
        raise forbidden("Missing X-Requested-With header", "CSRF_HEADER_MISSING")
    if not cookie:
        raise unauthorized("ERR_SESSION_ENDED", "Not signed in")
    stored = (
        await db.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(cookie)).with_for_update())
    ).scalar_one_or_none()
    session = await db.get(UserSession, stored.session_id) if stored else None
    now = utc_now()
    if stored is None or session is None or not session_alive(session, now):
        raise unauthorized("ERR_SESSION_ENDED", "Your session has ended. Please sign in again.")
    # A page closed while its refresh was under way never got the new cookie, so the old one works for a few seconds more.
    # After that, an already rotated token that comes back is treated as stolen.
    if stored.used_at is not None and now - as_utc(stored.used_at) > REUSE_GRACE:
        session.revoked_at, session.revoke_reason = now, "REFRESH_TOKEN_REUSED"
        user = await db.get(User, session.user_id)
        await audit(db, user, "session.token_reuse_detected", "UserSession", session.id)
        await db.commit()
        raise unauthorized("ERR_SESSION_ENDED", "Your session has ended. Please sign in again.")
    stored.used_at = stored.used_at or now
    session.last_seen_at = now
    await _issue_refresh(db, response, session)
    await db.commit()
    return ok({"access_token": create_access_token(str(session.user_id), str(session.id)), "token_type": "bearer"})


@router.post("/logout")
async def logout(response: Response, cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    session = await db.get(UserSession, cu.session_id)
    session.revoked_at, session.revoke_reason = utc_now(), "SIGNED_OUT"
    await db.commit()
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
    return ok({"logged_out": True})


@router.get("/me")
async def get_me(cu: CurrentUser = Depends(get_current_user)):
    return ok(profile(cu))


@router.patch("/me/language")
async def update_my_language(payload: LanguagePrefRequest, cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    cu.user.preferred_lang = payload.preferred_lang
    await db.commit()
    return ok({"preferred_lang": payload.preferred_lang})


@router.post("/change-password")
async def change_my_password(payload: ChangePasswordRequest, cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    _rate_limit(f"pwd:{cu.id}", 5)
    if not verify_password(payload.current_password, cu.user.password_hash or ""):
        raise unprocessable("INVALID_CREDS", "Current password is incorrect")
    await set_password(db, cu.user, payload.new_password)
    await revoke_sessions(db, cu.id, "PASSWORD_CHANGED", keep=cu.session_id)
    await audit(db, cu, "user.password_changed", "User", cu.id)
    await db.commit()
    return ok({"changed": True})


@router.post("/password-reset", status_code=202)
async def request_password_reset(payload: PasswordResetRequest, db: AsyncSession = Depends(get_db)):
    """FR-AUTH-003: the answer is the same whether or not the account exists."""
    _rate_limit(f"reset:{context.client_ip.get()}", 5)
    user = (await db.execute(select(User).where(func.lower(User.email) == payload.email.lower(), User.status == "ACTIVE"))).scalar_one_or_none()
    if user:
        await audit(db, None, "user.password_reset_requested", "User", user.id)
        await send_link(db, user, "RESET")
    return ok({"message": "If the address belongs to an account, a reset link was sent."})


async def _use_token(db: AsyncSession, raw: str, purpose: str) -> User:
    token = (
        await db.execute(select(UserToken).where(UserToken.token_hash == hash_opaque_token(raw), UserToken.purpose == purpose).with_for_update())
    ).scalar_one_or_none()
    if token is None or token.used_at is not None or as_utc(token.expires_at) <= utc_now():
        raise unprocessable("INVALID_LINK", "This link is invalid, already used or expired. Ask for a new one.", "តំណនេះមិនត្រឹមត្រូវ ឬផុតកំណត់")
    token.used_at = utc_now()
    return await db.get(User, token.user_id)


@router.post("/password-reset/confirm")
async def confirm_password_reset(payload: TokenPasswordRequest, db: AsyncSession = Depends(get_db)):
    _rate_limit(f"token:{context.client_ip.get()}", 10)
    user = await _use_token(db, payload.token, "RESET")
    if user.status != "ACTIVE":
        raise unprocessable("INVALID_LINK", "This link is invalid, already used or expired. Ask for a new one.")
    await set_password(db, user, payload.new_password)
    await revoke_sessions(db, user.id, "PASSWORD_RESET")
    await audit(db, user, "user.password_reset", "User", user.id)
    await db.commit()
    return ok({"reset": True})


@router.post("/activate")
async def activate_account(payload: TokenPasswordRequest, db: AsyncSession = Depends(get_db)):
    """FR-AUTH-004: invitation link sets the first password and activates the account."""
    _rate_limit(f"token:{context.client_ip.get()}", 10)
    user = await _use_token(db, payload.token, "INVITE")
    if user.status != "INVITED":
        raise unprocessable("INVALID_LINK", "This link is invalid, already used or expired. Ask for a new one.")
    await set_password(db, user, payload.new_password)
    user.status = "ACTIVE"
    await audit(db, user, "user.activated", "User", user.id)
    await db.commit()
    return ok({"activated": True, "username": user.username})


@router.get("/login-history")
async def my_login_history(cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(LoginHistory).where(LoginHistory.user_id == cu.id).order_by(LoginHistory.created_at.desc()).limit(30))
    ).scalars().all()
    return ok([row(r, "user_id") for r in rows])


# --------------------------------------------------------------------------------- MFA (TOTP)
@router.post("/mfa/setup")
async def setup_mfa(payload: PasswordOnlyRequest, cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if cu.user.mfa_enabled:
        raise unprocessable("MFA_ALREADY_ENABLED", "Two-step sign-in is already on")
    if not verify_password(payload.password, cu.user.password_hash or ""):
        raise unprocessable("INVALID_CREDS", "Password is incorrect")
    secret = generate_totp_secret()
    cu.user.mfa_secret_enc = encrypt_text(secret)
    await db.commit()
    return ok({"secret": secret, "otpauth_uri": build_totp_uri(cu.username, secret)})


@router.post("/mfa/enable")
async def enable_mfa(payload: MfaCodeRequest, cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    _rate_limit(f"mfa:{cu.id}", 5)
    if not cu.user.mfa_secret_enc or not verify_totp_code(decrypt_text(cu.user.mfa_secret_enc), payload.code):
        raise unprocessable("INVALID_MFA", "Invalid 6-digit verification code")
    cu.user.mfa_enabled = True
    await audit(db, cu, "user.mfa_enabled", "User", cu.id)
    await db.commit()
    return ok({"mfa_enabled": True})


@router.post("/mfa/disable")
async def disable_mfa(payload: PasswordOnlyRequest, cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not verify_password(payload.password, cu.user.password_hash or ""):
        raise unprocessable("INVALID_CREDS", "Password is incorrect")
    if any(g.role.mfa_required for g in cu.user.role_grants if g.status == "ACTIVE"):
        raise unprocessable("MFA_REQUIRED_BY_ROLE", "Your role requires two-step sign-in")
    cu.user.mfa_enabled, cu.user.mfa_secret_enc = False, None
    await audit(db, cu, "user.mfa_disabled", "User", cu.id)
    await db.commit()
    return ok({"mfa_enabled": False})


# --------------------------------------------------------------------------------- own sessions
@router.get("/sessions")
async def my_sessions(cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(UserSession).where(UserSession.user_id == cu.id, UserSession.revoked_at.is_(None)).order_by(UserSession.created_at.desc()))
    ).scalars().all()
    now = utc_now()
    return ok([{**row(r, "user_id", "revoked_at", "revoke_reason"), "current": r.id == cu.session_id} for r in rows if session_alive(r, now)])


@router.delete("/sessions/{session_id}")
async def revoke_my_session(session_id: uuid.UUID, cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    s = await db.get(UserSession, session_id)
    if s is None or s.user_id != cu.id:
        raise not_found("Session")
    s.revoked_at, s.revoke_reason = utc_now(), "REVOKED_BY_USER"
    await audit(db, cu, "session.revoked", "UserSession", s.id)
    await db.commit()
    return ok({"revoked": True})
