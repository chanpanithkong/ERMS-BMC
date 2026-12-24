"""Reports and their files (SRS module RPT)."""
import logging
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, Literal, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, Response
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.org import company_ids
from app.core.database import AsyncSessionLocal, get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, forbidden, not_found
from app.core.security import decrypt_bytes, encrypt_bytes
from app.models.auth import Notification
from app.models.base import as_utc, utc_now
from app.models.ledger import ReportFile
from app.models.org import Company
from app.models.property import Property
from app.schemas.common import StrictModel, ok
from app.services import report_base as rb
from app.services import reports  # noqa: F401  fills the registry
from app.services.common import json_safe, log_export
from app.services.storage_service import load_object, store_object

router = APIRouter(tags=["Reports"])
logger = logging.getLogger("erms.reports")
SCREEN_ROWS, DIRECT_ROWS, KEEP_DAYS = 1000, 5000, 7
view = require_permission("reports", "view")


class Filters(StrictModel):
    company_id: Optional[uuid.UUID] = None
    branch_id: Optional[uuid.UUID] = None
    property_id: Optional[uuid.UUID] = None
    tenant_id: Optional[uuid.UUID] = None
    unit_type_id: Optional[uuid.UUID] = None
    category_id: Optional[uuid.UUID] = None
    account_id: Optional[uuid.UUID] = None
    utility_id: Optional[uuid.UUID] = None
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    as_of: Optional[date] = None
    year: Optional[int] = Field(default=None, ge=2000, le=2100)
    days: Optional[int] = Field(default=None, ge=0, le=3650)
    status: Optional[str] = Field(default=None, max_length=20)
    method: Optional[str] = Field(default=None, max_length=15)
    max_price: Optional[Decimal] = Field(default=None, ge=0)
    min_size: Optional[Decimal] = Field(default=None, ge=0)
    currency: Optional[Literal["USD", "KHR"]] = None  # show everything in this currency


async def company_of(db: AsyncSession, cu: CurrentUser, company_id: Optional[uuid.UUID]) -> Company:
    """The user's company; for users with single properties the company of those."""
    mine = Company.id.in_(company_ids(cu)) | Company.id.in_(select(Property.company_id).where(cu.property_filter()))
    q = select(Company).where(mine).order_by(Company.code)
    c = (await db.execute(q.where(Company.id == company_id) if company_id else q)).scalars().first()
    if c is None:
        raise not_found("Company")
    return c


async def the_report(db: AsyncSession, cu: CurrentUser, code: str, f: Filters) -> rb.Report:
    r = rb.REPORTS.get(code)
    if r is None:
        raise not_found("Report")
    if not rb.allowed(cu, r):
        raise forbidden("You do not have access to this report")
    if f.property_id and (await db.execute(select(Property.id).where(Property.id == f.property_id, cu.property_filter()))).first() is None:
        raise not_found("Property")
    return r


@router.get("/reports")
async def list_reports(cu: CurrentUser = Depends(view)):
    """The catalogue: only what the user may open."""
    can = cu.has_permission("reports", "export")
    return ok([{"code": r.code, "name_en": r.name[0], "name_km": r.name[1], "group": r.group, "filters": r.filters, "period": r.period, "formats": r.formats if can else []} for r in rb.REPORTS.values() if rb.allowed(cu, r)])


@router.get("/reports/files")
async def my_files(cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(ReportFile).where(ReportFile.user_id == cu.id, ReportFile.created_at >= utc_now() - timedelta(days=KEEP_DAYS)).order_by(ReportFile.created_at.desc()).limit(20))).scalars()
    return ok([{"id": str(f.id), "report_code": f.report_code, "file_name": f.file_name, "status": f.status, "row_count": f.row_count, "created_at": as_utc(f.created_at).isoformat()} for f in rows])


@router.get("/reports/files/{file_id}")
async def get_file(file_id: uuid.UUID, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    f = (await db.execute(select(ReportFile).where(ReportFile.id == file_id, ReportFile.user_id == cu.id))).scalar_one_or_none()
    if f is None or f.status == "FAILED" or (f.expires_at and as_utc(f.expires_at) < utc_now()):
        raise not_found("File")
    if f.status != "READY":
        raise conflict("NOT_READY", "The file is still being made", "ឯកសារកំពុងបង្កើត")
    r = rb.REPORTS.get(f.report_code)
    if r is None or not rb.allowed(cu, r):  # rights may have changed since
        raise forbidden("You do not have access to this report")
    data = await load_object(f.object_key, f.storage_backend)
    if data is None:
        raise not_found("File")
    return _file(decrypt_bytes(data), f.content_type, f.file_name)


@router.post("/reports/{code}")
async def run_report(code: str, f: Filters, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    r = await the_report(db, cu, code, f)
    d = await rb.run(db, cu, await company_of(db, cu, f.company_id), r, f)
    n = len(d["rows"])
    d["rows"] = d["rows"][:SCREEN_ROWS]
    return ok({**rb.as_json(d), "row_count": n, "truncated": n > SCREEN_ROWS})


class ExportBody(Filters):
    format: Literal["PDF", "XLSX", "CSV"]
    language: Literal["EN", "KM"] = "EN"


def _file(data: bytes, kind: str, name: str) -> Response:
    return Response(data, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/reports/{code}/export")
async def export_report(code: str, payload: ExportBody, tasks: BackgroundTasks, cu: CurrentUser = Depends(require_permission("reports", "export")), db: AsyncSession = Depends(get_db)):
    """BR-RPT-002: every file is recorded. A large one is made in the background and announced by a notification."""
    r = await the_report(db, cu, code, payload)
    if payload.format not in r.formats:
        raise conflict("FORMAT_NOT_AVAILABLE", f"This report is available as {', '.join(r.formats)}", "ទម្រង់នេះមិនមានសម្រាប់របាយការណ៍នេះទេ")
    company = await company_of(db, cu, payload.company_id)
    d = await rb.run(db, cu, company, r, payload)
    make, kind, ending = rb.FILES[payload.format]
    name, asked = f"{r.code}-{date.today():%Y%m%d}.{ending}", {k: v for k, v in payload.model_dump().items() if v is not None}
    await log_export(db, cu, r.code, asked, len(d["rows"]))
    if len(d["rows"]) <= DIRECT_ROWS:
        await db.commit()
        return _file(make(d, payload.language), kind, name)
    f = ReportFile(id=uuid.uuid4(), user_id=cu.id, report_code=r.code, file_name=name, content_type=kind, filters=json_safe(asked), row_count=len(d["rows"]), expires_at=utc_now() + timedelta(days=KEEP_DAYS))
    db.add(f)
    await db.commit()
    tasks.add_task(_make_file, f.id, make, d, payload.language)
    return ok({"file_id": str(f.id), "status": f.status, "row_count": f.row_count})


async def _make_file(file_id: uuid.UUID, make: Any, d: Dict[str, Any], language: str) -> None:
    from starlette.concurrency import run_in_threadpool
    async with AsyncSessionLocal() as db:
        f = await db.get(ReportFile, file_id)
        try:
            f.object_key = f"reports/{f.id}"
            f.storage_backend = await store_object(f.object_key, encrypt_bytes(await run_in_threadpool(make, d, language)), "application/octet-stream")
            f.status = "READY"
        except Exception:
            logger.exception("Report file %s failed", file_id)
            f.status = "FAILED"
        done = f.status == "READY"
        db.add(Notification(user_id=f.user_id, title=f"{f.report_code} is ready" if done else f"{f.report_code} could not be made", message=f.file_name, href="/reports?tab=files", severity="INFO" if done else "WARNING"))
        await db.commit()
