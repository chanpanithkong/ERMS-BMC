"""Audit search, export, integrity check, control exceptions (FR-AUD-001..006)."""
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import unprocessable
from app.models.auth import ApprovalHistory, ApprovalRequest, AuditLog, BackgroundJobRun, LoginHistory, User
from app.models.base import as_utc
from app.schemas.common import ok
from app.services.common import audit, get_system_settings, like, log_export, paginate, row
from app.services.export_service import render_excel_workbook
from app.services.jobs import last_verified_seq, run_audit_verification

router = APIRouter(tags=["Audit & Internal Control"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _period(date_from: Optional[date], date_to: Optional[date]) -> tuple[datetime, datetime]:
    """Local calendar days; at most 12 months (SRS 17.2)."""
    tz = ZoneInfo(get_settings().TZ)
    date_to = date_to or datetime.now(tz).date()
    date_from = date_from or date_to - timedelta(days=90)
    if date_from > date_to:
        raise unprocessable("INVALID_DATE_RANGE", "The start date is after the end date")
    if (date_to - date_from).days > 366:
        raise unprocessable("DATE_RANGE_TOO_LONG", "Choose a period of 12 months or less")
    return (datetime.combine(date_from, time.min, tz).astimezone(timezone.utc),
            datetime.combine(date_to + timedelta(days=1), time.min, tz).astimezone(timezone.utc))


def _query(user: Optional[str], entity_type: Optional[str], entity_id: Optional[str], action: Optional[str], start: datetime, end: datetime):
    stmt = select(AuditLog).where(AuditLog.created_at >= start, AuditLog.created_at < end).order_by(AuditLog.seq.desc())
    if user:
        stmt = stmt.where(AuditLog.username.ilike(like(user), escape="\\"))
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if action:
        stmt = stmt.where(AuditLog.action.ilike(like(action), escape="\\"))
    return stmt


@router.get("/audit-logs")
async def list_audit_logs(
    user: Optional[str] = None, entity_type: Optional[str] = None, entity_id: Optional[str] = None, action: Optional[str] = None,
    date_from: Optional[date] = None, date_to: Optional[date] = None, page: int = 1, page_size: int = 25,
    cu: CurrentUser = Depends(require_permission("audit", "view")), db: AsyncSession = Depends(get_db),
):
    stmt = _query(user, entity_type, entity_id, action, *_period(date_from, date_to))
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok([row(r) for r in rows], page=page, page_size=page_size, total=total)


@router.get("/audit-logs/entity-types")
async def entity_types(cu: CurrentUser = Depends(require_permission("audit", "view")), db: AsyncSession = Depends(get_db)):
    return ok(sorted((await db.execute(select(AuditLog.entity_type).distinct())).scalars()))


@router.get("/audit-logs/export")
async def export_audit_logs(
    user: Optional[str] = None, entity_type: Optional[str] = None, entity_id: Optional[str] = None, action: Optional[str] = None,
    date_from: Optional[date] = None, date_to: Optional[date] = None,
    cu: CurrentUser = Depends(require_permission("audit", "export")), db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(_query(user, entity_type, entity_id, action, *_period(date_from, date_to)).limit(50_000))).scalars().all()
    filters = {"user": user, "entity_type": entity_type, "entity_id": entity_id, "action": action, "from": date_from, "to": date_to}
    await log_export(db, cu, "AUDIT_LOG", filters, len(rows))
    await db.commit()
    data = render_excel_workbook(
        sheet_title="Audit log",
        headers=["Seq", "Time (UTC)", "User", "Role", "Action", "Entity", "Entity ID", "Previous values", "New values", "Reason", "IP", "Correlation ID", "Hash"],
        rows=[[r.seq, as_utc(r.created_at).strftime("%Y-%m-%d %H:%M:%S"), r.username, r.role_code, r.action, r.entity_type, r.entity_id,
               str(r.old_values or ""), str(r.new_values or ""), r.reason or "", r.client_ip, r.correlation_id, r.row_hash] for r in rows],
    )
    return Response(data, media_type=XLSX, headers={"Content-Disposition": 'attachment; filename="audit_log.xlsx"'})


@router.get("/audit-logs/integrity")
async def integrity_status(cu: CurrentUser = Depends(require_permission("audit", "view")), db: AsyncSession = Depends(get_db)):
    run = (await db.execute(select(BackgroundJobRun).where(BackgroundJobRun.job_name == "audit_verification").order_by(BackgroundJobRun.ran_at.desc()).limit(1))).scalar_one_or_none()
    return ok({"checked": run is not None, "valid": bool(run and run.status == "SUCCESS"), "ran_at": as_utc(run.ran_at).isoformat() if run else None,
               "last_seq": await last_verified_seq(db)})


@router.post("/audit-logs/verify")
async def verify_now(cu: CurrentUser = Depends(require_permission("audit", "view")), db: AsyncSession = Depends(get_db)):
    result = await run_audit_verification(db)
    await audit(db, cu, "audit.verified", "AuditLog", None, new=result)
    await db.commit()
    return ok(result)


@router.get("/login-history")
async def list_login_history(page: int = 1, page_size: int = 25, failed_only: bool = False, cu: CurrentUser = Depends(require_permission("audit", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(LoginHistory).order_by(LoginHistory.created_at.desc())
    if failed_only:
        stmt = stmt.where(LoginHistory.success.is_(False))
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok([row(r) for r in rows], page=page, page_size=page_size, total=total)


@router.get("/reports/control-exceptions")
async def control_exceptions(date_from: Optional[date] = None, date_to: Optional[date] = None,
                             cu: CurrentUser = Depends(require_permission("audit", "view")), db: AsyncSession = Depends(get_db)):
    """RPT-48 for the controls that exist in this phase; billing and payment exceptions join it with their modules."""
    start, end = _period(date_from, date_to)
    s = await get_system_settings(db)
    tz = ZoneInfo(get_settings().TZ)
    found = []
    q = (select(ApprovalHistory, ApprovalRequest, User.username).join(ApprovalRequest, ApprovalRequest.id == ApprovalHistory.request_id)
         .join(User, User.id == ApprovalHistory.user_id).where(ApprovalHistory.created_at >= start, ApprovalHistory.created_at < end))
    for h, req, username in (await db.execute(q)).all():
        local = as_utc(h.created_at).astimezone(tz)
        base = {"at": as_utc(h.created_at).isoformat(), "username": username, "detail": req.title, "amount": str(req.amount) if req.amount is not None else None}
        if h.self_approved:
            found.append({"type": "SELF_APPROVAL", **base})
        if h.action == "ROUTED":
            found.append({"type": "ABOVE_LIMIT", **base})
        if h.action in ("APPROVED", "REJECTED") and not s.business_hours_start <= local.hour < s.business_hours_end:
            found.append({"type": "AFTER_HOURS", **base})
    actions = ("user.self_grant_blocked", "role.self_grant_blocked", "session.token_reuse_detected", "access.denied", "document.access_denied")
    for e in (await db.execute(select(AuditLog).where(AuditLog.action.in_(actions), AuditLog.created_at >= start, AuditLog.created_at < end))).scalars():
        found.append({"type": "BLOCKED_ACCESS", "at": as_utc(e.created_at).isoformat(), "username": e.username, "detail": f"{e.action} {e.entity_type}", "amount": None})
    found.sort(key=lambda f: f["at"], reverse=True)
    return ok({"from": start.isoformat(), "to": end.isoformat(), "items": found[:1000], "total": len(found)})
