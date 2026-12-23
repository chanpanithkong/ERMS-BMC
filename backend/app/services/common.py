"""Helpers shared by every router: audit chain, serialisation, paging, state machines, locking."""
import hashlib
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, Optional
from fastapi import Request
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import context
from app.core.config import get_settings
from app.core.exceptions import AppException, bad_request, conflict, not_found, too_many
from app.models.auth import AuditLog, ExportLog
from app.models.base import as_utc
from app.models.org import SystemSetting

GENESIS_HASH = "0" * 64
_AUDIT_LOCK_KEY = 72_001
# FR-AUD-004: never written to the audit trail, whatever the caller passes.
_REDACT = ("password", "token", "secret", "number_enc", "number_hash", "id_number", "otp", "bank_account")


async def get_system_settings(db: AsyncSession) -> SystemSetting:
    setting = (await db.execute(select(SystemSetting).limit(1))).scalar_one_or_none()
    if setting is None:
        setting = SystemSetting()
        db.add(setting)
        await db.flush()
    return setting


# ----------------------------------------------------------------------------- serialisation
def json_safe(val: Any) -> Any:
    if isinstance(val, dict):
        return {str(k): ("[redacted]" if any(r in str(k).lower() for r in _REDACT) and v else json_safe(v)) for k, v in val.items()}
    if isinstance(val, (list, tuple, set)):
        return [json_safe(v) for v in val]
    if isinstance(val, (Decimal, uuid.UUID, float)):
        return str(val)
    if isinstance(val, datetime):
        return as_utc(val).isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return val


def row(obj: Any, *exclude: str) -> Dict[str, Any]:
    """All columns of a model row as JSON-ready values (money and ids as strings, dates as ISO)."""
    out: Dict[str, Any] = {}
    for col in obj.__table__.columns:
        if col.key in exclude:
            continue
        v = getattr(obj, col.key)
        if isinstance(v, (Decimal, uuid.UUID)):
            v = str(v)
        elif isinstance(v, datetime):
            v = as_utc(v).isoformat()
        elif isinstance(v, date):
            v = v.isoformat()
        out[col.key] = v
    return out


def apply_changes(obj: Any, values: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Set the changed attributes; returns (old, new) holding only what really changed, for the audit entry."""
    old: Dict[str, Any] = {}
    new: Dict[str, Any] = {}
    for k, v in values.items():
        before = getattr(obj, k)
        if before != v:
            old[k], new[k] = before, v
            setattr(obj, k, v)
    return old, new


# ----------------------------------------------------------------------------- audit (BR-AUD-001/002)
def audit_hash(entry: AuditLog) -> str:
    body = {
        "seq": entry.seq,
        "user_id": str(entry.user_id) if entry.user_id else None,
        "username": entry.username,
        "role_code": entry.role_code,
        "client_ip": entry.client_ip,
        "user_agent": entry.user_agent,
        "endpoint": entry.endpoint,
        "correlation_id": entry.correlation_id,
        "action": entry.action,
        "entity_type": entry.entity_type,
        "entity_id": entry.entity_id,
        "old_values": entry.old_values,
        "new_values": entry.new_values,
        "reason": entry.reason,
        "created_at": as_utc(entry.created_at).replace(tzinfo=None).isoformat(timespec="microseconds"),
        "prev_hash": entry.prev_hash,
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


async def audit(
    db: AsyncSession,
    cu: Any,
    action: str,
    entity_type: str,
    entity_id: Any,
    *,
    old: Optional[Dict[str, Any]] = None,
    new: Optional[Dict[str, Any]] = None,
    reason: Optional[str] = None,
) -> AuditLog:
    """Write one audit entry in the caller's transaction. `cu` is the CurrentUser, a User, or None for the system."""
    await db.flush()
    if db.bind.dialect.name == "postgresql":
        # Serialises chain writers until commit, so two requests never share a predecessor.
        await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _AUDIT_LOCK_KEY})
    else:
        # SQLite: any write statement takes the one write lock, held until commit. It changes no row.
        await db.execute(text("UPDATE audit_logs SET seq = seq WHERE 1 = 0"))
    last = (await db.execute(select(AuditLog.seq, AuditLog.row_hash).order_by(AuditLog.seq.desc()).limit(1))).first()
    entry = AuditLog(
        seq=(last.seq + 1) if last else 1,
        user_id=cu.id if cu else None,
        username=cu.username if cu else "system",
        role_code=getattr(cu, "role_code", None),
        client_ip=context.client_ip.get(),
        user_agent=(context.user_agent.get() or "")[:300] or None,
        endpoint=(context.endpoint.get() or "")[:200] or None,
        correlation_id=context.correlation_id.get(),
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        old_values=json_safe(old),
        new_values=json_safe(new),
        reason=reason,
        created_at=datetime.now(timezone.utc),
        prev_hash=last.row_hash if last else GENESIS_HASH,
    )
    entry.row_hash = audit_hash(entry)
    db.add(entry)
    await db.flush()
    return entry


async def verify_audit_chain(db: AsyncSession, minimum_seq: int = 0) -> Dict[str, Any]:
    """Recompute every hash. `minimum_seq` is the last sequence seen by an earlier check (detects a cut tail)."""
    prev, count, seq = GENESIS_HASH, 0, 0
    while True:
        batch = (await db.execute(select(AuditLog).where(AuditLog.seq > seq).order_by(AuditLog.seq).limit(1000))).scalars().all()
        if not batch:
            break
        for e in batch:
            if e.seq != seq + 1 or e.prev_hash != prev or audit_hash(e) != e.row_hash:
                return {"valid": False, "checked": count, "last_seq": seq, "broken_at_seq": seq + 1}
            prev, seq, count = e.row_hash, e.seq, count + 1
        db.expunge_all()
    if seq < minimum_seq:
        return {"valid": False, "checked": count, "last_seq": seq, "broken_at_seq": seq + 1}
    return {"valid": True, "checked": count, "last_seq": seq, "broken_at_seq": None}


async def deny_as_missing(db: AsyncSession, cu: Any, entity_type: str, entity_id: Any, label: str) -> AppException:
    """BR-SEC-001: an out-of-scope record looks like a missing one, and the attempt is logged. Use: raise await ..."""
    await db.rollback()
    await audit(db, cu, "access.denied", entity_type, entity_id)
    await db.commit()
    return not_found(label)


async def log_export(db: AsyncSession, cu: Any, code: str, filters: Dict[str, Any], row_count: int) -> None:
    """BR-RPT-002 and NFR-SEC-006: log each export and cap them per user and hour. Caller commits."""
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    used = (await db.execute(select(func.count(ExportLog.id)).where(ExportLog.user_id == cu.id, ExportLog.created_at >= since))).scalar()
    if used >= get_settings().EXPORTS_PER_HOUR:
        raise too_many("EXPORT_LIMIT", "Export limit reached. Try again later.", 3600)
    db.add(ExportLog(user_id=cu.id, export_code=code, filters=json_safe(filters), row_count=row_count))
    await audit(db, cu, "export", code, None, new={"filters": filters, "rows": row_count})


# ----------------------------------------------------------------------------- list helpers
async def paginate(db: AsyncSession, stmt, page: int = 1, page_size: int = 25, max_page_size: int = 200):
    """Returns (rows, total, page, page_size)."""
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 25), max_page_size))
    total = (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar() or 0
    rows = (await db.execute(stmt.offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return rows, int(total), page, page_size


def apply_sort(stmt, model, sort: Optional[str], allowed: tuple[str, ...], default: str = "-created_at"):
    """`sort` like "name_en" or "-created_at"; only whitelisted columns are accepted."""
    key = (sort or default).strip()
    if key.lstrip("-") not in allowed:
        key = default
    column = getattr(model, key.lstrip("-"))
    return stmt.order_by(column.desc() if key.startswith("-") else column.asc(), model.id)


def like(q: str) -> str:
    esc = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{esc}%"


# ----------------------------------------------------------------------------- state and concurrency
def check_version(request: Request, obj: Any) -> None:
    """SRS 17.1: PATCH needs If-Match: <row_version>; a stale version is a conflict. Bumps the version."""
    raw = (request.headers.get("If-Match") or "").strip().strip('"')
    if not raw.isdigit():
        raise bad_request("IF_MATCH_REQUIRED", "Send the record version in the If-Match header")
    if int(raw) != obj.row_version:
        raise conflict(
            "VERSION_CONFLICT", "This record was changed by someone else. Reload it and try again.",
            "កំណត់ត្រានេះត្រូវបានអ្នកផ្សេងកែប្រែ។ សូមផ្ទុកឡើងវិញ", {"current_version": obj.row_version},
        )
    obj.row_version += 1


def assert_transition(transitions: Dict[str, list[str]], current: str, target: str, entity: str = "Record") -> None:
    """Enforce an SRS 'Allowed transitions' table. Raises 409 INVALID_STATE_TRANSITION otherwise."""
    if target not in transitions.get(current, []):
        raise conflict(
            "INVALID_STATE_TRANSITION",
            f"{entity} cannot move from {current} to {target}",
            f"{entity} មិនអាចប្តូរពី {current} ទៅ {target} បានទេ",
            {"current": current, "target": target, "allowed": transitions.get(current, [])},
        )
