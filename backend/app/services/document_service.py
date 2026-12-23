"""Storing files for other modules, and the rule which files may no longer change."""
import hashlib
import uuid
from typing import Any, Optional
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import context
from app.core.security import encrypt_bytes
from app.models.agreement import AgreementVersion
from app.models.document import Attachment, DocumentAccessLog, DocumentCategory, DocumentVersion
from app.models.inspection import Inspection
from app.services.storage_service import store_object


async def add_version(db: AsyncSession, a: Attachment, upload: tuple[str, str, bytes, str], user_id: Optional[uuid.UUID]) -> DocumentVersion:
    name, content_type, data, scan_status = upload
    key = f"{a.entity_type.lower()}/{a.id}/{uuid.uuid4().hex}"
    backend = await store_object(key, encrypt_bytes(data), "application/octet-stream")
    v = DocumentVersion(attachment_id=a.id, version_no=a.current_version, file_name=name, content_type=content_type, size_bytes=len(data),
                        sha256=hashlib.sha256(data).hexdigest(), scan_status=scan_status, storage_backend=backend, object_key=key, uploaded_by=user_id)
    db.add(v)
    return v


async def store_generated(db: AsyncSession, cu: Any, *, entity_type: str, entity_id: uuid.UUID, category: str, title: str, file_name: str, data: bytes) -> Attachment:
    """Keep a PDF the system produced. Caller commits."""
    cat = (await db.execute(select(DocumentCategory).where(DocumentCategory.code == category))).scalar_one()
    a = Attachment(entity_type=entity_type, entity_id=entity_id, category_id=cat.id, classification=cat.classification, title=title, current_version=1, created_by=cu.id)
    db.add(a)
    await db.flush()
    await add_version(db, a, (file_name, "application/pdf", data, "CLEAN"), cu.id)
    db.add(DocumentAccessLog(attachment_id=a.id, user_id=cu.id, action="UPLOAD", version_no=1, ip_address=context.client_ip.get()))
    return a


async def locked_reason(db: AsyncSession, entity_type: str, entity_id: uuid.UUID, attachment_id: Optional[uuid.UUID] = None) -> Optional[str]:
    if entity_type == "INSPECTION":
        status = (await db.execute(select(Inspection.status).where(Inspection.id == entity_id))).scalar_one_or_none()
        return "The inspection is completed. Add a note instead." if status == "COMPLETED" else None
    if entity_type == "AGREEMENT" and attachment_id:
        q = select(AgreementVersion.id).where(AgreementVersion.agreement_id == entity_id, AgreementVersion.version_status.in_(("EXECUTED", "SUPERSEDED")),
                                              or_(AgreementVersion.document_attachment_id == attachment_id, AgreementVersion.signed_attachment_id == attachment_id))
        return "This file belongs to an executed agreement" if (await db.execute(q.limit(1))).first() else None
    return None
