"""Maintenance from request to verified work and its costs (SRS 6.12, WF-11, BR-MNT-001/002)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, unprocessable
from app.models.agreement import AgreementUnit, RentalAgreement
from app.models.auth import ApprovalRequest, Notification
from app.models.base import as_utc, utc_now
from app.models.expense import ExpenseCategory
from app.models.maintenance import MaintenanceHistory, MaintenanceRequest, MaintenanceSchedule, WorkOrder
from app.models.org import Branch, Company
from app.models.property import Property
from app.models.unit import RentableUnit
from app.services import billing_service as bs
from app.services import expense_service, posting
from app.services.agreement_service import notify_property
from app.services.approval_service import create_request, notify_roles, on_decision
from app.services.common import assert_transition, audit
from app.services.numbering import next_number
from app.services.options import option

ZERO = Decimal("0")
TRANSITIONS = {
    "SUBMITTED": ["UNDER_REVIEW", "CANCELLED"], "UNDER_REVIEW": ["APPROVED", "REJECTED", "CANCELLED"], "APPROVED": ["ASSIGNED", "CANCELLED"], "ASSIGNED": ["IN_PROGRESS", "CANCELLED"],
    "IN_PROGRESS": ["AWAITING_PARTS", "COMPLETED"], "AWAITING_PARTS": ["IN_PROGRESS"], "COMPLETED": ["VERIFIED", "IN_PROGRESS"], "VERIFIED": [], "REJECTED": [], "CANCELLED": [],
}
EMERGENCY = {**TRANSITIONS, "SUBMITTED": ["UNDER_REVIEW", "ASSIGNED", "CANCELLED"], "UNDER_REVIEW": ["APPROVED", "ASSIGNED", "REJECTED", "CANCELLED"]}  # work starts before the approval
STATUS_TEXT = {"SUBMITTED": ("received", "បានទទួល"), "APPROVED": ("approved", "បានអនុម័ត"), "REJECTED": ("not approved", "មិនបានអនុម័ត"), "ASSIGNED": ("assigned", "បានចាត់តាំង"), "IN_PROGRESS": ("in progress", "កំពុងដំណើរការ"),
               "AWAITING_PARTS": ("waiting for parts", "រង់ចាំគ្រឿងបន្លាស់"), "COMPLETED": ("completed", "បានបញ្ចប់"), "VERIFIED": ("checked and closed", "បានពិនិត្យ និងបិទ"), "CANCELLED": ("cancelled", "បានលុបចោល")}


async def lock(db: AsyncSession, request_id: Any) -> MaintenanceRequest:
    return (await db.execute(select(MaintenanceRequest).where(MaintenanceRequest.id == uuid.UUID(str(request_id))).with_for_update().execution_options(populate_existing=True))).scalar_one()


async def move(db: AsyncSession, cu: Any, r: MaintenanceRequest, target: str, note: Optional[str] = None, **facts: Any) -> None:
    assert_transition(EMERGENCY if r.is_emergency else TRANSITIONS, r.status, target, "Maintenance request")
    old, r.status = r.status, target
    r.row_version = (r.row_version or 1) + 1
    db.add(MaintenanceHistory(request_id=r.id, from_status=old, to_status=target, note=note, user_id=cu.id if cu else None))
    await audit(db, cu, f"maintenance.{target.lower()}", "MaintenanceRequest", r.id, old={"status": old}, new={"status": target, "request_no": r.request_no, **facts}, reason=note)


async def tell_tenant(db: AsyncSession, r: MaintenanceRequest, wo: Optional[WorkOrder] = None) -> None:
    """FR-MNT-009: the tenant hears about each status and the planned visit. Queued here, sent after the commit."""
    from app.services.messaging import raise_event
    if r.tenant_id is None or r.status not in STATUS_TEXT:
        return
    visit = f"{wo.visit_on:%d/%m/%Y} {wo.visit_time or ''}".strip() if wo and wo.visit_on else ""
    await raise_event(db, "MAINTENANCE_STATUS", f"{r.id}:{r.status}:{visit}", {"number": r.request_no, "title": r.title, "status": STATUS_TEXT[r.status], "visit": visit}, tenant_id=r.tenant_id, prop=await db.get(Property, r.property_id),
                      href=f"/maintenance/{r.id}", tenant_href="/portal/requests")


async def tenant_of(db: AsyncSession, unit_id: Optional[uuid.UUID]) -> Optional[RentalAgreement]:
    if unit_id is None:
        return None
    q = select(RentalAgreement).join(AgreementUnit, AgreementUnit.agreement_id == RentalAgreement.id).where(AgreementUnit.unit_id == unit_id, AgreementUnit.blocking.is_(True), AgreementUnit.moved_in_on.is_not(None)).order_by(AgreementUnit.moved_in_on.desc()).limit(1)
    return (await db.execute(q)).scalar_one_or_none()


async def submit(db: AsyncSession, cu: Any, prop: Property, unit: Optional[RentableUnit], **values: Any) -> MaintenanceRequest:
    company = await db.get(Company, prop.company_id)
    a = await tenant_of(db, unit.id if unit else None)
    r = MaintenanceRequest(id=uuid.uuid4(), company_id=prop.company_id, property_id=prop.id, unit_id=unit.id if unit else None, tenant_id=a.primary_tenant_id if a else None, agreement_id=a.id if a else None, currency=company.base_currency,
                           request_no=await next_number(db, "MAINTENANCE", company, await db.get(Branch, prop.branch_id), prop.code), status="SUBMITTED", row_version=1, created_by=cu.id if cu else None, **values)
    if r.is_emergency:
        r.emergency_since = utc_now()
    db.add(r)
    await db.flush()
    db.add(MaintenanceHistory(request_id=r.id, to_status="SUBMITTED", user_id=r.created_by))
    await audit(db, cu, "maintenance.submitted", "MaintenanceRequest", r.id, new={"request_no": r.request_no, "title": r.title, "priority": r.priority, "emergency": r.is_emergency, "source": r.source})
    await notify_property(db, prop, ["PROPMGR"], f"{'Emergency' if r.is_emergency else 'Maintenance'} {r.request_no}: {r.title}", unit.code if unit else prop.name_en, f"/maintenance/{r.id}", "ERROR" if r.is_emergency else "INFO")
    return r


async def ask_approval(db: AsyncSession, cu: Any, r: MaintenanceRequest, kind: str, cost: Decimal, why: str, asked_by: Optional[uuid.UUID] = None) -> ApprovalRequest:
    req = await create_request(db, cu, request_type=kind, title=f"{r.request_no} {r.title}: {cost} {r.currency}", entity_type="MaintenanceRequest", entity_id=r.id, approver_roles=["PROPMGR", "GM", "OWNER"], payload={"cost": str(cost)}, reason=why,
                               limit_type="EXPENSE", amount=await posting.in_usd(db, r.company_id, cost, r.currency), property_id=r.property_id)
    if asked_by:
        req.requested_by = asked_by  # whoever wanted the repair cannot approve it
    return req


@on_decision("MAINTENANCE_COST")
async def _cost_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    r = await lock(db, req.entity_id)
    cost = Decimal(req.payload["cost"])
    if approved:
        r.approved_cost = cost
        if r.status == "UNDER_REVIEW":
            await move(db, cu, r, "APPROVED", approved_cost=cost)
        else:  # an emergency that is already being repaired
            await audit(db, cu, "maintenance.approved", "MaintenanceRequest", r.id, new={"approved_cost": cost, "status": r.status})
    elif r.status == "UNDER_REVIEW":
        await move(db, cu, r, "REJECTED")
    else:
        await audit(db, cu, "maintenance.emergency_rejected", "MaintenanceRequest", r.id, new={"cost": cost})
        await notify_property(db, await db.get(Property, r.property_id), ["PROPMGR"], f"{r.request_no}: the emergency cost was not approved", "Decide how to go on and submit a new estimate.", f"/maintenance/{r.id}", "ERROR")


@on_decision("MAINTENANCE_OVERRUN")
async def _overrun_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    r = await lock(db, req.entity_id)
    if approved:
        r.approved_cost = Decimal(req.payload["cost"])
    await audit(db, cu, "maintenance.overrun_approved" if approved else "maintenance.overrun_rejected", "MaintenanceRequest", r.id, new={"cost": req.payload["cost"]})


async def orders_of(db: AsyncSession, r: MaintenanceRequest) -> List[WorkOrder]:
    return list((await db.execute(select(WorkOrder).where(WorkOrder.request_id == r.id).order_by(WorkOrder.created_at))).scalars())


async def actual(db: AsyncSession, r: MaintenanceRequest) -> Decimal:
    return sum((w.actual_cost for w in await orders_of(db, r) if w.status != "CANCELLED"), ZERO)


async def ceiling(db: AsyncSession, r: MaintenanceRequest) -> Optional[Decimal]:
    """BR-MNT-001: the cost that needs no new approval."""
    return None if r.approved_cost is None else r.approved_cost * (1 + Decimal(await option(db, "cost_overrun_pct")) / 100)


async def follow(db: AsyncSession, cu: Any, r: MaintenanceRequest, note: Optional[str] = None) -> None:
    """The request shows what its work orders are doing."""
    live = {w.status for w in await orders_of(db, r)} - {"CANCELLED"}
    target = "AWAITING_PARTS" if live == {"AWAITING_PARTS"} else "VERIFIED" if live == {"VERIFIED"} else "COMPLETED" if live and live <= {"COMPLETED", "VERIFIED"} else "ASSIGNED" if live == {"ASSIGNED"} else "IN_PROGRESS"
    path = {("ASSIGNED", "AWAITING_PARTS"): ["IN_PROGRESS"], ("ASSIGNED", "COMPLETED"): ["IN_PROGRESS"], ("AWAITING_PARTS", "COMPLETED"): ["IN_PROGRESS"], ("IN_PROGRESS", "VERIFIED"): ["COMPLETED"]}.get((r.status, target), [])
    if not live or r.status == target or target not in [*TRANSITIONS[r.status], *(["COMPLETED", "AWAITING_PARTS", "VERIFIED"] if path else [])]:
        return
    for step in [*path, target]:
        await move(db, cu, r, step, note)


async def finalize(db: AsyncSession, cu: Any, r: MaintenanceRequest, *, expense_date: date, vendor_id: Optional[uuid.UUID], vendor_invoice_no: Optional[str], category_id: Optional[uuid.UUID]) -> Dict[str, Any]:
    """FR-MNT-010: the whole cost is an expense; what the tenant is responsible for is charged on after approval."""
    if r.status not in ("COMPLETED", "VERIFIED"):
        raise conflict("INVALID_STATE_TRANSITION", "The costs are final only after the work is completed", "ការចំណាយសម្រេចបានតែក្រោយពេលការងារបញ្ចប់")
    if r.costs_status != "OPEN":
        raise conflict("COSTS_FINAL", "The costs were already finalised", "ការចំណាយបានសម្រេចរួចហើយ")
    if (await db.execute(select(ApprovalRequest.id).where(ApprovalRequest.entity_type == "MaintenanceRequest", ApprovalRequest.entity_id == str(r.id), ApprovalRequest.status == "PENDING").limit(1))).first():
        raise conflict("REQUEST_PENDING", "The cost is still waiting for approval", "ការចំណាយកំពុងរង់ចាំការអនុម័ត")
    cost, most = await actual(db, r), await ceiling(db, r)
    if cost > 0 and (most is None or cost > most):
        raise conflict("COST_NOT_APPROVED", "The actual cost is above the approved cost. Ask for approval again.", "ចំណាយជាក់ស្តែងលើសពីចំណាយដែលបានអនុម័ត", {"approved": str(r.approved_cost), "actual": str(cost)})
    prop = await db.get(Property, r.property_id)
    if cost > 0:
        q = select(ExpenseCategory).where(ExpenseCategory.id == category_id if category_id else ExpenseCategory.code == "REPAIR")
        category = (await db.execute(q)).scalar_one_or_none()
        if category is None:
            raise unprocessable("INVALID_CATEGORY", "Choose an expense category")
        e = await expense_service.create(db, cu, prop=prop, category=category, description=f"{r.request_no} {r.title}", amount=cost, currency=r.currency, expense_date=expense_date, vendor_id=vendor_id, vendor_invoice_no=vendor_invoice_no, unit_id=r.unit_id, request_id=r.id, approved=True)
        r.expense_id = e.id
    share = {"TENANT": Decimal(100), "SHARED": r.tenant_share_pct}.get(r.responsibility or "", ZERO)
    charge = bs.money(cost * share / 100, await bs.minor_units(db, r.currency))
    if charge > 0:
        if r.tenant_id is None:
            raise conflict("NO_TENANT", "No tenant is linked to this request, so nobody can be charged. Change the responsibility.", "គ្មានអ្នកជួលភ្ជាប់នឹងសំណើនេះទេ")
        r.tenant_charge, r.tenant_charge_status = charge, "PENDING"
        await create_request(db, cu, request_type="MAINTENANCE_CHARGE", title=f"Charge {charge} {r.currency} to the tenant for {r.request_no}", entity_type="MaintenanceRequest", entity_id=r.id, approver_roles=["PROPMGR", "GM", "OWNER"], reason=r.responsibility_basis or r.title, property_id=r.property_id)
    r.costs_status = "FINAL"
    r.row_version += 1
    await audit(db, cu, "maintenance.costs_final", "MaintenanceRequest", r.id, new={"actual": cost, "tenant_charge": charge, "expense_id": r.expense_id})
    return {"actual_cost": str(cost), "tenant_charge": str(charge), "expense_id": str(r.expense_id) if r.expense_id else None}


@on_decision("MAINTENANCE_CHARGE")
async def _charge_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    r = await lock(db, req.entity_id)
    r.tenant_charge_status = "APPROVED" if approved else "REJECTED"
    if approved:
        inv = await bs.draft(db, company_id=r.company_id, property_id=r.property_id, tenant_id=r.tenant_id, agreement_id=r.agreement_id, currency=r.currency, due_date=date.today() + timedelta(days=7), grace_days=0, user_id=cu.id, notes=r.responsibility_basis,
                             lines=[{"charge_code": "DAMAGE", "description": f"Repair {r.request_no}: {r.title}"[:280], "amount": r.tenant_charge, "unit_id": r.unit_id}])
        r.tenant_invoice_id = inv.id
    await audit(db, cu, f"maintenance.charge_{'approved' if approved else 'rejected'}", "MaintenanceRequest", r.id, new={"amount": r.tenant_charge, "invoice_id": r.tenant_invoice_id})


def add_months(day: date, months: int) -> date:
    y, m = divmod(day.year * 12 + day.month - 1 + months, 12)
    last = (date(y + (m == 11), (m + 1) % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m + 1, min(day.day, last))


async def run_maintenance_jobs(db: AsyncSession) -> Dict[str, int]:
    """Preventive work that is due (FR-MNT-011) and emergencies without approval after 24 hours."""
    done = {"scheduled": 0, "emergencies": 0}
    for sid in (await db.execute(select(MaintenanceSchedule.id).where(MaintenanceSchedule.is_active.is_(True), MaintenanceSchedule.next_due <= date.today() + timedelta(days=7)))).scalars().all():
        s = (await db.execute(select(MaintenanceSchedule).where(MaintenanceSchedule.id == sid).with_for_update().execution_options(populate_existing=True))).scalar_one()
        if s.next_due <= date.today() + timedelta(days=7) and s.is_active:
            unit = await db.get(RentableUnit, s.unit_id) if s.unit_id else None
            await submit(db, None, await db.get(Property, s.property_id), unit, category_id=s.category_id, title=s.title, description=s.description or s.title, source="SCHEDULE", schedule_id=s.id, schedule_due=s.next_due, priority="NORMAL", responsibility="LANDLORD", estimated_cost=s.estimated_cost)
            while s.next_due <= date.today() + timedelta(days=7):  # after a long pause one request is enough
                s.next_due = add_months(s.next_due, s.every_months)
            done["scheduled"] += 1
        await db.commit()
    limit = timedelta(hours=int(await option(db, "emergency_approval_hours")))
    q = select(MaintenanceRequest).where(MaintenanceRequest.is_emergency.is_(True), MaintenanceRequest.approved_cost.is_(None), MaintenanceRequest.emergency_alerted.is_(False), MaintenanceRequest.status.notin_(("REJECTED", "CANCELLED"))).with_for_update()
    for r in (await db.execute(q)).scalars().all():
        if r.emergency_since and utc_now() - as_utc(r.emergency_since) > limit:
            r.emergency_alerted = True
            await notify_roles(db, ["GM", "OWNER"], f"Emergency {r.request_no} has no approval yet", r.title, f"/maintenance/{r.id}", "ERROR")
            done["emergencies"] += 1
    await db.commit()
    return done


def tell_assignee(db: AsyncSession, w: WorkOrder, r: MaintenanceRequest, what: str) -> None:
    if w.assignee_id:
        db.add(Notification(user_id=w.assignee_id, title=f"{what} {w.work_order_no}: {r.title}"[:300], message=f"Due {w.due_date:%d/%m/%Y}", href=f"/maintenance/work-orders/{w.id}"))
