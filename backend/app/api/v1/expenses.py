"""Expenses, vendors, categories, budgets (SRS module EXP)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple
from fastapi import APIRouter, Depends, Request
from pydantic import Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.finance_common import Amount, Currency3, Money, Reason, in_scope, labels, pending_request, request_view, scoped, usernames
from app.api.v1.org import company_ids
from app.api.v1.properties import scoped_property
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, not_found, unprocessable
from app.core.security import decrypt_text, encrypt_text
from app.models.expense import Expense, ExpenseCategory, ExpenseLine, ExpensePayment, PropertyBudget, Vendor
from app.models.finance import Account, AccountMapping, BankAccount
from app.models.org import Company
from app.models.property import Building, Property
from app.models.unit import RentableUnit
from app.schemas.common import Code, StrictModel, ok
from app.services import expense_service as es
from app.services.approval_service import decide
from app.services.billing_service import tax_for
from app.services.common import apply_changes, apply_sort, audit, check_version, like, paginate, row
from app.services.idempotency import Once, once
from app.services.numbering import next_number

router = APIRouter(tags=["Expenses"])
view, create, change, process = (require_permission("expenses", a) for a in ("view", "create", "update", "process"))
ZERO, CENT = Decimal("0"), Decimal("0.01")


async def scoped_expense(db: AsyncSession, cu: CurrentUser, expense_id: uuid.UUID, lock: bool = False) -> Expense:
    return await scoped(db, cu, Expense, expense_id, "Expense", lock)


# ------------------------------------------------------------------------------- categories
class CategoryBody(StrictModel):
    code: Code
    name_en: str = Field(..., min_length=2, max_length=100)
    name_km: Optional[str] = Field(default=None, max_length=100)
    is_capital: bool = False
    is_active: bool = True
    account_id: Optional[uuid.UUID] = None  # without it: the account of capital or operating costs


@router.get("/expense-categories")
async def list_categories(cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    return ok([row(c) for c in (await db.execute(select(ExpenseCategory).order_by(ExpenseCategory.name_en))).scalars()])


async def _map_category(db: AsyncSession, cu: CurrentUser, c: ExpenseCategory, account_id: Optional[uuid.UUID]) -> None:
    """FR-EXP-002: a category has its own account, or uses the general one."""
    if account_id is None:
        c.mapping_key = c.mapping_key or ("EXPENSE:CAPITAL" if c.is_capital else "EXPENSE:OPERATING")
        return
    a = await db.get(Account, account_id)
    wanted = "ASSET" if c.is_capital else "EXPENSE"  # BR-EXP-002
    if a is None or a.company_id not in cu.scopes["COMPANY"] or a.account_type != wanted or a.is_control or not a.is_active or not a.is_postable:
        raise unprocessable("INVALID_ACCOUNT", f"Choose an active {wanted.lower()} account", "សូមជ្រើសរើសគណនីត្រឹមត្រូវ")
    c.mapping_key = f"EXPENSE:{c.code}"[:50]
    m = (await db.execute(select(AccountMapping).where(AccountMapping.company_id == a.company_id, AccountMapping.mapping_key == c.mapping_key, AccountMapping.property_id.is_(None)))).scalar_one_or_none()
    if m is None:
        db.add(AccountMapping(company_id=a.company_id, mapping_key=c.mapping_key, account_id=a.id, created_by=cu.id))
    else:
        m.account_id = a.id


@router.post("/expense-categories", status_code=201)
async def create_category(payload: CategoryBody, cu: CurrentUser = Depends(require_permission("finance_settings", "create")), db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(ExpenseCategory.id).where(ExpenseCategory.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", "This code exists already", "លេខកូដនេះមានរួចហើយ")
    c = ExpenseCategory(**payload.model_dump(exclude={"account_id"}), mapping_key="", row_version=1, created_by=cu.id)
    await _map_category(db, cu, c, payload.account_id)
    db.add(c)
    await audit(db, cu, "expense_category.created", "ExpenseCategory", c.id, new=payload.model_dump())
    await db.commit()
    return ok(row(c))


@router.put("/expense-categories/{category_id}")
async def update_category(category_id: uuid.UUID, payload: CategoryBody, request: Request, cu: CurrentUser = Depends(require_permission("finance_settings", "update")), db: AsyncSession = Depends(get_db)):
    c = (await db.execute(select(ExpenseCategory).where(ExpenseCategory.id == category_id).with_for_update())).scalar_one_or_none()
    if c is None:
        raise not_found("Category")
    check_version(request, c)
    if payload.code != c.code:
        raise unprocessable("INVALID_CHANGE", "The code of a category stays the same", "លេខកូដមិនអាចប្តូរបានទេ")
    if payload.is_capital != c.is_capital and (await db.execute(select(Expense.id).where(Expense.category_id == c.id).limit(1))).first():
        raise conflict("IN_USE", "The kind cannot change once expenses use the category", "ប្រភេទមិនអាចប្តូរបានទេ")
    old, new = apply_changes(c, payload.model_dump(exclude={"account_id", "code"}))
    await _map_category(db, cu, c, payload.account_id)
    await audit(db, cu, "expense_category.updated", "ExpenseCategory", c.id, old=old, new=new)
    await db.commit()
    return ok(row(c))


# ------------------------------------------------------------------------------- vendors (FR-EXP-005)
class VendorBody(StrictModel):
    company_id: Optional[uuid.UUID] = None
    name: str = Field(..., min_length=2, max_length=150)
    contact: Optional[str] = Field(default=None, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[str] = Field(default=None, max_length=150, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    tax_number: Optional[str] = Field(default=None, max_length=40)
    bank_details: Optional[str] = Field(default=None, max_length=500)
    is_active: bool = True


def _vendor(v: Vendor) -> Dict[str, Any]:
    return {**row(v, "bank_details"), "has_bank_details": bool(v.bank_details)}


async def _the_vendor(db: AsyncSession, cu: CurrentUser, vendor_id: uuid.UUID, lock: bool = False) -> Vendor:
    q = select(Vendor).where(Vendor.id == vendor_id, Vendor.company_id.in_(company_ids(cu)))
    v = (await db.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
    if v is None:
        raise not_found("Vendor")
    return v


@router.get("/vendors")
async def list_vendors(q: Optional[str] = None, active: Optional[bool] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    stmt = select(Vendor).where(Vendor.company_id.in_(company_ids(cu))).order_by(Vendor.name, Vendor.id)
    if q:
        stmt = stmt.where(or_(*(c.ilike(like(q), escape="\\") for c in (Vendor.name, Vendor.vendor_code, Vendor.phone, Vendor.tax_number))))
    if active is not None:
        stmt = stmt.where(Vendor.is_active.is_(active))
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok([_vendor(v) for v in rows], page=page, page_size=page_size, total=total)


@router.post("/vendors", status_code=201)
async def create_vendor(payload: VendorBody, cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    q = select(Company).where(Company.id.in_(company_ids(cu))).order_by(Company.code)
    company = (await db.execute(q.where(Company.id == payload.company_id) if payload.company_id else q)).scalars().first()
    if company is None:
        raise not_found("Company")
    v = Vendor(**payload.model_dump(exclude={"company_id", "bank_details"}), company_id=company.id, vendor_code=await next_number(db, "VENDOR", company), bank_details=encrypt_text(payload.bank_details) if payload.bank_details else None, row_version=1, created_by=cu.id)
    db.add(v)
    await audit(db, cu, "vendor.created", "Vendor", v.id, new={"code": v.vendor_code, "name": v.name})
    await db.commit()
    return ok(_vendor(v))


@router.put("/vendors/{vendor_id}")
async def update_vendor(vendor_id: uuid.UUID, payload: VendorBody, request: Request, cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    """bank_details left out: unchanged."""
    v = await _the_vendor(db, cu, vendor_id, lock=True)
    check_version(request, v)
    old, new = apply_changes(v, payload.model_dump(exclude={"company_id", "bank_details"}))
    if "bank_details" in payload.model_fields_set:
        v.bank_details = encrypt_text(payload.bank_details) if payload.bank_details else None
        new["bank_details"] = "changed"
    await audit(db, cu, "vendor.updated", "Vendor", v.id, old=old, new=new)
    await db.commit()
    return ok(_vendor(v))


@router.get("/vendors/{vendor_id}/bank-details")
async def reveal_bank_details(vendor_id: uuid.UUID, cu: CurrentUser = Depends(process), db: AsyncSession = Depends(get_db)):
    """BR-SEC-004: only for those who pay, and every look is recorded."""
    v = await _the_vendor(db, cu, vendor_id)
    await audit(db, cu, "vendor.bank_details_revealed", "Vendor", v.id, new={"code": v.vendor_code})
    await db.commit()
    return ok({"bank_details": decrypt_text(v.bank_details) if v.bank_details else None})


# ------------------------------------------------------------------------------- expenses
class Shared(StrictModel):
    """FR-EXP-006: over properties, or over the units of one property."""

    method: Literal["EQUAL", "AREA", "UNIT_COUNT", "MANUAL"]
    property_ids: Optional[List[uuid.UUID]] = Field(default=None, min_length=2, max_length=200)
    unit_ids: Optional[List[uuid.UUID]] = Field(default=None, min_length=2, max_length=1000)
    amounts: Optional[Dict[uuid.UUID, Amount]] = None  # MANUAL

    @model_validator(mode="after")
    def one_kind(self):
        if bool(self.property_ids) == bool(self.unit_ids):
            raise ValueError("Choose properties or units")
        if self.method == "MANUAL" and set(self.amounts or {}) != set(self.property_ids or self.unit_ids or []):
            raise ValueError("Enter the amount of each share")
        if self.method == "UNIT_COUNT" and self.unit_ids:
            raise ValueError("The number of units divides between properties")
        return self


class ExpenseBody(StrictModel):
    property_id: uuid.UUID
    building_id: Optional[uuid.UUID] = None
    unit_id: Optional[uuid.UUID] = None
    category_id: uuid.UUID
    vendor_id: Optional[uuid.UUID] = None
    vendor_invoice_no: Optional[str] = Field(default=None, max_length=60)
    description: str = Field(..., min_length=3, max_length=300)
    expense_date: date
    due_date: Optional[date] = None
    currency: Currency3
    amount: Amount
    tax_code_id: Optional[uuid.UUID] = None
    tax_amount: Money = ZERO
    shared: Optional[Shared] = None


async def _shares(db: AsyncSession, cu: CurrentUser, p: ExpenseBody, prop: Property) -> Tuple[Optional[List[Tuple[uuid.UUID, Optional[uuid.UUID], Decimal]]], Optional[Dict[str, Any]]]:
    s, total = p.shared, p.amount + p.tax_amount
    if s is None:
        return None, None
    keys: List[Tuple[uuid.UUID, Optional[uuid.UUID]]] = []
    if s.unit_ids:
        units = {u.id: u for u in (await db.execute(select(RentableUnit).where(RentableUnit.id.in_(s.unit_ids), RentableUnit.property_id == prop.id))).scalars()}
        if len(units) != len(set(s.unit_ids)):
            raise unprocessable("INVALID_UNIT", "Choose units of this property", "សូមជ្រើសរើសបន្ទប់របស់អចលនទ្រព្យនេះ")
        keys = [(prop.id, i) for i in s.unit_ids]
        weights = [units[i].size for i in s.unit_ids]
    else:
        ids = s.property_ids or []
        for i in ids:
            if (await scoped_property(db, cu, i)).company_id != prop.company_id:
                raise unprocessable("INVALID_PROPERTY", "All properties must belong to one company", "អចលនទ្រព្យទាំងអស់ត្រូវតែជារបស់ក្រុមហ៊ុនតែមួយ")
        if len(set(ids)) != len(ids):
            raise unprocessable("INVALID_PROPERTY", "A property appears twice", "អចលនទ្រព្យស្ទួន")
        keys = [(i, None) for i in ids]
        sums = {a: (n, x) for a, n, x in (await db.execute(select(RentableUnit.property_id, func.count(RentableUnit.id), func.sum(RentableUnit.size)).where(RentableUnit.property_id.in_(ids), RentableUnit.status != "RETIRED").group_by(RentableUnit.property_id))).all()}
        weights = [Decimal(sums.get(i, (0, 0))[0 if s.method == "UNIT_COUNT" else 1] or 0) for i in ids]
    if s.method == "MANUAL":
        parts = [(s.amounts or {})[k[1] or k[0]] for k in keys]
    else:
        parts = divide(total, [Decimal(1)] * len(keys) if s.method == "EQUAL" else [Decimal(w) for w in weights])
    how = {"method": s.method, "weights": None if s.method in ("EQUAL", "MANUAL") else [str(w) for w in weights]}
    return [(a, b, x) for (a, b), x in zip(keys, parts)], how


def divide(total: Decimal, weights: List[Decimal]) -> List[Decimal]:
    """Largest remainder: the shares always add up to the total."""
    whole = sum(weights, ZERO)
    if whole <= 0:
        raise unprocessable("NO_WEIGHTS", "There is nothing to divide by: the size or the units are missing", "គ្មានមូលដ្ឋានសម្រាប់បែងចែកទេ")
    exact = [total * w / whole for w in weights]
    out = [x.quantize(CENT, "ROUND_DOWN") for x in exact]
    left = int((total - sum(out, ZERO)) / CENT)
    for i in sorted(range(len(out)), key=lambda i: exact[i] - out[i], reverse=True)[:left]:
        out[i] += CENT
    return out


async def _rows(db: AsyncSession, cu: CurrentUser, rows: List[Expense]) -> List[Dict[str, Any]]:
    vendors = dict((await db.execute(select(Vendor.id, Vendor.name).where(Vendor.id.in_([r.vendor_id for r in rows if r.vendor_id])))).tuples().all())
    cats = {c.id: c for c in (await db.execute(select(ExpenseCategory))).scalars()}
    units = dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.id.in_([r.unit_id for r in rows if r.unit_id])))).tuples().all())
    return [{**row(r, "vendor_invoice_key"), **n, "open": str(r.total - r.paid), "vendor_name": vendors.get(r.vendor_id), "unit_code": units.get(r.unit_id), "category_en": cats[r.category_id].name_en, "category_km": cats[r.category_id].name_km, "is_capital": cats[r.category_id].is_capital}
            for r, n in zip(rows, await labels(db, rows))]


@router.get("/expenses")
async def list_expenses(q: Optional[str] = None, status: Optional[str] = None, unpaid: bool = False, property_id: Optional[uuid.UUID] = None, category_id: Optional[uuid.UUID] = None, vendor_id: Optional[uuid.UUID] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
                        sort: Optional[str] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    stmt = select(Expense).where(in_scope(cu, Expense.property_id))
    if q:
        stmt = stmt.where(or_(*(c.ilike(like(q), escape="\\") for c in (Expense.expense_no, Expense.description, Expense.vendor_invoice_no)), Expense.vendor_id.in_(select(Vendor.id).where(Vendor.name.ilike(like(q), escape="\\")))))
    for column, value in ((Expense.status, status), (Expense.category_id, category_id), (Expense.vendor_id, vendor_id)):
        if value:
            stmt = stmt.where(column == value)
    if property_id:
        stmt = stmt.where(Expense.id.in_(select(ExpenseLine.expense_id).where(ExpenseLine.property_id == property_id)))
    if unpaid:
        stmt = stmt.where(Expense.status.in_(es.OPEN))
    if date_from:
        stmt = stmt.where(Expense.expense_date >= date_from)
    if date_to:
        stmt = stmt.where(Expense.expense_date <= date_to)
    rows, total, page, page_size = await paginate(db, apply_sort(stmt, Expense, sort, ("expense_no", "expense_date", "due_date", "total", "status"), "-expense_date"), page, page_size)
    return ok(await _rows(db, cu, rows), page=page, page_size=page_size, total=total)


@router.post("/expenses", status_code=201)
async def create_expense(payload: ExpenseBody, o: Once = Depends(once), cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    prop = await scoped_property(db, cu, payload.property_id)
    c = await db.get(ExpenseCategory, payload.category_id)
    if c is None or not c.is_active:
        raise unprocessable("INVALID_CATEGORY", "Choose an active category", "សូមជ្រើសរើសប្រភេទសកម្ម")
    if payload.building_id:
        b = await db.get(Building, payload.building_id)
        if b is None or b.property_id != prop.id:
            raise unprocessable("INVALID_BUILDING", "Choose a building of this property", "សូមជ្រើសរើសអគាររបស់អចលនទ្រព្យនេះ")
    if payload.unit_id:
        u = await db.get(RentableUnit, payload.unit_id)
        if u is None or u.property_id != prop.id:
            raise unprocessable("INVALID_UNIT", "Choose a unit of this property", "សូមជ្រើសរើសបន្ទប់របស់អចលនទ្រព្យនេះ")
    if payload.due_date and payload.due_date < payload.expense_date:
        raise unprocessable("INVALID_DATE", "The due date is before the expense", "ថ្ងៃកំណត់បង់មុនថ្ងៃចំណាយ")
    if payload.tax_code_id:
        await tax_for(db, prop.company_id, payload.tax_code_id, payload.expense_date)
    shares, how = await _shares(db, cu, payload, prop)
    e = await es.create(db, cu, prop=prop, category=c, description=payload.description, amount=payload.amount, currency=payload.currency, expense_date=payload.expense_date, vendor_id=payload.vendor_id, vendor_invoice_no=payload.vendor_invoice_no, due_date=payload.due_date,
                        unit_id=payload.unit_id, building_id=payload.building_id, tax=payload.tax_amount, tax_code_id=payload.tax_code_id, shares=shares, allocation=how)
    return await o.finish(ok({"id": str(e.id), "expense_no": e.expense_no, "status": e.status, "over_budget": e.over_budget}))


@router.get("/expenses/{expense_id}")
async def get_expense(expense_id: uuid.UUID, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    e = await scoped_expense(db, cu, expense_id)
    users = await usernames(db)
    lines = (await db.execute(select(ExpenseLine, Property.code, RentableUnit.code).join(Property, Property.id == ExpenseLine.property_id).outerjoin(RentableUnit, RentableUnit.id == ExpenseLine.unit_id).where(ExpenseLine.expense_id == e.id).order_by(Property.code, RentableUnit.code))).all()
    paid = (await db.execute(select(ExpensePayment, BankAccount.name).outerjoin(BankAccount, BankAccount.id == ExpensePayment.bank_account_id).where(ExpensePayment.expense_id == e.id).order_by(ExpensePayment.created_at))).all()
    return ok({**(await _rows(db, cu, [e]))[0], "created_by_name": users.get(e.created_by), "pending_request": request_view(cu, await pending_request(db, "Expense", e.id)), "lines": [{**row(x), "property_code": p, "unit_code": u} for x, p, u in lines],
               "payments": [{**row(p), "bank_name": b, "paid_by": users.get(p.created_by)} for p, b in paid]})


class DecisionBody(StrictModel):
    decision: Literal["APPROVE", "REJECT"]
    comment: Optional[str] = Field(default=None, max_length=1000)


@router.post("/expenses/{expense_id}/approve")
async def approve_expense(expense_id: uuid.UUID, payload: DecisionBody, cu: CurrentUser = Depends(require_permission("approvals", "approve")), db: AsyncSession = Depends(get_db)):
    """Who may decide follows from the approval limits: the property manager has one, but no approve right on the module."""
    e = await scoped_expense(db, cu, expense_id)
    req = await pending_request(db, "Expense", e.id)
    if req is None:
        raise conflict("NOTHING_PENDING", "This expense is not waiting for approval", "ចំណាយនេះមិនរង់ចាំការអនុម័តទេ")
    done = await decide(db, cu, req.id, payload.decision == "APPROVE", payload.comment)
    await db.commit()
    await db.refresh(e)
    return ok({"id": str(e.id), "status": e.status, "outcome": done["outcome"], "approver_roles": done["approver_roles"]})


class PayBody(StrictModel):
    amount: Amount
    method: Literal["CASH", "BANK_TRANSFER", "CARD", "E_PAYMENT", "OTHER"]
    paid_on: date
    bank_account_id: Optional[uuid.UUID] = None
    reference: Optional[str] = Field(default=None, max_length=80)


@router.post("/expenses/{expense_id}/pay", status_code=201)
async def pay_expense(expense_id: uuid.UUID, payload: PayBody, o: Once = Depends(once), cu: CurrentUser = Depends(process), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    e = await scoped_expense(db, cu, expense_id, lock=True)
    p = await es.pay(db, cu, e, **payload.model_dump())
    return await o.finish(ok({"id": str(p.id), "status": e.status, "open": str(e.total - e.paid)}))


class ReasonBody(StrictModel):
    reason: Reason


@router.post("/expenses/{expense_id}/payments/{payment_id}/reverse")
async def reverse_payment(expense_id: uuid.UUID, payment_id: uuid.UUID, payload: ReasonBody, o: Once = Depends(once), cu: CurrentUser = Depends(process), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    e = await scoped_expense(db, cu, expense_id, lock=True)
    p = (await db.execute(select(ExpensePayment).where(ExpensePayment.id == payment_id, ExpensePayment.expense_id == e.id).with_for_update())).scalar_one_or_none()
    if p is None:
        raise not_found("Payment")
    await es.undo_payment(db, cu, e, p, payload.reason)
    return await o.finish(ok({"id": str(e.id), "status": e.status}))


@router.post("/expenses/{expense_id}/cancel")
async def cancel_expense(expense_id: uuid.UUID, payload: ReasonBody, o: Once = Depends(once), cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    e = await scoped_expense(db, cu, expense_id, lock=True)
    if e.maintenance_request_id:
        raise conflict("FROM_MAINTENANCE", "This cost comes from a maintenance request", "ចំណាយនេះមកពីសំណើជួសជុល")
    await es.cancel(db, cu, e, payload.reason)
    return await o.finish(ok({"id": str(e.id), "status": e.status}))


# ------------------------------------------------------------------------------- budgets (FR-EXP-007)
class BudgetBody(StrictModel):
    property_id: uuid.UUID
    category_id: uuid.UUID
    year: int = Field(..., ge=2000, le=2100)
    currency: Currency3
    months: Annotated[List[Money], Field(min_length=12, max_length=12)]


@router.get("/budgets")
async def list_budgets(year: int, property_id: Optional[uuid.UUID] = None, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    q = select(PropertyBudget, Property.code, ExpenseCategory).join(Property, Property.id == PropertyBudget.property_id).join(ExpenseCategory, ExpenseCategory.id == PropertyBudget.category_id).where(in_scope(cu, PropertyBudget.property_id), PropertyBudget.year == year)
    if property_id:
        q = q.where(PropertyBudget.property_id == property_id)
    return ok([{**row(b), "property_code": code, "category_en": c.name_en, "category_km": c.name_km, "total": str(sum((Decimal(m) for m in b.months), ZERO))} for b, code, c in (await db.execute(q.order_by(Property.code, ExpenseCategory.name_en))).all()])


@router.put("/budgets")
async def save_budget(payload: BudgetBody, cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    prop = await scoped_property(db, cu, payload.property_id)
    if await db.get(ExpenseCategory, payload.category_id) is None:
        raise not_found("Category")
    b = (await db.execute(select(PropertyBudget).where(PropertyBudget.property_id == prop.id, PropertyBudget.category_id == payload.category_id, PropertyBudget.year == payload.year).with_for_update())).scalar_one_or_none()
    months, old = [str(m) for m in payload.months], {"months": b.months, "currency": b.currency} if b else None
    if b is None:
        b = PropertyBudget(id=uuid.uuid4(), property_id=prop.id, category_id=payload.category_id, year=payload.year, currency=payload.currency, months=months, row_version=1, created_by=cu.id)
        db.add(b)
    else:
        b.months, b.currency, b.row_version = months, payload.currency, b.row_version + 1
    await audit(db, cu, "budget.saved", "PropertyBudget", b.id, old=old, new={"year": b.year, "months": months, "currency": b.currency})
    await db.commit()
    return ok(row(b))
