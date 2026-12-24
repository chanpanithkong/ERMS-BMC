"""Maintenance requests, work orders, contractors, preventive schedules (FR-MNT-001..012)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, Request
from pydantic import Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.finance_common import Money, Reason, in_scope, labels, nothing_pending, pending_request, request_view, scoped, usernames
from app.api.v1.org import check_user
from app.api.v1.properties import scoped_property
from app.api.v1.units import scoped_unit
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, forbidden, not_found, unprocessable
from app.models.auth import Role, User, UserRole
from app.models.base import utc_now
from app.models.billing import Invoice
from app.models.expense import Expense, Vendor
from app.models.maintenance import Contractor, MaintenanceCategory, MaintenanceHistory, MaintenanceRequest, MaintenanceSchedule, WorkOrder, WorkOrderMaterial
from app.models.org import Branch, Company
from app.models.property import Property
from app.models.unit import RentableUnit
from app.schemas.common import StrictModel, ok
from app.services import maintenance_service as ms
from app.services.agreement_service import notify_property
from app.services.approval_service import decide
from app.services.common import apply_changes, apply_sort, assert_transition, audit, check_version, json_safe, like, paginate, row
from app.services.idempotency import Once, once
from app.services.messaging import deliver_quietly
from app.services.numbering import next_number

router = APIRouter(tags=["Maintenance"])
view, create, update, process = (require_permission("maintenance", a) for a in ("view", "create", "update", "process"))
Priority = Literal["LOW", "NORMAL", "HIGH", "URGENT"]
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


async def scoped_request(db: AsyncSession, cu: CurrentUser, request_id: uuid.UUID, lock: bool = False) -> MaintenanceRequest:
    return await scoped(db, cu, MaintenanceRequest, request_id, "Maintenance request", lock)


async def _category(db: AsyncSession, category_id: uuid.UUID) -> None:
    c = await db.get(MaintenanceCategory, category_id)
    if c is None or not c.is_active:
        raise unprocessable("INVALID_CATEGORY", "Choose an active category", "សូមជ្រើសរើសប្រភេទសកម្ម")


async def _finish(db: AsyncSession, r: MaintenanceRequest, wo: Optional[WorkOrder] = None) -> Dict[str, Any]:
    """Commit first, then tell the tenant."""
    await ms.tell_tenant(db, r, wo)
    out = {"id": str(wo.id if wo else r.id), "status": wo.status if wo else r.status, "request_status": r.status, "row_version": (wo or r).row_version}
    await db.commit()
    await deliver_quietly()
    return ok(out)


# ------------------------------------------------------------------------------- lists and choices
@router.get("/maintenance/options")
async def choices(cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    people = (await db.execute(select(User.id, User.username, User.full_name_en, Role.code).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id).where(Role.code.in_(("MAINT", "INSPECT", "PROPMGR")), UserRole.status == "ACTIVE", User.status == "ACTIVE").order_by(User.username))).all()
    return ok({"categories": [row(c) for c in (await db.execute(select(MaintenanceCategory).where(MaintenanceCategory.is_active.is_(True)).order_by(MaintenanceCategory.name_en))).scalars()],
               "contractors": [{"id": str(c.id), "name": c.name, "services": c.services} for c in (await db.execute(select(Contractor).where(Contractor.is_active.is_(True), Contractor.company_id.in_(select(Property.company_id).where(cu.property_filter()))).order_by(Contractor.name))).scalars()],
               "staff": [{"id": str(i), "username": u, "name": n, "role": c} for i, u, n, c in people]})


@router.get("/maintenance/requests")
async def list_requests(q: Optional[str] = None, status: Optional[str] = None, priority: Optional[Priority] = None, category_id: Optional[uuid.UUID] = None, property_id: Optional[uuid.UUID] = None, unit_id: Optional[uuid.UUID] = None, tenant_id: Optional[uuid.UUID] = None,
                        open_only: bool = False, sort: str = "-created_at", page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    """With unit_id or property_id this is the maintenance history (FR-MNT-012)."""
    stmt = select(MaintenanceRequest).where(in_scope(cu, MaintenanceRequest.property_id))
    if q:
        stmt = stmt.where(or_(MaintenanceRequest.request_no.ilike(like(q), escape="\\"), MaintenanceRequest.title.ilike(like(q), escape="\\"), MaintenanceRequest.unit_id.in_(select(RentableUnit.id).where(RentableUnit.code.ilike(like(q), escape="\\")))))
    for column, value in ((MaintenanceRequest.status, status), (MaintenanceRequest.priority, priority), (MaintenanceRequest.category_id, category_id), (MaintenanceRequest.property_id, property_id), (MaintenanceRequest.unit_id, unit_id), (MaintenanceRequest.tenant_id, tenant_id)):
        if value:
            stmt = stmt.where(column == value)
    if open_only:
        stmt = stmt.where(MaintenanceRequest.status.notin_(("VERIFIED", "REJECTED", "CANCELLED")))
    stmt = apply_sort(stmt, MaintenanceRequest, sort, ("created_at", "request_no", "status"))
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok(await _rows(db, rows), page=page, page_size=page_size, total=total)


async def _rows(db: AsyncSession, rows: List[MaintenanceRequest]) -> List[Dict[str, Any]]:
    cats = {c.id: c for c in (await db.execute(select(MaintenanceCategory))).scalars()}
    units = dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.id.in_([r.unit_id for r in rows if r.unit_id])))).tuples().all())
    return [{**row(r), **n, "unit_code": units.get(r.unit_id), "category_en": cats[r.category_id].name_en, "category_km": cats[r.category_id].name_km} for r, n in zip(rows, await labels(db, rows))]


@router.get("/maintenance/requests/{request_id}")
async def get_request(request_id: uuid.UUID, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    r = await scoped_request(db, cu, request_id)
    users = await usernames(db)
    inv = await db.get(Invoice, r.tenant_invoice_id) if r.tenant_invoice_id else None
    e = await db.get(Expense, r.expense_id) if r.expense_id else None
    most = await ms.ceiling(db, r)
    return ok({**(await _rows(db, [r]))[0], "created_by": users.get(r.created_by), "reviewed_by": users.get(r.reviewed_by), "actual_cost": str(await ms.actual(db, r)), "cost_ceiling": str(most) if most is not None else None,
               "work_orders": await _orders(db, await ms.orders_of(db, r)), "tenant_invoice_no": inv.invoice_no if inv else None, "tenant_invoice_status": inv.status if inv else None, "expense_no": e.expense_no if e else None, "pending_request": request_view(cu, await pending_request(db, "MaintenanceRequest", r.id)),
               "history": [{**row(h), "by": users.get(h.user_id)} for h in (await db.execute(select(MaintenanceHistory).where(MaintenanceHistory.request_id == r.id).order_by(MaintenanceHistory.created_at))).scalars()]})


# ------------------------------------------------------------------------------- the request
class RequestBody(StrictModel):
    property_id: uuid.UUID
    unit_id: Optional[uuid.UUID] = None
    category_id: uuid.UUID
    priority: Priority = "NORMAL"
    title: str = Field(..., min_length=3, max_length=200)
    description: str = Field(..., min_length=3, max_length=4000)
    is_emergency: bool = False


class RequestPatch(StrictModel):
    category_id: uuid.UUID = Field(default=None)
    priority: Priority = Field(default=None)
    title: str = Field(default=None, min_length=3, max_length=200)
    description: str = Field(default=None, min_length=3, max_length=4000)


@router.post("/maintenance/requests", status_code=201)
async def submit_request(payload: RequestBody, o: Once = Depends(once), cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    prop = await scoped_property(db, cu, payload.property_id)
    unit = await scoped_unit(db, cu, payload.unit_id) if payload.unit_id else None
    if unit and unit.property_id != prop.id:
        raise unprocessable("INVALID_UNIT", "Choose units of this property", "សូមជ្រើសរើសបន្ទប់របស់អចលនទ្រព្យនេះ")
    await _category(db, payload.category_id)
    r = await ms.submit(db, cu, prop, unit, **payload.model_dump(exclude={"property_id", "unit_id"}))
    await ms.tell_tenant(db, r)
    answer = await o.finish(ok({"id": str(r.id), "request_no": r.request_no, "status": r.status}))
    await deliver_quietly()
    return answer


@router.patch("/maintenance/requests/{request_id}")
async def edit_request(request_id: uuid.UUID, payload: RequestPatch, request: Request, cu: CurrentUser = Depends(update), db: AsyncSession = Depends(get_db)):
    r = await scoped_request(db, cu, request_id, lock=True)
    if r.status not in ("SUBMITTED", "UNDER_REVIEW"):
        raise conflict("INVALID_STATE_TRANSITION", "The request can no longer be edited", "សំណើនេះមិនអាចកែបានទៀតទេ")
    check_version(request, r)
    if payload.category_id:
        await _category(db, payload.category_id)
    old, new = apply_changes(r, payload.model_dump(exclude_unset=True))
    r.row_version += 1
    await audit(db, cu, "maintenance.updated", "MaintenanceRequest", r.id, old=old, new=new)
    await db.commit()
    return ok({"id": str(r.id), "row_version": r.row_version})


class ReviewBody(StrictModel):
    responsibility: Literal["LANDLORD", "TENANT", "SHARED"]
    tenant_share_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=5, decimal_places=2)
    responsibility_basis: Optional[str] = Field(default=None, max_length=500)
    estimated_cost: Money
    is_emergency: Optional[bool] = None

    @model_validator(mode="after")
    def _basis(self):
        if self.responsibility != "LANDLORD" and len((self.responsibility_basis or "").strip()) < 3:
            raise ValueError("Name the agreement term or fact that makes the tenant responsible")
        if self.responsibility == "SHARED" and not 0 < self.tenant_share_pct < 100:
            raise ValueError("Enter the tenant's share between 0 and 100 percent")
        return self


@router.post("/maintenance/requests/{request_id}/review")
async def review(request_id: uuid.UUID, payload: ReviewBody, cu: CurrentUser = Depends(update), db: AsyncSession = Depends(get_db)):
    """Classify and estimate; the cost then waits for someone whose limit covers it (AT-MNT-01)."""
    r = await scoped_request(db, cu, request_id, lock=True)
    late = r.is_emergency and r.approved_cost is None and r.status in ("ASSIGNED", "IN_PROGRESS", "AWAITING_PARTS", "COMPLETED")
    if r.status not in ("SUBMITTED", "UNDER_REVIEW") and not late:
        raise conflict("INVALID_STATE_TRANSITION", "The request was already decided", "សំណើនេះបានសម្រេចរួចហើយ")
    if not cu.has_permission("maintenance", "create"):
        raise forbidden("Only a manager reviews requests")
    await nothing_pending(db, "MaintenanceRequest", r.id)
    for k, v in payload.model_dump(exclude={"is_emergency"}).items():
        setattr(r, k, v)
    if payload.is_emergency is not None and payload.is_emergency != r.is_emergency and not late:
        r.is_emergency, r.emergency_since = payload.is_emergency, utc_now() if payload.is_emergency else None
    r.tenant_share_pct = {"TENANT": Decimal(100), "LANDLORD": Decimal(0)}.get(payload.responsibility, payload.tenant_share_pct)
    r.reviewed_by = cu.id
    if r.status == "SUBMITTED":
        await ms.move(db, cu, r, "UNDER_REVIEW", responsibility=payload.responsibility, estimated_cost=payload.estimated_cost)
    await ms.ask_approval(db, cu, r, "MAINTENANCE_COST", payload.estimated_cost, payload.responsibility_basis or r.description[:900], r.created_by)
    return await _finish(db, r)


class DecisionBody(StrictModel):
    decision: Literal["APPROVE", "REJECT"] = "APPROVE"
    comment: Optional[str] = Field(default=None, max_length=1000)


@router.post("/maintenance/requests/{request_id}/approve")
async def approve(request_id: uuid.UUID, payload: DecisionBody, cu: CurrentUser = Depends(require_permission("maintenance", "approve")), db: AsyncSession = Depends(get_db)):
    r = await scoped_request(db, cu, request_id)
    req = await pending_request(db, "MaintenanceRequest", r.id)
    if req is None:
        raise conflict("NOTHING_PENDING", "Review the request and enter an estimate first", "សូមពិនិត្យសំណើ និងបញ្ចូលតម្លៃប៉ាន់ស្មានជាមុនសិន")
    done = await decide(db, cu, req.id, payload.decision == "APPROVE", payload.comment)
    await db.refresh(r)
    answer = await _finish(db, r)
    answer["data"] |= {"outcome": done["outcome"], "approver_roles": done["approver_roles"]}
    return answer


class ReasonBody(StrictModel):
    reason: Reason


@router.post("/maintenance/requests/{request_id}/cancel")
async def cancel_request(request_id: uuid.UUID, payload: ReasonBody, cu: CurrentUser = Depends(update), db: AsyncSession = Depends(get_db)):
    r = await scoped_request(db, cu, request_id, lock=True)
    await ms.move(db, cu, r, "CANCELLED", payload.reason)
    if req := await pending_request(db, "MaintenanceRequest", r.id):
        req.status = "CANCELLED"
    for w in await ms.orders_of(db, r):
        w.status, w.row_version = "CANCELLED", w.row_version + 1
        ms.tell_assignee(db, w, r, "Cancelled")
    return await _finish(db, r)


# ------------------------------------------------------------------------------- work orders
class OrderBody(StrictModel):
    assignee_id: Optional[uuid.UUID] = None
    contractor_id: Optional[uuid.UUID] = None
    due_date: date
    visit_on: Optional[date] = None
    visit_time: Optional[Clock] = None
    instructions: Optional[str] = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def _who(self):
        if bool(self.assignee_id) == bool(self.contractor_id):
            raise ValueError("Choose either a staff member or a contractor")
        return self


async def _who(db: AsyncSession, company_id: uuid.UUID, p: OrderBody) -> None:
    await check_user(db, p.assignee_id)
    if p.contractor_id:
        c = await db.get(Contractor, p.contractor_id)
        if c is None or c.company_id != company_id or not c.is_active:
            raise unprocessable("INVALID_CONTRACTOR", "Choose an active contractor", "សូមជ្រើសរើសអ្នកម៉ៅការសកម្ម")


@router.post("/maintenance/requests/{request_id}/work-orders", status_code=201)
async def assign(request_id: uuid.UUID, payload: OrderBody, cu: CurrentUser = Depends(process), db: AsyncSession = Depends(get_db)):
    r = await scoped_request(db, cu, request_id, lock=True)
    if not cu.has_permission("maintenance", "create"):
        raise forbidden("Only a manager assigns work")
    more = r.status in ("ASSIGNED", "IN_PROGRESS", "AWAITING_PARTS")
    if payload.due_date < date.today():
        raise unprocessable("INVALID_DATE", "The due date is in the past", "កាលបរិច្ឆេទកំណត់ស្ថិតក្នុងអតីតកាល")
    if not more:
        assert_transition(ms.EMERGENCY if r.is_emergency else ms.TRANSITIONS, r.status, "ASSIGNED", "Maintenance request")
    await _who(db, r.company_id, payload)
    prop = await db.get(Property, r.property_id)
    w = WorkOrder(id=uuid.uuid4(), request_id=r.id, property_id=r.property_id, work_order_no=await next_number(db, "WORK_ORDER", await db.get(Company, r.company_id), await db.get(Branch, prop.branch_id), prop.code), status="ASSIGNED", row_version=1,
                  labour_cost=0, materials_cost=0, created_by=cu.id, **payload.model_dump())
    db.add(w)
    await db.flush()
    await audit(db, cu, "workorder.created", "WorkOrder", w.id, new={"work_order_no": w.work_order_no, "request_no": r.request_no, **payload.model_dump()})
    if not more:
        await ms.move(db, cu, r, "ASSIGNED", work_order_no=w.work_order_no)
    ms.tell_assignee(db, w, r, "Work order")
    return await _finish(db, r, w)


async def _order(db: AsyncSession, cu: CurrentUser, order_id: uuid.UUID) -> tuple[WorkOrder, MaintenanceRequest]:
    """The request is locked first, so two orders of one request never cross."""
    w = await scoped(db, cu, WorkOrder, order_id, "Work order")
    r = await ms.lock(db, w.request_id)
    return await scoped(db, cu, WorkOrder, order_id, "Work order", True), r


def _own(cu: CurrentUser, w: WorkOrder) -> None:
    """Technicians work on their own orders; managers on all."""
    if not cu.has_permission("maintenance", "create") and w.assignee_id != cu.id:
        raise forbidden("This work order is assigned to someone else")


async def _orders(db: AsyncSession, orders: List[WorkOrder]) -> List[Dict[str, Any]]:
    users = await usernames(db)
    names = dict((await db.execute(select(Contractor.id, Contractor.name).where(Contractor.id.in_([w.contractor_id for w in orders if w.contractor_id])))).tuples().all())
    return [{**row(w), "actual_cost": str(w.actual_cost), "assignee": users.get(w.assignee_id), "contractor": names.get(w.contractor_id), "verified_by": users.get(w.verified_by), "overdue": w.due_date < date.today() and w.status in ("ASSIGNED", "IN_PROGRESS", "AWAITING_PARTS")} for w in orders]


@router.get("/maintenance/work-orders")
async def list_orders(q: Optional[str] = None, status: Optional[str] = None, mine: bool = False, overdue: bool = False, property_id: Optional[uuid.UUID] = None, contractor_id: Optional[uuid.UUID] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    stmt = select(WorkOrder).join(MaintenanceRequest, MaintenanceRequest.id == WorkOrder.request_id).where(in_scope(cu, WorkOrder.property_id))
    if q:
        stmt = stmt.where(or_(WorkOrder.work_order_no.ilike(like(q), escape="\\"), MaintenanceRequest.title.ilike(like(q), escape="\\"), MaintenanceRequest.request_no.ilike(like(q), escape="\\")))
    for column, value in ((WorkOrder.status, status), (WorkOrder.property_id, property_id), (WorkOrder.contractor_id, contractor_id), (WorkOrder.assignee_id, cu.id if mine else None)):
        if value:
            stmt = stmt.where(column == value)
    if overdue:
        stmt = stmt.where(WorkOrder.due_date < date.today(), WorkOrder.status.in_(("ASSIGNED", "IN_PROGRESS", "AWAITING_PARTS")))
    rows, total, page, page_size = await paginate(db, stmt.order_by(WorkOrder.due_date, WorkOrder.id), page, page_size)
    reqs = {r["id"]: r for r in await _rows(db, list((await db.execute(select(MaintenanceRequest).where(MaintenanceRequest.id.in_([w.request_id for w in rows])))).scalars()))}
    return ok([{**w, **{k: reqs[w["request_id"]][k] for k in ("request_no", "title", "priority", "unit_code", "property_code", "is_emergency")}} for w in await _orders(db, rows)], page=page, page_size=page_size, total=total)


@router.get("/maintenance/work-orders/{order_id}")
async def get_order(order_id: uuid.UUID, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    w = await scoped(db, cu, WorkOrder, order_id, "Work order")
    r = await db.get(MaintenanceRequest, w.request_id)
    most = await ms.ceiling(db, r)
    return ok({**(await _orders(db, [w]))[0], "request": (await _rows(db, [r]))[0], "cost_ceiling": str(most) if most is not None else None, "is_mine": w.assignee_id == cu.id,
               "materials": [row(m) for m in (await db.execute(select(WorkOrderMaterial).where(WorkOrderMaterial.work_order_id == w.id).order_by(WorkOrderMaterial.description))).scalars()]})


class MaterialIn(StrictModel):
    description: str = Field(..., min_length=2, max_length=200)
    quantity: Decimal = Field(..., gt=0, max_digits=12, decimal_places=3)
    unit_cost: Decimal = Field(..., ge=0, max_digits=18, decimal_places=4)


class OrderPatch(StrictModel):
    due_date: date = Field(default=None)
    visit_on: Optional[date] = None
    visit_time: Optional[Clock] = None
    instructions: Optional[str] = Field(default=None, max_length=4000)
    labour_cost: Money = Field(default=None)
    materials: List[MaterialIn] = Field(default=None, max_length=200)
    vendor_invoice_no: Optional[str] = Field(default=None, max_length=60)
    summary: Optional[str] = Field(default=None, max_length=4000)


@router.patch("/maintenance/work-orders/{order_id}")
async def edit_order(order_id: uuid.UUID, payload: OrderPatch, request: Request, cu: CurrentUser = Depends(update), db: AsyncSession = Depends(get_db)):
    """Costs can be recorded until the accountant finalises them; dates belong to the manager."""
    w, r = await _order(db, cu, order_id)
    _own(cu, w)
    check_version(request, w)
    if r.costs_status != "OPEN" or w.status in ("CANCELLED", "VERIFIED"):
        raise conflict("COSTS_FINAL", "This work order is closed", "បង្គាប់ការងារនេះបានបិទហើយ")
    v = payload.model_dump(exclude_unset=True)
    if not cu.has_permission("maintenance", "create") and {"due_date", "instructions"} & set(v):
        raise forbidden("Only a manager changes the due date and the instructions")
    before = w.visit_on, w.visit_time
    materials = v.pop("materials", None)
    old, new = apply_changes(w, v)
    if materials is not None:
        from sqlalchemy import delete
        await db.execute(delete(WorkOrderMaterial).where(WorkOrderMaterial.work_order_id == w.id))
        lines = [WorkOrderMaterial(work_order_id=w.id, amount=(m["quantity"] * m["unit_cost"]).quantize(Decimal("0.01")), **m) for m in materials]
        db.add_all(lines)
        w.materials_cost = sum((x.amount for x in lines), Decimal("0"))
        new["materials"] = materials
    w.row_version += 1
    await audit(db, cu, "workorder.updated", "WorkOrder", w.id, old=old, new=json_safe(new))
    if w.status == "COMPLETED":
        await _overrun(db, cu, r)
    if (w.visit_on, w.visit_time) != before and w.visit_on:
        return await _finish(db, r, w)
    await db.commit()
    return ok({"id": str(w.id), "row_version": w.row_version, "actual_cost": str(w.actual_cost)})


ORDER_MOVES = {"ASSIGNED": ["IN_PROGRESS", "CANCELLED"], "IN_PROGRESS": ["AWAITING_PARTS", "COMPLETED"], "AWAITING_PARTS": ["IN_PROGRESS"], "COMPLETED": ["VERIFIED", "IN_PROGRESS"], "VERIFIED": [], "CANCELLED": []}


class ProgressBody(StrictModel):
    to_status: Literal["IN_PROGRESS", "AWAITING_PARTS", "COMPLETED"]
    note: Optional[str] = Field(default=None, max_length=2000)
    parts_expected_on: Optional[date] = None


async def _overrun(db: AsyncSession, cu: CurrentUser, r: MaintenanceRequest) -> bool:
    cost, most = await ms.actual(db, r), await ms.ceiling(db, r)
    if most is None or cost <= most or await pending_request(db, "MaintenanceRequest", r.id):
        return False
    await ms.ask_approval(db, cu, r, "MAINTENANCE_OVERRUN", cost, f"Actual cost {cost} instead of {r.approved_cost} {r.currency}")
    return True


@router.post("/maintenance/work-orders/{order_id}/status")
async def progress(order_id: uuid.UUID, payload: ProgressBody, cu: CurrentUser = Depends(update), db: AsyncSession = Depends(get_db)):
    w, r = await _order(db, cu, order_id)
    _own(cu, w)
    if w.status == "COMPLETED":
        raise conflict("INVALID_STATE_TRANSITION", "Completed work goes back only through the verification", "ការងារបញ្ចប់ត្រូវឆ្លងកាត់ការផ្ទៀងផ្ទាត់")
    assert_transition(ORDER_MOVES, w.status, payload.to_status, "Work order")
    if payload.to_status == "AWAITING_PARTS" and payload.parts_expected_on is None:
        raise unprocessable("DATE_REQUIRED", "Enter when the parts are expected", "សូមបញ្ចូលថ្ងៃដែលគ្រឿងបន្លាស់មកដល់")
    if payload.to_status == "COMPLETED":
        w.summary = payload.note or w.summary
        if not w.summary:
            raise unprocessable("SUMMARY_REQUIRED", "Describe the work that was done", "សូមពិពណ៌នាការងារដែលបានធ្វើ")
        w.completed_at = utc_now()
    w.status, w.parts_expected_on = payload.to_status, payload.parts_expected_on
    w.row_version += 1
    await db.flush()
    await audit(db, cu, f"workorder.{payload.to_status.lower()}", "WorkOrder", w.id, new={"work_order_no": w.work_order_no, "actual_cost": w.actual_cost}, reason=payload.note)
    await ms.follow(db, cu, r, payload.note)
    if payload.to_status == "COMPLETED":
        await _overrun(db, cu, r)
        await notify_property(db, await db.get(Property, r.property_id), ["INSPECT", "PROPMGR"], f"Check the work of {w.work_order_no}: {r.title}"[:300], w.summary or "", f"/maintenance/work-orders/{w.id}", "INFO")
    return await _finish(db, r, w)


class VerifyBody(StrictModel):
    passed: bool
    note: Optional[str] = Field(default=None, max_length=2000)


@router.post("/maintenance/work-orders/{order_id}/verify")
async def verify(order_id: uuid.UUID, payload: VerifyBody, cu: CurrentUser = Depends(process), db: AsyncSession = Depends(get_db)):
    """FR-MNT-008: someone other than the worker looks at the result."""
    w, r = await _order(db, cu, order_id)
    if w.assignee_id == cu.id:
        raise forbidden("Someone else has to check your work", "SOD_VIOLATION")
    if not payload.passed and len((payload.note or "").strip()) < 3:
        raise unprocessable("REASON_REQUIRED", "Say what has to be done again", "សូមបញ្ជាក់អ្វីដែលត្រូវធ្វើឡើងវិញ")
    target = "VERIFIED" if payload.passed else "IN_PROGRESS"
    if w.status != "COMPLETED":
        raise conflict("INVALID_STATE_TRANSITION", "Only completed work can be checked", "អាចពិនិត្យបានតែការងារដែលបានបញ្ចប់", {"current": w.status})
    w.status, w.row_version = target, w.row_version + 1
    if payload.passed:
        w.verified_by, w.verified_at = cu.id, utc_now()
    else:
        w.completed_at = None
        ms.tell_assignee(db, w, r, "Work to repeat:")
    await db.flush()
    await audit(db, cu, "workorder.verified" if payload.passed else "workorder.returned", "WorkOrder", w.id, new={"work_order_no": w.work_order_no}, reason=payload.note)
    await ms.follow(db, cu, r, payload.note)
    return await _finish(db, r, w)


@router.post("/maintenance/work-orders/{order_id}/cancel")
async def cancel_order(order_id: uuid.UUID, payload: ReasonBody, cu: CurrentUser = Depends(process), db: AsyncSession = Depends(get_db)):
    """Only next to another order; otherwise the request itself is cancelled."""
    w, r = await _order(db, cu, order_id)
    assert_transition(ORDER_MOVES, w.status, "CANCELLED", "Work order")
    if not any(x.id != w.id and x.status != "CANCELLED" for x in await ms.orders_of(db, r)):
        raise conflict("LAST_WORK_ORDER", "This is the only work order. Cancel the request or assign someone else first.", "នេះជាបង្គាប់ការងារតែមួយ។ សូមលុបចោលសំណើ ឬចាត់តាំងអ្នកផ្សេងជាមុនសិន")
    w.status, w.row_version = "CANCELLED", w.row_version + 1
    ms.tell_assignee(db, w, r, "Cancelled")
    await db.flush()
    await audit(db, cu, "workorder.cancelled", "WorkOrder", w.id, new={"work_order_no": w.work_order_no}, reason=payload.reason)
    await ms.follow(db, cu, r, payload.reason)
    await db.commit()
    return ok({"id": str(w.id), "status": w.status, "request_status": r.status})


class FinalBody(StrictModel):
    expense_date: date
    vendor_id: Optional[uuid.UUID] = None
    vendor_invoice_no: Optional[str] = Field(default=None, max_length=60)
    category_id: Optional[uuid.UUID] = None


@router.post("/maintenance/requests/{request_id}/finalize")
async def finalize(request_id: uuid.UUID, payload: FinalBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("expenses", "update")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    r = await scoped_request(db, cu, request_id, lock=True)
    return await o.finish(ok(await ms.finalize(db, cu, r, **payload.model_dump())))


# ------------------------------------------------------------------------------- contractors
class ContractorBody(StrictModel):
    name: str = Field(..., min_length=2, max_length=150)
    services: Optional[str] = Field(default=None, max_length=300)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[str] = Field(default=None, max_length=150, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    vendor_id: Optional[uuid.UUID] = None
    is_active: bool = True


async def _company(db: AsyncSession, cu: CurrentUser) -> uuid.UUID:
    ids = (await db.execute(select(Property.company_id).where(cu.property_filter()).distinct())).scalars().all()
    if not ids:
        raise not_found("Company")
    return ids[0]


async def _contractor_ok(db: AsyncSession, company_id: uuid.UUID, p: ContractorBody, exclude: Optional[uuid.UUID] = None) -> None:
    if (await db.execute(select(Contractor.id).where(Contractor.company_id == company_id, func.lower(Contractor.name) == p.name.lower(), Contractor.id != (exclude or uuid.uuid4())))).first():
        raise conflict("DUPLICATE_NAME", "This contractor exists already", "អ្នកម៉ៅការនេះមានរួចហើយ")
    if p.vendor_id:
        v = await db.get(Vendor, p.vendor_id)
        if v is None or v.company_id != company_id:
            raise unprocessable("INVALID_VENDOR", "Choose an active vendor of the company", "សូមជ្រើសរើសអ្នកផ្គត់ផ្គង់សកម្ម")


@router.get("/contractors")
async def list_contractors(q: Optional[str] = None, active: Optional[bool] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    stmt = select(Contractor).where(Contractor.company_id.in_(select(Property.company_id).where(cu.property_filter())))
    if q:
        stmt = stmt.where(or_(Contractor.name.ilike(like(q), escape="\\"), Contractor.services.ilike(like(q), escape="\\")))
    if active is not None:
        stmt = stmt.where(Contractor.is_active.is_(active))
    rows, total, page, page_size = await paginate(db, stmt.order_by(Contractor.name, Contractor.id), page, page_size)
    count = dict((await db.execute(select(WorkOrder.contractor_id, func.count()).where(WorkOrder.contractor_id.in_([r.id for r in rows]), WorkOrder.status.in_(("ASSIGNED", "IN_PROGRESS", "AWAITING_PARTS")), in_scope(cu, WorkOrder.property_id)).group_by(WorkOrder.contractor_id))).tuples().all())
    vendors = dict((await db.execute(select(Vendor.id, Vendor.name).where(Vendor.id.in_([r.vendor_id for r in rows if r.vendor_id])))).tuples().all())
    return ok([{**row(r), "open_orders": count.get(r.id, 0), "vendor_name": vendors.get(r.vendor_id)} for r in rows], page=page, page_size=page_size, total=total)


@router.post("/contractors", status_code=201)
async def add_contractor(payload: ContractorBody, cu: CurrentUser = Depends(process), db: AsyncSession = Depends(get_db)):
    company_id = await _company(db, cu)
    await _contractor_ok(db, company_id, payload)
    c = Contractor(id=uuid.uuid4(), company_id=company_id, row_version=1, created_by=cu.id, **payload.model_dump())
    db.add(c)
    await db.flush()
    await audit(db, cu, "contractor.created", "Contractor", c.id, new=payload.model_dump())
    await db.commit()
    return ok({"id": str(c.id)})


@router.put("/contractors/{contractor_id}")
async def change_contractor(contractor_id: uuid.UUID, payload: ContractorBody, request: Request, cu: CurrentUser = Depends(process), db: AsyncSession = Depends(get_db)):
    c = (await db.execute(select(Contractor).where(Contractor.id == contractor_id, Contractor.company_id == await _company(db, cu)).with_for_update())).scalar_one_or_none()
    if c is None:
        raise not_found("Contractor")
    check_version(request, c)
    await _contractor_ok(db, c.company_id, payload, c.id)
    old, new = apply_changes(c, payload.model_dump())
    c.row_version += 1
    await audit(db, cu, "contractor.updated", "Contractor", c.id, old=old, new=new)
    await db.commit()
    return ok({"id": str(c.id), "row_version": c.row_version})


# ------------------------------------------------------------------------------- preventive schedules
class ScheduleBody(StrictModel):
    property_id: uuid.UUID
    unit_id: Optional[uuid.UUID] = None
    category_id: uuid.UUID
    title: str = Field(..., min_length=3, max_length=200)
    description: Optional[str] = Field(default=None, max_length=4000)
    every_months: int = Field(..., ge=1, le=60)
    next_due: date
    estimated_cost: Money = Decimal("0.00")
    is_active: bool = True


@router.get("/maintenance/schedules")
async def list_schedules(property_id: Optional[uuid.UUID] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    stmt = select(MaintenanceSchedule).where(in_scope(cu, MaintenanceSchedule.property_id))
    if property_id:
        stmt = stmt.where(MaintenanceSchedule.property_id == property_id)
    rows, total, page, page_size = await paginate(db, stmt.order_by(MaintenanceSchedule.next_due, MaintenanceSchedule.id), page, page_size)
    cats = {c.id: c for c in (await db.execute(select(MaintenanceCategory))).scalars()}
    units = dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.id.in_([r.unit_id for r in rows if r.unit_id])))).tuples().all())
    return ok([{**row(r), **n, "unit_code": units.get(r.unit_id), "category_en": cats[r.category_id].name_en, "category_km": cats[r.category_id].name_km} for r, n in zip(rows, await labels(db, rows))], page=page, page_size=page_size, total=total)


async def _schedule_ok(db: AsyncSession, cu: CurrentUser, p: ScheduleBody) -> None:
    prop = await scoped_property(db, cu, p.property_id)
    if p.unit_id and (await scoped_unit(db, cu, p.unit_id)).property_id != prop.id:
        raise unprocessable("INVALID_UNIT", "Choose units of this property", "សូមជ្រើសរើសបន្ទប់របស់អចលនទ្រព្យនេះ")
    await _category(db, p.category_id)


@router.post("/maintenance/schedules", status_code=201)
async def add_schedule(payload: ScheduleBody, cu: CurrentUser = Depends(process), db: AsyncSession = Depends(get_db)):
    await _schedule_ok(db, cu, payload)
    s = MaintenanceSchedule(id=uuid.uuid4(), row_version=1, created_by=cu.id, **payload.model_dump())
    db.add(s)
    await db.flush()
    await audit(db, cu, "maintenance_schedule.created", "MaintenanceSchedule", s.id, new=payload.model_dump())
    await db.commit()
    return ok({"id": str(s.id)})


@router.put("/maintenance/schedules/{schedule_id}")
async def change_schedule(schedule_id: uuid.UUID, payload: ScheduleBody, request: Request, cu: CurrentUser = Depends(process), db: AsyncSession = Depends(get_db)):
    s = await scoped(db, cu, MaintenanceSchedule, schedule_id, "Maintenance schedule", True)
    check_version(request, s)
    await _schedule_ok(db, cu, payload)
    old, new = apply_changes(s, payload.model_dump())
    s.row_version += 1
    await audit(db, cu, "maintenance_schedule.updated", "MaintenanceSchedule", s.id, old=old, new=new)
    await db.commit()
    return ok({"id": str(s.id), "row_version": s.row_version})
