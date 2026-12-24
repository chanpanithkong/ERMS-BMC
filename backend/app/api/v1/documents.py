"""Document management (FR-DOC-001..009). Files are encrypted, private, and served only through 5-minute signed links."""
import re
import uuid
from datetime import date, timedelta
from typing import Any, Dict, Literal, Optional
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.accounting import the_journal
from app.api.v1.agreements import scoped_agreement
from app.api.v1.expenses import scoped_expense
from app.api.v1.finance_common import scoped
from app.api.v1.inspections import scoped_inspection
from app.api.v1.maintenance import scoped_request
from app.api.v1.org import scoped_company
from app.api.v1.properties import scoped_property
from app.api.v1.tenants import scoped_tenant
from app.api.v1.units import scoped_unit
from app.core import context
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import CurrentUser, load_current_user, require_permission
from app.core.exceptions import AppException, conflict, not_found, unauthorized, unprocessable
from app.core.security import create_download_token, decode_token, decrypt_bytes
from app.models.asset import AssetBooking
from app.models.auth import User
from app.models.base import as_utc, utc_now
from app.models.maintenance import WorkOrder
from app.models.document import Attachment, DocumentAccessLog, DocumentCategory, DocumentVersion
from app.schemas.common import Code, StrictModel, ok
from app.services.common import apply_changes, audit, get_system_settings, row
from app.services.document_service import add_version, locked_reason
from app.services.file_check import check_type, scan
from app.services.storage_service import load_object

router = APIRouter(prefix="/documents", tags=["Documents"])
EntityType = Literal["COMPANY", "PROPERTY", "TENANT", "UNIT", "AGREEMENT", "INSPECTION", "MAINTENANCE", "WORK_ORDER", "EXPENSE", "JOURNAL", "ASSET_BOOKING"]  # later modules add theirs here and in SCOPED
ENTITY_MODULE = {"COMPANY": "org", "PROPERTY": "properties", "TENANT": "tenants", "UNIT": "units", "AGREEMENT": "agreements", "INSPECTION": "inspections", "MAINTENANCE": "maintenance", "WORK_ORDER": "maintenance", "EXPENSE": "expenses", "ASSET_BOOKING": "agreements", "JOURNAL": "journals"}
SCOPED = {"COMPANY": scoped_company, "PROPERTY": scoped_property, "TENANT": scoped_tenant, "UNIT": scoped_unit, "AGREEMENT": scoped_agreement, "INSPECTION": scoped_inspection, "MAINTENANCE": scoped_request,
          "WORK_ORDER": lambda db, cu, i: scoped(db, cu, WorkOrder, i, "Work order"), "EXPENSE": scoped_expense, "ASSET_BOOKING": lambda db, cu, i: scoped(db, cu, AssetBooking, i, "Booking"), "JOURNAL": the_journal}
LEVEL = {"INTERNAL": 0, "CONFIDENTIAL": 1, "RESTRICTED": 2}


class CategoryBody(StrictModel):
    code: Code
    name_en: str = Field(..., min_length=2, max_length=100)
    name_km: Optional[str] = Field(default=None, max_length=100)
    classification: Literal["RESTRICTED", "CONFIDENTIAL", "INTERNAL"]
    retention_months: Optional[int] = Field(default=None, ge=1, le=600)
    is_active: bool = True


class DeleteBody(StrictModel):
    reason: str = Field(..., min_length=3, max_length=500)


class HoldBody(StrictModel):
    legal_hold: bool
    reason: str = Field(..., min_length=3, max_length=500)


async def _check_entity(db: AsyncSession, cu: CurrentUser, entity_type: str, entity_id: uuid.UUID) -> None:
    if not cu.has_permission(ENTITY_MODULE[entity_type], "view"):
        raise not_found("Document")
    await SCOPED[entity_type](db, cu, entity_id)


async def _check_open(db: AsyncSession, entity_type: str, entity_id: uuid.UUID, attachment_id: Optional[uuid.UUID] = None) -> None:
    """BR-AGR-001, BR-INS-002: files of executed agreements and completed inspections stay as they are."""
    reason = await locked_reason(db, entity_type, entity_id, attachment_id)
    if reason:
        raise conflict("DOCUMENT_LOCKED", reason, "ឯកសារនេះត្រូវបានចាក់សោ មិនអាចកែប្រែបានទេ")


def _may_see(cu: CurrentUser, entity_type: str, classification: str) -> bool:
    if classification == "RESTRICTED":
        return cu.has_permission("documents_sensitive", "view")
    if classification == "CONFIDENTIAL" and entity_type == "TENANT":
        return cu.has_permission("tenant_details", "view")
    return True


def _log(db: AsyncSession, cu: CurrentUser, a: Attachment, action: str, version: Optional[int] = None) -> None:
    db.add(DocumentAccessLog(attachment_id=a.id, user_id=cu.id, action=action, version_no=version, ip_address=context.client_ip.get()))


async def _document(db: AsyncSession, cu: CurrentUser, attachment_id: uuid.UUID, action: str = "view") -> Attachment:
    """BR-DOC-001: any refusal is a 404 and is logged (AT-DOC-01)."""
    a = (await db.execute(select(Attachment).where(Attachment.id == attachment_id, Attachment.deleted_at.is_(None)))).scalar_one_or_none()
    if a is None:
        raise not_found("Document")
    allowed = _may_see(cu, a.entity_type, a.classification)
    if allowed and a.classification == "RESTRICTED":
        allowed = cu.has_permission("documents_sensitive", action)
    if allowed:
        try:
            await _check_entity(db, cu, a.entity_type, a.entity_id)
        except AppException:
            allowed = False
    if not allowed:
        await db.rollback()
        db.add(DocumentAccessLog(attachment_id=attachment_id, user_id=cu.id, action="DENIED", ip_address=context.client_ip.get()))
        await audit(db, cu, "document.access_denied", "Attachment", attachment_id)
        await db.commit()
        raise not_found("Document")
    return a


async def _read_upload(db: AsyncSession, file: UploadFile) -> tuple[str, str, bytes, str]:
    limit = (await get_system_settings(db)).max_upload_mb
    data = await file.read(limit * 1024 * 1024 + 1)
    if len(data) > limit * 1024 * 1024:
        raise unprocessable("FILE_TOO_LARGE", f"The file is larger than {limit} MB", f"ឯកសារធំជាង {limit} MB")
    name = re.sub(r"[\x00-\x1f\\/:*?\"<>|]", "_", (file.filename or "file").strip())[-200:]
    content_type = check_type(name, data)
    return name, content_type, data, await scan(data)


def _public(v: DocumentVersion, names: Dict[Any, str]) -> Dict[str, Any]:
    return {**row(v, "object_key", "storage_backend", "attachment_id"), "uploaded_by": names.get(v.uploaded_by)}


# ------------------------------------------------------------------------------- categories
@router.get("/categories")
async def list_categories(cu: CurrentUser = Depends(require_permission("documents", "view")), db: AsyncSession = Depends(get_db)):
    return ok([row(r) for r in (await db.execute(select(DocumentCategory).order_by(DocumentCategory.name_en))).scalars()])


@router.put("/categories")
async def save_category(payload: CategoryBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    c = (await db.execute(select(DocumentCategory).where(DocumentCategory.code == payload.code))).scalar_one_or_none()
    if c is None:
        c = DocumentCategory(**payload.model_dump(), created_by=cu.id)
        db.add(c)
        old, new = None, payload.model_dump()
    else:
        old, new = apply_changes(c, payload.model_dump())
    await audit(db, cu, "document_category.saved", "DocumentCategory", c.id, old=old, new=new)
    await db.commit()
    return ok(row(c))


# ------------------------------------------------------------------------------- documents
@router.get("")
async def list_documents(entity_type: EntityType, entity_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("documents", "view")), db: AsyncSession = Depends(get_db)):
    await _check_entity(db, cu, entity_type, entity_id)
    q = (select(Attachment, DocumentCategory).join(DocumentCategory, DocumentCategory.id == Attachment.category_id)
         .where(Attachment.entity_type == entity_type, Attachment.entity_id == entity_id, Attachment.deleted_at.is_(None)).order_by(Attachment.created_at.desc()))
    found = [(a, c) for a, c in (await db.execute(q)).all() if _may_see(cu, entity_type, a.classification)]
    names = dict((await db.execute(select(User.id, User.username))).tuples().all())
    versions: Dict[uuid.UUID, list] = {}
    for v in (await db.execute(select(DocumentVersion).where(DocumentVersion.attachment_id.in_([a.id for a, _ in found])).order_by(DocumentVersion.version_no.desc()))).scalars():
        versions.setdefault(v.attachment_id, []).append(_public(v, names))
    return ok([{**row(a, "deleted_at", "deleted_by", "delete_reason"), "category_en": c.name_en, "category_km": c.name_km, "versions": versions.get(a.id, [])} for a, c in found])


@router.post("", status_code=201)
async def upload_document(
    entity_type: EntityType = Form(...), entity_id: uuid.UUID = Form(...), category_id: uuid.UUID = Form(...), title: str = Form(..., min_length=2, max_length=200),
    classification: Optional[Literal["RESTRICTED", "CONFIDENTIAL", "INTERNAL"]] = Form(default=None), document_date: Optional[date] = Form(default=None),
    expiry_date: Optional[date] = Form(default=None), file: UploadFile = File(...),
    cu: CurrentUser = Depends(require_permission("documents", "create")), db: AsyncSession = Depends(get_db),
):
    await _check_entity(db, cu, entity_type, entity_id)
    await _check_open(db, entity_type, entity_id)
    cat = await db.get(DocumentCategory, category_id)
    if cat is None or not cat.is_active:
        raise unprocessable("INVALID_CATEGORY", "Choose an active document category")
    # A document may be stricter than its category, never looser.
    level = max((classification or cat.classification, cat.classification), key=LEVEL.__getitem__)
    if level == "RESTRICTED" and not cu.has_permission("documents_sensitive", "create"):
        raise not_found("Document category")
    upload = await _read_upload(db, file)
    a = Attachment(entity_type=entity_type, entity_id=entity_id, category_id=cat.id, classification=level, title=title.strip(),
                   document_date=document_date, expiry_date=expiry_date, created_by=cu.id)
    db.add(a)
    await db.flush()
    v = await add_version(db, a, upload, cu.id)
    _log(db, cu, a, "UPLOAD", 1)
    await audit(db, cu, f"{entity_type.lower()}.document_uploaded", "Attachment", a.id,
                new={"entity_id": entity_id, "category": cat.code, "classification": level, "file_name": v.file_name, "sha256": v.sha256})
    await db.commit()
    return ok({"id": str(a.id), "classification": level, "version": 1, "scan_status": v.scan_status})


@router.post("/{attachment_id}/versions", status_code=201)
async def replace_document(attachment_id: uuid.UUID, file: UploadFile = File(...), cu: CurrentUser = Depends(require_permission("documents", "update")), db: AsyncSession = Depends(get_db)):
    found = await _document(db, cu, attachment_id, "update")
    await _check_open(db, found.entity_type, found.entity_id, found.id)
    upload = await _read_upload(db, file)
    a = (await db.execute(select(Attachment).where(Attachment.id == attachment_id).with_for_update().execution_options(populate_existing=True))).scalar_one()
    a.current_version += 1
    v = await add_version(db, a, upload, cu.id)
    _log(db, cu, a, "REPLACE", v.version_no)
    await audit(db, cu, "document.replaced", "Attachment", a.id, new={"version": v.version_no, "file_name": v.file_name, "sha256": v.sha256})
    await db.commit()
    return ok({"id": str(a.id), "version": v.version_no})


@router.post("/{attachment_id}/download")
async def create_download_link(attachment_id: uuid.UUID, version: Optional[int] = None, cu: CurrentUser = Depends(require_permission("documents", "view")), db: AsyncSession = Depends(get_db)):
    a = await _document(db, cu, attachment_id)
    v = (await db.execute(select(DocumentVersion).where(DocumentVersion.attachment_id == a.id, DocumentVersion.version_no == (version or a.current_version)))).scalar_one_or_none()
    if v is None:
        raise not_found("Document version")
    _log(db, cu, a, "DOWNLOAD", v.version_no)
    if a.classification == "RESTRICTED":
        await audit(db, cu, "document.sensitive_accessed", "Attachment", a.id, new={"version": v.version_no})
    await db.commit()
    token = create_download_token(str(v.id), str(cu.id))
    return ok({"url": f"{get_settings().API_V1_PREFIX}/documents/content/{token}", "expires_in": 300})


@router.get("/content/{token}")
async def serve_content(token: str, db: AsyncSession = Depends(get_db)):
    """The signed link is the credential. Rights are checked again, so a revoked user cannot use an old link."""
    try:
        p = decode_token(token)
        if p.get("type") != "download":
            raise ValueError
        version_id, user_id = uuid.UUID(p["ver"]), uuid.UUID(p["sub"])
    except Exception:
        raise unauthorized("LINK_EXPIRED", "This download link is invalid or expired")
    v = await db.get(DocumentVersion, version_id)
    cu = await load_current_user(db, user_id)
    if v is None or cu is None or cu.user.status != "ACTIVE" or not cu.has_permission("documents", "view"):
        raise not_found("Document")
    await _document(db, cu, v.attachment_id)
    blob = await load_object(v.object_key, v.storage_backend)
    if blob is None:
        raise not_found("Document file")
    return Response(decrypt_bytes(blob), media_type=v.content_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(v.file_name)}", "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/{attachment_id}/legal-hold")
async def set_legal_hold(attachment_id: uuid.UUID, payload: HoldBody, cu: CurrentUser = Depends(require_permission("documents", "delete")), db: AsyncSession = Depends(get_db)):
    a = await _document(db, cu, attachment_id, "update")
    old, a.legal_hold = a.legal_hold, payload.legal_hold
    await audit(db, cu, "document.legal_hold_changed", "Attachment", a.id, old={"legal_hold": old}, new={"legal_hold": a.legal_hold}, reason=payload.reason)
    await db.commit()
    return ok({"id": str(a.id), "legal_hold": a.legal_hold})


@router.post("/{attachment_id}/delete")
async def delete_document(attachment_id: uuid.UUID, payload: DeleteBody, cu: CurrentUser = Depends(require_permission("documents", "delete")), db: AsyncSession = Depends(get_db)):
    """Soft delete: hidden from everyone, file kept until disposal under the retention policy."""
    a = await _document(db, cu, attachment_id, "delete")
    await _check_open(db, a.entity_type, a.entity_id, a.id)
    if a.legal_hold:
        raise conflict("LEGAL_HOLD", "The document is under legal hold and cannot be deleted", "ឯកសារនេះស្ថិតក្រោមការរក្សាទុកតាមផ្លូវច្បាប់")
    a.deleted_at, a.deleted_by, a.delete_reason = utc_now(), cu.id, payload.reason
    _log(db, cu, a, "DELETE", a.current_version)
    await audit(db, cu, "document.deleted", "Attachment", a.id, old={"title": a.title}, reason=payload.reason)
    await db.commit()
    return ok({"deleted": True})


@router.get("/{attachment_id}/access-log")
async def access_log(attachment_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("audit", "view")), db: AsyncSession = Depends(get_db)):
    q = select(DocumentAccessLog, User.username).outerjoin(User, User.id == DocumentAccessLog.user_id).where(DocumentAccessLog.attachment_id == attachment_id).order_by(DocumentAccessLog.created_at.desc()).limit(500)
    return ok([{**row(log), "username": name} for log, name in (await db.execute(q)).all()])


@router.get("/retention-due")
async def retention_due(cu: CurrentUser = Depends(require_permission("audit", "view")), db: AsyncSession = Depends(get_db)):
    """FR-DOC-008: documents past their retention period and not on hold. Disposal itself waits for decision D-20."""
    q = select(Attachment, DocumentCategory).join(DocumentCategory, DocumentCategory.id == Attachment.category_id).where(
        DocumentCategory.retention_months.is_not(None), Attachment.legal_hold.is_(False))
    out = []
    for a, c in (await db.execute(q)).all():
        due = as_utc(a.created_at) + timedelta(days=c.retention_months * 365.25 / 12)
        if due <= utc_now():
            out.append({"id": str(a.id), "title": a.title, "category": c.name_en, "entity_type": a.entity_type, "due_since": due.date().isoformat()})
    return ok(out)
