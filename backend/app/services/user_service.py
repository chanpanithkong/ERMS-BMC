"""Accounts, one-time links, sessions and role grants."""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, Optional
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import unprocessable
from app.core.rbac import PERMISSION_FLAGS, is_financial
from app.core.security import hash_password, new_opaque_token, validate_password_strength, verify_password
from app.models.auth import PasswordHistory, Role, User, UserSession, UserToken
from app.services.email_service import send_email


async def set_password(db: AsyncSession, user: User, password: str) -> None:
    """FR-AUTH-002: policy, no reuse of the last 5 passwords."""
    problem = validate_password_strength(password, user.username)
    if problem:
        raise unprocessable("PASSWORD_POLICY", problem, "ពាក្យសម្ងាត់មិនគោរពតាមគោលការណ៍")
    recent = (
        await db.execute(select(PasswordHistory).where(PasswordHistory.user_id == user.id).order_by(PasswordHistory.created_at.desc()).limit(5))
    ).scalars().all()
    if any(verify_password(password, h.password_hash) for h in recent):
        raise unprocessable("PASSWORD_REUSED", "You used this password recently. Choose a new one.", "ពាក្យសម្ងាត់នេះធ្លាប់ប្រើហើយ")
    user.password_hash = hash_password(password)
    user.password_changed_at = datetime.now(timezone.utc)
    db.add(PasswordHistory(user_id=user.id, password_hash=user.password_hash))


async def revoke_sessions(db: AsyncSession, user_id: uuid.UUID, reason: str, keep: Optional[uuid.UUID] = None) -> None:
    stmt = update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    if keep:
        stmt = stmt.where(UserSession.id != keep)
    await db.execute(stmt.values(revoked_at=datetime.now(timezone.utc), revoke_reason=reason).execution_options(synchronize_session=False))


async def send_link(db: AsyncSession, user: User, purpose: str) -> str:
    """Create a single-use link (earlier unused ones stop working), commit, then send it."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    await db.execute(
        update(UserToken).where(UserToken.user_id == user.id, UserToken.purpose == purpose, UserToken.used_at.is_(None))
        .values(used_at=now).execution_options(synchronize_session=False)
    )
    raw, digest = new_opaque_token()
    life = timedelta(minutes=s.RESET_TOKEN_MINUTES) if purpose == "RESET" else timedelta(hours=s.INVITE_TOKEN_HOURS)
    db.add(UserToken(user_id=user.id, purpose=purpose, token_hash=digest, expires_at=now + life))
    await db.commit()
    if purpose == "RESET":
        link = f"{s.PUBLIC_APP_URL}/reset-password?token={raw}"
        return await send_email(
            user.email, "ERMS password reset / កំណត់ពាក្យសម្ងាត់ឡើងវិញ",
            f"Use this link within {s.RESET_TOKEN_MINUTES} minutes to set a new password:\n{link}\n\nIf you did not ask for this, ignore this message.",
        )
    link = f"{s.PUBLIC_APP_URL}/activate?token={raw}"
    return await send_email(
        user.email, "ERMS account invitation / ការអញ្ជើញប្រើប្រាស់",
        f"An account ({user.username}) was created for you. Set your password within {s.INVITE_TOKEN_HOURS} hours:\n{link}",
    )


def role_flags(role: Role) -> set[tuple[str, str]]:
    return {(p.module, f) for p in role.permissions for f in PERMISSION_FLAGS if getattr(p, f)}


def held_flags(permissions: Dict[str, Dict[str, bool]]) -> set[tuple[str, str]]:
    return {(m, f) for m, flags in permissions.items() for f, on in flags.items() if on}


def needs_approval(added: Iterable[tuple[str, str]], granter_permissions: Dict[str, Dict[str, Any]]) -> bool:
    """FR-AUTH-008 and the rule that nobody hands out more than they hold on their own authority."""
    added = set(added)
    return any(is_financial(m, f) for m, f in added) or bool(added - held_flags(granter_permissions))
