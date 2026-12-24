"""Background jobs. Each is idempotent and leaves a BackgroundJobRun row."""
import json
from datetime import timedelta
from decimal import Decimal
from typing import Any, Dict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import BackgroundJobRun
from app.models.base import as_utc, utc_now
from app.models.org import Company
from app.services.agreement_service import run_agreement_jobs
from app.services.asset_service import remind_documents
from app.services.online_payment import expire
from app.services.approval_service import notify_roles
from app.services.billing_service import propose_late_fees, release_income
from app.services.common import verify_audit_chain
from app.services.idempotency import forget_old_keys
from app.services.lease_service import run_lease_jobs
from app.services.maintenance_service import run_maintenance_jobs
from app.services.messaging import deliver_quietly, run_reminders
from app.services.payment_service import post_rounding
from app.services.posting import reconcile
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


async def run_reconciliation(db: AsyncSession) -> Dict[str, Any]:
    """BR-ACC-003: every subledger against its control account. Caller commits."""
    off = []
    for c in (await db.execute(select(Company))).scalars().all():
        off += [{"company": c.code, **r} for r in await reconcile(db, c.id) if Decimal(r["difference"]) != 0]
    db.add(BackgroundJobRun(job_name="reconciliation", status="FAILED" if off else "SUCCESS", summary=json.dumps({"differences": off})))
    if off:
        await notify_roles(db, ["ACCT"], "The ledger does not match the records", "; ".join(f"{r['label']}: {r['difference']} {r['currency']}" for r in off), "/accounting?tab=reconciliation", "CRITICAL")
    await db.flush()
    return {"differences": off}


async def last_run(db: AsyncSession, job: str) -> Any:
    return (await db.execute(select(BackgroundJobRun.ran_at).where(BackgroundJobRun.job_name == job).order_by(BackgroundJobRun.ran_at.desc()).limit(1))).scalar()


async def run_billing_jobs(db: AsyncSession) -> Dict[str, int]:
    done = {"income_released": await release_income(db), "late_fees_proposed": await propose_late_fees(db), "rounding_posted": await post_rounding(db)}
    if done["late_fees_proposed"]:
        await notify_roles(db, ["ACCT"], f"{done['late_fees_proposed']} late fees to review", "Issue or discard the proposed late fees.", "/invoices?type=LATE_FEE&status=DRAFT")
    return done


async def daily_jobs(db: AsyncSession) -> None:
    """Runs with every housekeeping round; each part does nothing when there is nothing to do."""
    await apply_due_prices(db)
    await db.commit()
    done = {**await run_agreement_jobs(db), "terminated": await run_lease_jobs(db)}
    if any(done.values()):
        db.add(BackgroundJobRun(job_name="agreements", status="SUCCESS", summary=json.dumps(done)))
        await db.commit()
    done = await run_maintenance_jobs(db)
    if any(done.values()):
        db.add(BackgroundJobRun(job_name="maintenance", status="SUCCESS", summary=json.dumps(done)))
        await db.commit()
    done = await run_billing_jobs(db)
    if any(done.values()):
        db.add(BackgroundJobRun(job_name="billing", status="SUCCESS", summary=json.dumps(done)))
        await db.commit()
    await expire(db)
    if n := await run_reminders(db) + await remind_documents(db):
        db.add(BackgroundJobRun(job_name="reminders", status="SUCCESS", summary=json.dumps({"messages": n})))
        await db.commit()
    await deliver_quietly()
    for job, run in (("reconciliation", run_reconciliation), ("audit_verification", run_audit_verification)):
        last = await last_run(db, job)
        if last is None or utc_now() - as_utc(last) > timedelta(hours=24):
            await run(db)
            await forget_old_keys(db)
            await db.commit()
