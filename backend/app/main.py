import asyncio
import logging
import re
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.api.v1 import accounting, agreements, approvals, assets, audit, auth, billing, dashboard, deposits, documents, expenses, inspections, leases, maintenance, notifications, org, payments, portal, properties, reports, tenants, units, users, utilities
# __MODULE_ROUTER_IMPORTS__
from app.core import context
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal, Base, engine
from app.core.deps import resolve_client_ip
from app.core.exceptions import AppException, conflict
from app.services.jobs import daily_jobs
from app.services.seed import seed_initial_data
import app.models  # noqa: F401  (registers every table on Base.metadata)

settings = get_settings()
logger = logging.getLogger("app")


async def _housekeeping_loop() -> None:
    """Periodic background jobs. Keep each job idempotent and record a BackgroundJobRun row."""
    interval = max(30, int(settings.HOUSEKEEPING_INTERVAL_SECONDS))
    try:
        await asyncio.sleep(5)
        while True:
            try:
                async with AsyncSessionLocal() as db:
                    await daily_jobs(db)
                    # __HOUSEKEEPING_JOBS__
            except Exception as exc:  # pragma: no cover
                logger.warning("Background housekeeping iteration failed: %s", exc)
            await asyncio.sleep(interval)
    except asyncio.CancelledError:
        return


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Creates missing tables on start-up. Changes to existing tables go through Alembic.
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as db:
        await seed_initial_data(db)

    worker_task = None
    if settings.ENABLE_BACKGROUND_WORKER and settings.ENVIRONMENT != "test":
        worker_task = asyncio.create_task(_housekeeping_loop())
    try:
        yield
    finally:
        if worker_task is not None:
            worker_task.cancel()
            await worker_task


_docs = settings.ENVIRONMENT != "production"  # SRS 17.1: Swagger UI only outside production
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    openapi_url=f"{settings.API_V1_PREFIX}/openapi.json" if _docs else None,
    docs_url="/docs" if _docs else None,
    redoc_url=None,
    lifespan=lifespan,
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    given = request.headers.get("X-Request-ID") or ""
    req_id = given if re.fullmatch(r"[A-Za-z0-9-]{8,64}", given) else str(uuid.uuid4())
    path = request.url.path
    if "/documents/content/" in path:  # the last part is a signed link: keep it out of the logs
        path = path.rsplit("/", 1)[0] + "/…"
    context.correlation_id.set(req_id)
    context.client_ip.set(resolve_client_ip(request))
    context.user_agent.set(request.headers.get("User-Agent"))
    context.endpoint.set(f"{request.method} {path}")
    response = await call_next(request)
    response.headers["X-Request-ID"] = req_id
    if path.startswith(settings.API_V1_PREFIX):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# Added after the function middleware so that it wraps it and also covers error responses.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _envelope(exc: AppException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.detail, headers=exc.headers)


@app.exception_handler(AppException)
async def app_exception_handler(request: Request, exc: AppException):
    return _envelope(exc)


@app.exception_handler(IntegrityError)
async def integrity_exception_handler(request: Request, exc: IntegrityError):
    """Two requests raced past the same check; the database constraint decided."""
    logger.warning("Integrity error on %s: %s", context.endpoint.get(), type(exc.orig).__name__)
    if "ex_unit_overlap" in str(exc.orig):  # BR-AGR-002, the last line of defence on PostgreSQL
        return _envelope(conflict("UNIT_NOT_AVAILABLE", "Another agreement has just taken this unit for these dates", "កិច្ចសន្យាផ្សេងទើបតែយកបន្ទប់នេះសម្រាប់កាលបរិច្ឆេទទាំងនេះ"))
    if "uq_invoice_line_once" in str(exc.orig) or "invoice_lines.dedupe_key" in str(exc.orig):  # BR-BILL-001
        return _envelope(conflict("ALREADY_INVOICED", "This charge was already invoiced for the period", "ថ្លៃនេះបានចេញវិក្កយបត្ររួចហើយ"))
    return _envelope(conflict("CONFLICT", "The record conflicts with existing data. Reload and try again.", "ទិន្នន័យប៉ះទង្គិចគ្នា សូមផ្ទុកឡើងវិញ"))


@app.exception_handler(Exception)
async def unexpected_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s", request.url.path, exc_info=exc)
    return _envelope(AppException(500, "INTERNAL_ERROR", "Something went wrong. Try again or contact the administrator.", "មានបញ្ហាប្រព័ន្ធ សូមព្យាយាមម្តងទៀត"))


# Fields that exist on records but are set by the system or by action endpoints (SRS 17.1).
SYSTEM_FIELDS = {
    "id", "status", "row_version", "created_at", "updated_at", "created_by", "code", "company_id", "branch_id", "tenant_code",
    "tenant_type", "classification", "version", "legal_hold", "seq", "mfa_enabled", "agreement_no", "base_price", "currency", "property_id", "unit_type_id",
    "invoice_no", "total", "subtotal", "outstanding", "balance", "payment_no", "receipt_no",
}


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errs, read_only = [], []
    for e in exc.errors():  # never echo the input: it may hold a password
        field = ".".join(str(x) for x in e.get("loc", []) if x != "body")
        if e.get("type") == "extra_forbidden" and field in SYSTEM_FIELDS:
            read_only.append(field)
        errs.append({"field": field, "message_en": e.get("msg", "Invalid input").removeprefix("Value error, "), "message_km": "ទិន្នន័យបញ្ចូលមិនត្រឹមត្រូវ"})
    if read_only:
        return _envelope(AppException(422, "READ_ONLY_FIELD", "These fields cannot be changed here: " + ", ".join(read_only), "វាលទាំងនេះមិនអាចកែប្រែបានទេ", errs))
    return _envelope(AppException(422, "ERR_VALIDATION_FAILED", "Input validation failed", "ទិន្នន័យបញ្ចូលមិនត្រឹមត្រូវ", errs))


@app.get("/health/live")
async def health_live():
    return {"status": "live", "service": "erms-backend"}


@app.get("/health/ready")
async def health_ready():
    async with AsyncSessionLocal() as db:
        await db.execute(text("SELECT 1"))
    return {"status": "ready", "version": settings.APP_VERSION}


api_routers = [
    auth.router,
    users.router,
    approvals.router,
    audit.router,
    dashboard.router,
    notifications.router,
    notifications.rules_router,
    portal.router,
    assets.router,
    org.router,
    properties.router,
    units.router,
    tenants.router,
    agreements.router,
    inspections.router,
    documents.router,
    billing.router,
    payments.router,
    deposits.router,
    accounting.router,
    utilities.router,
    leases.router,
    maintenance.router,
    expenses.router,
    reports.router,
    # __MODULE_ROUTERS__
]
for r in api_routers:
    app.include_router(r, prefix=settings.API_V1_PREFIX)
