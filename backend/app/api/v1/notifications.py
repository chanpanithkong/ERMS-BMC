"""The own inbox, and for managers the rules, texts and deliveries (SRS module NTF)."""
import hashlib
import hmac
import json
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any, List, Literal, Optional
from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, require_permission
from app.core.exceptions import conflict, not_found, unprocessable
from app.models.auth import Notification, Role, User
from app.models.base import utc_now
from app.models.messaging import NotificationDelivery, NotificationRule, NotificationTemplate
from app.models.property import Property
from app.models.tenant import Tenant
from app.schemas.common import StrictModel, ok
from app.services.channels import configured
from app.services.common import apply_changes, audit, check_version, paginate, row
from app.services.message_texts import EVENTS
from app.services.messaging import deliver_quietly, merge_fields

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


# ------------------------------------------------------------------------------- rules, texts, deliveries (FR-NTF-008..011)
CHANNELS = ("INAPP", "EMAIL", "SMS", "TELEGRAM")
rules_router = APIRouter(prefix="/notification-rules", tags=["Notifications"])


@rules_router.get("")
async def list_rules(cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    texts = {t.event: t for t in (await db.execute(select(NotificationTemplate))).scalars()}
    rules = {r.event: r for r in (await db.execute(select(NotificationRule))).scalars()}
    return ok({"channels": [{"code": c, "configured": configured(c)} for c in CHANNELS], "roles": [{"code": r.code, "name_en": r.name_en, "name_km": r.name_km} for r in (await db.execute(select(Role).order_by(Role.name_en))).scalars()],
               "rules": [{**row(rules[e]), "timed": bool(x["offsets"]), "unit": "HOURS" if e == "APPROVAL_PENDING" else "DAYS", "essential": bool(x.get("essential")), "for_tenant": "tenant" in x["fields"], "fields": x["fields"], "template": row(texts[e])} for e, x in EVENTS.items() if e in rules and e in texts]})


class RuleBody(StrictModel):
    offsets: List[Annotated[int, Field(ge=-365, le=365)]] = Field(default_factory=list, max_length=6)
    channels: List[Literal["INAPP", "EMAIL", "SMS", "TELEGRAM"]] = Field(..., max_length=4)
    to_tenant: bool = False
    staff_roles: List[str] = Field(default_factory=list, max_length=20)
    is_active: bool = True


async def _event(db: AsyncSession, model: Any, event: str) -> Any:
    found = (await db.execute(select(model).where(model.event == event).with_for_update())).scalar_one_or_none()
    if found is None or event not in EVENTS:
        raise not_found("Notification rule")
    return found


@rules_router.put("/{event}")
async def change_rule(event: str, payload: RuleBody, request: Request, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    r = await _event(db, NotificationRule, event)
    check_version(request, r)
    e = EVENTS[event]
    if bool(payload.offsets) != bool(e["offsets"]) or (event == "APPROVAL_PENDING" and min(payload.offsets) < 1):
        raise unprocessable("INVALID_OFFSETS", "Enter at least one time for this message" if e["offsets"] else "This message is sent when the event happens; it has no time", "ពេលវេលាមិនត្រឹមត្រូវ")
    if payload.to_tenant and "tenant" not in e["fields"]:
        raise unprocessable("STAFF_ONLY", "This message is for staff only", "សារនេះសម្រាប់បុគ្គលិកតែប៉ុណ្ណោះ")
    if set(payload.staff_roles) - set((await db.execute(select(Role.code))).scalars()):
        raise unprocessable("INVALID_ROLE", "Unknown role")
    if off := [c for c in payload.channels if not configured(c)]:
        raise unprocessable("CHANNEL_NOT_CONFIGURED", f"{', '.join(off)} has no provider yet", "បណ្តាញនេះមិនទាន់មានអ្នកផ្តល់សេវាទេ")
    values = {**payload.model_dump(), "offsets": sorted(set(payload.offsets)), "channels": [c for c in CHANNELS if c in payload.channels], "staff_roles": sorted(set(payload.staff_roles))}
    old, new = apply_changes(r, values)
    r.row_version += 1
    await audit(db, cu, "notification_rule.updated", "NotificationRule", event, old=old, new=new)
    await db.commit()
    return ok(row(r))


class TemplateBody(StrictModel):
    subject_en: str = Field(..., min_length=3, max_length=200)
    subject_km: str = Field(..., min_length=3, max_length=200)
    body_en: str = Field(..., min_length=3, max_length=4000)
    body_km: str = Field(..., min_length=3, max_length=4000)


@rules_router.put("/{event}/template")
async def change_template(event: str, payload: TemplateBody, request: Request, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    t = await _event(db, NotificationTemplate, event)
    check_version(request, t)
    unknown = set().union(*(merge_fields(v) for v in payload.model_dump().values())) - set(EVENTS[event]["fields"])
    if unknown:
        raise unprocessable("UNKNOWN_FIELD", f"Unknown field: {', '.join(sorted(unknown))}. Possible: {', '.join(EVENTS[event]['fields'])}", "វាលមិនស្គាល់", {"fields": EVENTS[event]["fields"]})
    if "\n" in payload.subject_en + payload.subject_km:
        raise unprocessable("INVALID_SUBJECT", "The subject is one line")
    old, new = apply_changes(t, payload.model_dump())
    t.row_version += 1
    await audit(db, cu, "notification_template.updated", "NotificationTemplate", event, old=old, new=new)
    await db.commit()
    return ok(row(t))


def _hide(address: Optional[str]) -> Optional[str]:
    if not address:
        return None
    name, at, host = address.partition("@")
    return f"{name[:2]}***{at}{host}" if at else f"***{address[-3:]}"


@rules_router.get("/deliveries")
async def deliveries(status: Optional[str] = None, event: Optional[str] = None, channel: Optional[str] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    q = select(NotificationDelivery).where(or_(NotificationDelivery.property_id.is_(None), NotificationDelivery.property_id.in_(select(Property.id).where(cu.property_filter())))).order_by(NotificationDelivery.created_at.desc())
    for column, value in ((NotificationDelivery.status, status), (NotificationDelivery.event, event), (NotificationDelivery.channel, channel)):
        if value:
            q = q.where(column == value)
    rows, total, page, page_size = await paginate(db, q, page, page_size)
    tenants = {t.id: t for t in (await db.execute(select(Tenant).where(Tenant.id.in_([d.tenant_id for d in rows if d.tenant_id])))).scalars()}
    users = dict((await db.execute(select(User.id, User.username).where(User.id.in_([d.user_id for d in rows if d.user_id])))).tuples().all())
    return ok([{**row(d, "dedupe_key", "body", "address"), "address": _hide(d.address), "recipient_en": tenants[d.tenant_id].name_en if d.tenant_id else users.get(d.user_id), "recipient_km": tenants[d.tenant_id].name_km if d.tenant_id else None} for d in rows], page=page, page_size=page_size, total=total)


@rules_router.post("/deliveries/{delivery_id}/retry")
async def retry(delivery_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    d = (await db.execute(select(NotificationDelivery).where(NotificationDelivery.id == delivery_id, or_(NotificationDelivery.property_id.is_(None), NotificationDelivery.property_id.in_(select(Property.id).where(cu.property_filter())))).with_for_update())).scalar_one_or_none()
    if d is None:
        raise not_found("Message")
    if d.status != "FAILED":
        raise conflict("INVALID_STATE_TRANSITION", "Only a failed message can be sent again", "អាចផ្ញើម្តងទៀតបានតែសារដែលបរាជ័យ")
    d.status, d.attempts, d.next_attempt_at = "QUEUED", 0, utc_now()
    await audit(db, cu, "notification.retried", "NotificationDelivery", d.id)
    await db.commit()
    await deliver_quietly()
    await db.refresh(d)
    return ok({"id": str(d.id), "status": d.status})


@rules_router.post("/delivery-report")
async def delivery_report(request: Request, db: AsyncSession = Depends(get_db)):
    """The gateway reports {id, status}; signed with DELIVERY_REPORT_SECRET (HMAC-SHA256 of the body in X-Signature)."""
    key, body = get_settings().DELIVERY_REPORT_SECRET, await request.body()
    if not key or len(body) > 5000 or not hmac.compare_digest(hmac.new(key.encode(), body, hashlib.sha256).hexdigest(), request.headers.get("X-Signature", "")):
        raise not_found("Page")
    try:
        m = json.loads(body)
        ref, good = str(m["id"]), str(m["status"]).upper() == "DELIVERED"
    except (ValueError, KeyError, TypeError):
        raise unprocessable("INVALID_MESSAGE", "The message cannot be read")
    for d in (await db.execute(select(NotificationDelivery).where(NotificationDelivery.provider_ref == ref, NotificationDelivery.channel != "INAPP", NotificationDelivery.status == "SENT").with_for_update())).scalars():
        d.status, d.delivered_at, d.last_error = ("DELIVERED", utc_now(), None) if good else ("FAILED", None, "Reported as not delivered")
    await db.commit()
    return ok({"ok": True})
