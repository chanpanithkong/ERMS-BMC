"""Background jobs. Each is idempotent and leaves a BackgroundJobRun row."""
import json
from datetime import timedelta
from typing import Any, Dict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import BackgroundJobRun
from app.models.base import as_utc, utc_now
from app.services.agreement_service import run_agreement_jobs
from app.services.approval_service import notify_roles
from app.services.common import verify_audit_chain
from app.services.unit_service import apply_due_prices


async def last_verified_seq(db: AsyncSession) -> int:
    run = (
        await db.execute(select(BackgroundJobRun).where(BackgroundJobRun.job_name == "audit_verification", BackgroundJobRun.status == "SUCCESS")
                         .order_by(BackgroundJobRun.ran_at.desc()).limit(1))
    ).scalar_one_or_none()
    return json.loads(run.summary)["last_seq"] if run else 0


async def run_audit_verification(db: AsyncSession) -> Dict[str, Any]:
    """BR-AUD-002. Caller commits."""
    result = await verify_audit_chain(db, await last_verified_seq(db))
    db.add(BackgroundJobRun(job_name="audit_verification", status="SUCCESS" if result["valid"] else "FAILED", summary=json.dumps(result)))
    if not result["valid"]:
        await notify_roles(db, ["OWNER", "AUDITOR"], "Audit log integrity check failed", f"First broken entry: {result['broken_at_seq']}", "/audit-logs", "CRITICAL")
    await db.flush()
    return result


async def daily_jobs(db: AsyncSession) -> None:
    """Runs with every housekeeping round; each part does nothing when there is nothing to do."""
    await apply_due_prices(db)
    await db.commit()
    done = await run_agreement_jobs(db)
    if any(done.values()):
        db.add(BackgroundJobRun(job_name="agreements", status="SUCCESS", summary=json.dumps(done)))
        await db.commit()
    last = (
        await db.execute(select(BackgroundJobRun.ran_at).where(BackgroundJobRun.job_name == "audit_verification").order_by(BackgroundJobRun.ran_at.desc()).limit(1))
    ).scalar()
    if last is None or utc_now() - as_utc(last) > timedelta(hours=24):
        await run_audit_verification(db)
        await db.commit()
