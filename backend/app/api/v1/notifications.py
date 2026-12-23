from datetime import datetime, timezone
import uuid
from fastapi import APIRouter, Depends
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user
from app.core.exceptions import not_found
from app.models.auth import Notification
from app.schemas.common import ok

router = APIRouter(prefix="/notifications", tags=["Notifications"])


def _mine(current_user: CurrentUser):
    return or_(
        Notification.user_id == current_user.id,
        and_(Notification.user_id.is_(None), or_(Notification.role_code.is_(None), Notification.role_code.in_(current_user.role_codes))),
    )


@router.get("")
async def list_notifications(
    unread_only: bool = False,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Notification).where(_mine(current_user)).order_by(Notification.created_at.desc()).limit(200)
    if unread_only:
        stmt = stmt.where(Notification.is_read == False)  # noqa: E712
    rows = (await db.execute(stmt)).scalars().all()
    items = [
        {
            "id": str(n.id),
            "severity": n.severity,
            "title": n.title,
            "message": n.message,
            "href": n.href,
            "is_read": n.is_read,
            "created_at": n.created_at.isoformat(),
        }
        for n in rows
    ]
    return ok({"items": items, "unread": sum(1 for i in items if not i["is_read"])})


@router.post("/{notification_id}/read")
async def mark_read(notification_id: uuid.UUID, current_user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    n = (await db.execute(select(Notification).where(Notification.id == notification_id, _mine(current_user)))).scalar_one_or_none()
    if not n:
        raise not_found("Notification")
    n.is_read = True
    n.read_at = datetime.now(timezone.utc)
    await db.commit()
    return ok({"id": str(n.id), "is_read": True})


@router.post("/read-all")
async def mark_all_read(current_user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Notification).where(_mine(current_user), Notification.is_read == False))).scalars().all()  # noqa: E712
    now = datetime.now(timezone.utc)
    for n in rows:
        n.is_read = True
        n.read_at = now
    await db.commit()
    return ok({"updated": len(rows)})
