"""Rentable units (FR-PROP-003..013): register, attributes, status, availability, base prices, inventory, import."""
import csv
import io
import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional, Sequence
from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import Response
from openpyxl import load_workbook
from pydantic import Field, ValidationError, model_validator
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.org import check_currency
from app.api.v1.properties import scoped_property
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import AppException, conflict, unprocessable
from app.models.agreement import AgreementUnit, RentalAgreement
from app.models.auth import ApprovalRequest, User
from app.models.inspection import Inspection
from app.models.property import Building, Property
from app.models.tenant import Tenant
from app.models.unit import RentableUnit, UnitAttributeDefinition, UnitAttributeValue, UnitBasePrice, UnitInventoryItem, UnitStatusHistory, UnitType
from app.schemas.common import Code, StrictModel, ok
from app.services import unit_service as us
from app.services.approval_service import create_request, on_decision
from app.services.common import apply_changes, apply_sort, audit, check_version, deny_as_missing, get_system_settings, like, paginate, row
from app.services.file_check import check_type

router = APIRouter(tags=["Units"])
Money = Field(..., ge=0, max_digits=18, decimal_places=2)
Condition = Literal["GOOD", "FAIR", "DAMAGED", "MISSING"]
Period = Literal["DAILY", "WEEKLY", "MONTHLY", "QUARTERLY", "ANNUAL"]


class UnitTypeBody(StrictModel):
    code: Code
    name_en: str = Field(..., min_length=2, max_length=80)
    name_km: Optional[str] = Field(default=None, max_length=80)
    capacity: int = Field(default=1, ge=1, le=500)
    is_active: bool = True


class AttributeBody(StrictModel):
    key: str = Field(..., pattern=r"^[a-z][a-z0-9_]{0,29}$")
    name_en: str = Field(..., min_length=2, max_length=80)
    name_km: Optional[str] = Field(default=None, max_length=80)
    data_type: Literal["TEXT", "NUMBER", "BOOLEAN", "CHOICE", "DATE"]
    unit_label: Optional[str] = Field(default=None, max_length=15)
    required: bool = False
    options: List[str] = Field(default_factory=list, max_length=50)
    min_value: Optional[Decimal] = Field(default=None, max_digits=17, decimal_places=4)
    max_value: Optional[Decimal] = Field(default=None, max_digits=17, decimal_places=4)
    sort_order: int = Field(default=0, ge=0, le=999)
    is_active: bool = True

    @model_validator(mode="after")
    def _check(self):
        if (self.data_type == "CHOICE") != bool(self.options):
            raise ValueError("A choice needs its options; other types have none")
        if self.min_value is not None and self.max_value is not None and self.min_value > self.max_value:
            raise ValueError("The smallest value is above the largest")
        return self


class UnitFields(StrictModel):
    building_id: Optional[uuid.UUID] = None
    floor: Optional[str] = Field(default=None, max_length=15)
    size: Decimal = Field(..., gt=0, max_digits=12, decimal_places=2)
    size_unit: Literal["SQM", "SQFT"] = "SQM"
    furnishing: Literal["UNFURNISHED", "PARTLY", "FURNISHED"] = "UNFURNISHED"
    default_deposit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=2)
    electricity_meter: Optional[str] = Field(default=None, max_length=40)
    water_meter: Optional[str] = Field(default=None, max_length=40)
    notes: Optional[str] = Field(default=None, max_length=4000)
    attributes: Dict[str, Any] = Field(default_factory=dict)


class UnitCreate(UnitFields):
    property_id: uuid.UUID
    unit_type_id: uuid.UUID
    code: Code
    base_price: Decimal = Money
    price_period: Period = "MONTHLY"
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")


class UnitUpdate(UnitFields):
    size: Decimal = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    size_unit: Literal["SQM", "SQFT"] = None  # type: ignore[assignment]
    furnishing: Literal["UNFURNISHED", "PARTLY", "FURNISHED"] = None  # type: ignore[assignment]


class StatusBody(StrictModel):
    to_status: Literal["AVAILABLE", "UNDER_MAINTENANCE", "OCCUPIED", "RETIRED"]
    reason: str = Field(..., min_length=3, max_length=500)


class PriceBody(StrictModel):
    amount: Decimal = Money
    effective_from: date
    reason: str = Field(..., min_length=3, max_length=500)


class InventoryBody(StrictModel):
    name_en: str = Field(..., min_length=2, max_length=120)
    name_km: Optional[str] = Field(default=None, max_length=120)
    quantity: int = Field(default=1, ge=1, le=10_000)
    condition: Condition = "GOOD"
    serial_no: Optional[str] = Field(default=None, max_length=60)
    notes: Optional[str] = Field(default=None, max_length=500)
    is_active: bool = True


# ------------------------------------------------------------------------------- helpers
async def scoped_unit(db: AsyncSession, cu: CurrentUser, unit_id: uuid.UUID, lock: bool = False) -> RentableUnit:
    stmt = select(RentableUnit).where(RentableUnit.id == unit_id, us.unit_scope(cu))
    u = (await db.execute(stmt.with_for_update() if lock else stmt)).scalar_one_or_none()
    if u is None:
        raise await deny_as_missing(db, cu, "Unit", unit_id, "Unit")
    return u


async def unit_labels(db: AsyncSession, rows: List[RentableUnit]) -> List[Dict[str, Any]]:
    types = {t.id: t for t in (await db.execute(select(UnitType).where(UnitType.id.in_({r.unit_type_id for r in rows})))).scalars()}
    props = {p.id: p for p in (await db.execute(select(Property).where(Property.id.in_({r.property_id for r in rows})))).scalars()}
    buildings = dict((await db.execute(select(Building.id, Building.code).where(Building.id.in_({r.building_id for r in rows if r.building_id})))).tuples().all())
    return [{**row(r), "type_name_en": types[r.unit_type_id].name_en, "type_name_km": types[r.unit_type_id].name_km, "capacity": types[r.unit_type_id].capacity,
             "property_code": props[r.property_id].code, "property_name_en": props[r.property_id].name_en, "property_name_km": props[r.property_id].name_km,
             "building_code": buildings.get(r.building_id)} for r in rows]


async def _check_building(db: AsyncSession, property_id: uuid.UUID, building_id: Optional[uuid.UUID]) -> None:
    if building_id and not (await db.execute(select(Building.id).where(Building.id == building_id, Building.property_id == property_id, Building.is_active.is_(True)))).first():
        raise unprocessable("INVALID_BUILDING", "Choose an active building of this property")


async def _save_attributes(db: AsyncSession, unit: RentableUnit, given: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Only the attributes in `given` change; an empty value removes one."""
    defs = {d.key: d for d in (await db.execute(select(UnitAttributeDefinition).where(
        UnitAttributeDefinition.unit_type_id == unit.unit_type_id, UnitAttributeDefinition.is_active.is_(True)))).scalars()}
    unknown = set(given) - set(defs)
    if unknown:
        raise unprocessable("UNKNOWN_ATTRIBUTE", "This unit type has no attribute: " + ", ".join(sorted(unknown)))
    have = {v.definition_id: v for v in (await db.execute(select(UnitAttributeValue).where(UnitAttributeValue.unit_id == unit.id))).scalars()}
    old, new = {}, {}
    for key, raw in given.items():
        d, current = defs[key], have.get(defs[key].id)
        empty = raw is None or str(raw).strip() == ""
        value, number = (None, None) if empty else us.attribute_value(d, raw)
        if (current.value if current else None) == value:
            continue
        old[key], new[key] = current.value if current else None, value
        if value is None:
            await db.delete(current)
        elif current:
            current.value, current.value_num = value, number
        else:
            db.add(UnitAttributeValue(unit_id=unit.id, definition_id=d.id, value=value, value_num=number))
    await db.flush()
    return old, new


async def _create_unit(db: AsyncSession, cu: CurrentUser, prop: Property, payload: UnitCreate) -> RentableUnit:
    if prop.status != "ACTIVE":
        raise unprocessable("PROPERTY_INACTIVE", "The property is not active")
    if not (await db.execute(select(UnitType.id).where(UnitType.id == payload.unit_type_id, UnitType.is_active.is_(True)))).first():
        raise unprocessable("INVALID_UNIT_TYPE", "Choose an active unit type")
    await _check_building(db, prop.id, payload.building_id)
    await check_currency(db, payload.currency)
    if (await db.execute(select(RentableUnit.id).where(RentableUnit.company_id == prop.company_id, RentableUnit.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", f"Unit code {payload.code} already exists in this company", "លេខកូដបន្ទប់មានរួចហើយ")
    values = payload.model_dump(exclude={"attributes"})
    u = RentableUnit(**values, company_id=prop.company_id, status="UNAVAILABLE", created_by=cu.id)
    db.add(u)
    await db.flush()
    await _save_attributes(db, u, payload.attributes)
    db.add(UnitStatusHistory(unit_id=u.id, from_status=None, to_status="UNAVAILABLE", reason="Registered", user_id=cu.id))
    db.add(UnitBasePrice(unit_id=u.id, amount=u.base_price, currency=u.currency, effective_from=date.today(), reason="First price", created_by=cu.id))
    await audit(db, cu, "unit.created", "Unit", u.id, new={**values, "attributes": payload.attributes})
    return u


# ------------------------------------------------------------------------------- types and attributes (FR-PROP-004)
@router.get("/unit-types")
async def list_unit_types(cu: CurrentUser = Depends(require_permission("units", "view")), db: AsyncSession = Depends(get_db)):
    attrs: Dict[uuid.UUID, list] = {}
    for d in (await db.execute(select(UnitAttributeDefinition).order_by(UnitAttributeDefinition.sort_order, UnitAttributeDefinition.name_en))).scalars():
        attrs.setdefault(d.unit_type_id, []).append(row(d))
    return ok([{**row(t), "attributes": attrs.get(t.id, [])} for t in (await db.execute(select(UnitType).order_by(UnitType.name_en))).scalars()])


@router.get("/units/options")
async def unit_options(cu: CurrentUser = Depends(require_permission("units", "view")), db: AsyncSession = Depends(get_db)):
    """Active properties in scope with their buildings, for the unit and agreement forms."""
    buildings: Dict[uuid.UUID, list] = {}
    for b in (await db.execute(select(Building).where(Building.is_active.is_(True)).order_by(Building.code))).scalars():
        buildings.setdefault(b.property_id, []).append({"id": str(b.id), "code": b.code, "name_en": b.name_en, "name_km": b.name_km})
    props = (await db.execute(select(Property).where(cu.property_filter(), Property.status == "ACTIVE").order_by(Property.code))).scalars()
    return ok([{"id": str(p.id), "code": p.code, "name_en": p.name_en, "name_km": p.name_km, "branch_id": str(p.branch_id), "buildings": buildings.get(p.id, [])} for p in props])


@router.put("/unit-types")
async def save_unit_type(payload: UnitTypeBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    t = (await db.execute(select(UnitType).where(UnitType.code == payload.code).with_for_update())).scalar_one_or_none()
    if t is None:
        t = UnitType(**payload.model_dump(), created_by=cu.id)
        db.add(t)
        old, new = None, payload.model_dump()
    else:
        used = select(AgreementUnit.id).join(RentableUnit, RentableUnit.id == AgreementUnit.unit_id).where(RentableUnit.unit_type_id == t.id, AgreementUnit.blocking.is_(True))
        if payload.capacity != t.capacity and (await db.execute(used.limit(1))).first():
            raise conflict("CAPACITY_IN_USE", "The capacity cannot change while units of this type have agreements")
        old, new = apply_changes(t, payload.model_dump())
    await audit(db, cu, "unit_type.saved", "UnitType", t.id, old=old, new=new)
    await db.commit()
    return ok(row(t))


@router.put("/unit-types/{type_id}/attributes")
async def save_attribute(type_id: uuid.UUID, payload: AttributeBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    if await db.get(UnitType, type_id) is None:
        raise await deny_as_missing(db, cu, "UnitType", type_id, "Unit type")
    d = (await db.execute(select(UnitAttributeDefinition).where(UnitAttributeDefinition.unit_type_id == type_id, UnitAttributeDefinition.key == payload.key))).scalar_one_or_none()
    if d is None:
        d = UnitAttributeDefinition(**payload.model_dump(), unit_type_id=type_id, created_by=cu.id)
        db.add(d)
        old, new = None, payload.model_dump()
    else:
        if payload.data_type != d.data_type and (await db.execute(select(UnitAttributeValue.id).where(UnitAttributeValue.definition_id == d.id).limit(1))).first():
            raise conflict("ATTRIBUTE_IN_USE", "The kind of value cannot change while units use this attribute")
        old, new = apply_changes(d, payload.model_dump())
    await audit(db, cu, "unit_attribute.saved", "UnitType", type_id, old=old, new=new)
    await db.commit()
    return ok(row(d))


# ------------------------------------------------------------------------------- register and availability (FR-PROP-003, FR-PROP-007)
@router.get("/units")
async def list_units(
    q: Optional[str] = None, branch_id: Optional[uuid.UUID] = None, property_id: Optional[uuid.UUID] = None, building_id: Optional[uuid.UUID] = None, unit_type_id: Optional[uuid.UUID] = None,
    status: Optional[str] = None, furnishing: Optional[str] = None, min_size: Optional[Decimal] = None, max_size: Optional[Decimal] = None,
    min_price: Optional[Decimal] = None, max_price: Optional[Decimal] = None, available_from: Optional[date] = None, available_to: Optional[date] = None,
    attr: List[str] = Query(default=[], max_length=10), sort: Optional[str] = None, page: int = 1, page_size: int = 25,
    cu: CurrentUser = Depends(require_permission("units", "view")), db: AsyncSession = Depends(get_db),
):
    """With available_from the list holds only units that can be let from that day (to available_to, or without an end)."""
    stmt = select(RentableUnit).where(us.unit_scope(cu))
    if q:
        stmt = stmt.where(or_(RentableUnit.code.ilike(like(q), escape="\\"), RentableUnit.property_id.in_(
            select(Property.id).where(or_(Property.code.ilike(like(q), escape="\\"), Property.name_en.ilike(like(q), escape="\\"), Property.name_km.ilike(like(q), escape="\\"))))))
    if branch_id:
        stmt = stmt.where(RentableUnit.property_id.in_(select(Property.id).where(Property.branch_id == branch_id)))
    for column, value in ((RentableUnit.property_id, property_id), (RentableUnit.building_id, building_id), (RentableUnit.unit_type_id, unit_type_id),
                          (RentableUnit.status, status), (RentableUnit.furnishing, furnishing)):
        if value:
            stmt = stmt.where(column == value)
    for column, low, high in ((RentableUnit.size, min_size, max_size), (RentableUnit.base_price, min_price, max_price)):
        if low is not None:
            stmt = stmt.where(column >= low)
        if high is not None:
            stmt = stmt.where(column <= high)
    for a in attr:
        m = re.fullmatch(r"([a-z][a-z0-9_]{0,29})(>=|<=|=)(.{1,300})", a)
        if not m:
            raise unprocessable("INVALID_FILTER", "Write an attribute filter like bedrooms>=2 or balcony=true")
        key, op, value = m.groups()
        if op == "=":
            cond = UnitAttributeValue.value == value.strip()
        else:
            try:
                number = Decimal(value)
            except ArithmeticError:
                raise unprocessable("INVALID_FILTER", "Compare with a number")
            cond = UnitAttributeValue.value_num >= number if op == ">=" else UnitAttributeValue.value_num <= number
        stmt = stmt.where(exists().where(UnitAttributeValue.unit_id == RentableUnit.id, UnitAttributeDefinition.id == UnitAttributeValue.definition_id, UnitAttributeDefinition.key == key, cond))
    if available_to and not available_from:
        raise unprocessable("INVALID_DATES", "Choose the first day too")
    if available_from:
        if available_to and available_to < available_from:
            raise unprocessable("INVALID_DATES", "The end date is before the start date", "កាលបរិច្ឆេទបញ្ចប់មុនកាលបរិច្ឆេទចាប់ផ្តើម")
        # A tenant who stays after the end date still has the unit until the move-out (BR-AGR-006).
        staying = select(AgreementUnit.unit_id).join(RentalAgreement, RentalAgreement.id == AgreementUnit.agreement_id).join(RentableUnit, RentableUnit.id == AgreementUnit.unit_id).join(
            UnitType, UnitType.id == RentableUnit.unit_type_id).where(RentalAgreement.status == "ACTIVE", AgreementUnit.blocking.is_(True), AgreementUnit.occupancy_end < date.today(), UnitType.capacity == 1)
        stmt = stmt.where(RentableUnit.status.in_(("AVAILABLE", "RESERVED", "OCCUPIED")), RentableUnit.id.not_in(us.held_units(available_from, available_to)), RentableUnit.id.not_in(staying))
    stmt = apply_sort(stmt, RentableUnit, sort, ("code", "size", "base_price", "status", "created_at"), "code")
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok(await unit_labels(db, rows), page=page, page_size=page_size, total=total)


@router.post("/units", status_code=201)
async def create_unit(payload: UnitCreate, cu: CurrentUser = Depends(require_permission("units", "create")), db: AsyncSession = Depends(get_db)):
    prop = await scoped_property(db, cu, payload.property_id)
    u = await _create_unit(db, cu, prop, payload)
    await db.commit()
    return ok((await unit_labels(db, [u]))[0])


# ------------------------------------------------------------------------------- import (FR-PROP-013)
IMPORT_COLUMNS = ["code", "property_code", "building_code", "floor", "unit_type_code", "size", "size_unit", "furnishing", "base_price", "price_period", "currency",
                  "default_deposit", "electricity_meter", "water_meter", "notes"]
MAX_IMPORT = 1000


@router.get("/units/import-template")
async def import_template(cu: CurrentUser = Depends(require_permission("units", "create"))):
    example = ["A-101", "P1", "A", "1", "APARTMENT", "45", "SQM", "FURNISHED", "600", "MONTHLY", "USD", "600", "", "", ""]
    body = ",".join(IMPORT_COLUMNS + ["attr:bedrooms"]) + "\r\n" + ",".join(example + ["2"]) + "\r\n"
    return Response("\ufeff" + body, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="units-import.csv"'})


def _table(name: str, data: bytes) -> List[List[str]]:
    if name.lower().endswith(".csv"):
        try:
            table = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
        except (UnicodeDecodeError, csv.Error):
            raise unprocessable("INVALID_FILE", "Save the CSV file as UTF-8")
    else:
        check_type(name, data)
        try:
            sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
            table = [["" if c is None else str(c) for c in r[:60]] for r in sheet.iter_rows(max_row=MAX_IMPORT + 2, values_only=True)]
        except AppException:
            raise
        except Exception:
            raise unprocessable("INVALID_FILE", "The spreadsheet cannot be read")
    table = [[c.strip() for c in r] for r in table if any(c.strip() for c in r)]
    if not table:
        raise unprocessable("INVALID_FILE", "The file is empty")
    if len(table) - 1 > MAX_IMPORT:
        raise unprocessable("TOO_MANY_ROWS", f"Import at most {MAX_IMPORT} rows at a time")
    return table


async def read_table(db: AsyncSession, file: UploadFile, columns: Sequence[str], required: Sequence[str]) -> List[Dict[str, str]]:
    """The rows of an uploaded CSV or Excel file with known columns."""
    limit = (await get_system_settings(db)).max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise unprocessable("FILE_TOO_LARGE", "The file is too large")
    table = _table(file.filename or "file.csv", data)
    header = [h.lower() for h in table[0]]
    if set(header) - set(columns) - {""} or set(required) - set(header):
        raise unprocessable("INVALID_COLUMNS", f"The first row must hold: {', '.join(columns)}")
    return [dict(zip(header, r)) for r in table[1:]]


def _read_rows(name: str, data: bytes) -> List[Dict[str, str]]:
    table = _table(name, data)
    header = [h.lower() for h in table[0]]
    unknown = [h for h in header if h and h not in IMPORT_COLUMNS and not h.startswith("attr:")]
    missing = [h for h in ("code", "property_code", "unit_type_code", "size", "base_price") if h not in header]
    if unknown or missing:
        raise unprocessable("INVALID_COLUMNS", "; ".join(filter(None, [f"Unknown columns: {', '.join(unknown)}" if unknown else "", f"Missing columns: {', '.join(missing)}" if missing else ""])))
    return [dict(zip(header, r)) for r in table[1:]]


@router.post("/units/import")
async def import_units(commit: bool = False, file: UploadFile = File(...), cu: CurrentUser = Depends(require_permission("units", "create")), db: AsyncSession = Depends(get_db)):
    """Without commit: a preview with the problems of every row. With commit: all rows or none."""
    limit = (await get_system_settings(db)).max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise unprocessable("FILE_TOO_LARGE", "The file is too large")
    rows = _read_rows(file.filename or "file.csv", data)
    props = {p.code: p for p in (await db.execute(select(Property).where(cu.property_filter()))).scalars()}
    types = {t.code: t.id for t in (await db.execute(select(UnitType))).scalars()}
    buildings = {(b.property_id, b.code): b.id for b in (await db.execute(select(Building).where(Building.property_id.in_([p.id for p in props.values()])))).scalars()}
    await us.lock_units(db, [])  # opens the transaction, so the savepoints below never commit by themselves on SQLite
    out, bad = [], 0
    for n, r in enumerate(rows, start=2):
        errors: List[str] = []
        prop, type_id = props.get(r.get("property_code", "").upper()), types.get(r.get("unit_type_code", "").upper())
        building = r.get("building_code", "").upper()
        if prop is None:
            errors.append("Unknown property")
        if type_id is None:
            errors.append("Unknown unit type")
        if prop and building and (prop.id, building) not in buildings:
            errors.append("Unknown building")
        if not errors:
            values: Dict[str, Any] = {k: r[k] for k in IMPORT_COLUMNS if r.get(k) and k not in ("property_code", "building_code", "unit_type_code")}
            for k in ("size_unit", "furnishing", "price_period", "currency"):
                if k in values:
                    values[k] = values[k].upper()
            try:
                body = UnitCreate(property_id=prop.id, unit_type_id=type_id, building_id=buildings.get((prop.id, building)), attributes={k[5:]: v for k, v in r.items() if k.startswith("attr:") and v}, **values)
                async with db.begin_nested():  # so one bad row does not end the check of the others
                    await _create_unit(db, cu, prop, body)
            except ValidationError as exc:
                errors += [f"{'.'.join(str(x) for x in e['loc'])}: {e['msg'].removeprefix('Value error, ')}" for e in exc.errors()]
            except AppException as exc:
                errors.append(exc.message)
        bad += bool(errors)
        out.append({"row": n, "code": r.get("code"), "property_code": r.get("property_code"), "unit_type_code": r.get("unit_type_code"), "size": r.get("size"), "base_price": r.get("base_price"), "errors": errors})
    done = commit and not bad
    if done:
        await audit(db, cu, "unit.imported", "Unit", None, new={"file": file.filename, "units": len(out)})
        await db.commit()
    else:
        await db.rollback()
    return ok({"rows": out, "valid": len(out) - bad, "invalid": bad, "imported": len(out) if done else 0})


# ------------------------------------------------------------------------------- one unit
@router.get("/units/{unit_id}")
async def get_unit(unit_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("units", "view")), db: AsyncSession = Depends(get_db)):
    u = await scoped_unit(db, cu, unit_id)
    names = dict((await db.execute(select(User.id, User.username))).tuples().all())
    values = {v.definition_id: v.value for v in (await db.execute(select(UnitAttributeValue).where(UnitAttributeValue.unit_id == u.id))).scalars()}
    defs = (await db.execute(select(UnitAttributeDefinition).where(UnitAttributeDefinition.unit_type_id == u.unit_type_id).order_by(UnitAttributeDefinition.sort_order, UnitAttributeDefinition.name_en))).scalars()
    out = (await unit_labels(db, [u]))[0]
    out["attributes"] = [{**row(d), "value": values.get(d.id)} for d in defs if d.is_active or d.id in values]
    out["missing_attributes"] = await us.missing_attributes(db, u)
    out["status_history"] = [{**row(h), "username": names.get(h.user_id, "system")} for h in (await db.execute(
        select(UnitStatusHistory).where(UnitStatusHistory.unit_id == u.id).order_by(UnitStatusHistory.created_at.desc()).limit(200))).scalars()]
    out["base_prices"] = [{**row(p), "approved_by": names.get(p.approved_by), "created_by": names.get(p.created_by)} for p in (await db.execute(
        select(UnitBasePrice).where(UnitBasePrice.unit_id == u.id).order_by(UnitBasePrice.effective_from.desc()))).scalars()]
    out["inventory"] = [row(i) for i in (await db.execute(select(UnitInventoryItem).where(UnitInventoryItem.unit_id == u.id, UnitInventoryItem.is_active.is_(True)).order_by(UnitInventoryItem.name_en))).scalars()]
    pending = (await db.execute(select(ApprovalRequest.request_type).where(ApprovalRequest.entity_type == "Unit", ApprovalRequest.entity_id == str(u.id), ApprovalRequest.status == "PENDING"))).scalars()
    out["pending_requests"] = sorted(pending)
    if cu.has_permission("agreements", "view"):
        q = (select(RentalAgreement, AgreementUnit, Tenant).join(AgreementUnit, AgreementUnit.agreement_id == RentalAgreement.id).outerjoin(Tenant, Tenant.id == RentalAgreement.primary_tenant_id)
             .where(AgreementUnit.unit_id == u.id).order_by(AgreementUnit.occupancy_start.desc()))
        out["agreements"] = [{"id": str(a.id), "agreement_no": a.agreement_no, "status": a.status, "tenant_en": t.name_en if t else None, "tenant_km": t.name_km if t else None,
                              "start": au.occupancy_start.isoformat(), "end": au.occupancy_end.isoformat() if au.occupancy_end else None} for a, au, t in (await db.execute(q)).all()]
    if cu.has_permission("inspections", "view"):
        out["inspections"] = [row(i, "remarks") for i in (await db.execute(select(Inspection).where(Inspection.unit_id == u.id).order_by(Inspection.scheduled_on.desc()))).scalars()]
    return ok(out)


@router.patch("/units/{unit_id}")
async def update_unit(unit_id: uuid.UUID, payload: UnitUpdate, request: Request, cu: CurrentUser = Depends(require_permission("units", "update")), db: AsyncSession = Depends(get_db)):
    u = await scoped_unit(db, cu, unit_id, lock=True)
    check_version(request, u)
    if u.status == "RETIRED":
        raise conflict("UNIT_RETIRED", "A retired unit cannot be changed")
    values = payload.model_dump(exclude_unset=True)
    attributes = values.pop("attributes", {})
    if values.get("building_id"):
        await _check_building(db, u.property_id, values["building_id"])
    old, new = apply_changes(u, values)
    before, after = await _save_attributes(db, u, attributes)
    if u.status != "UNAVAILABLE" and (gaps := await us.missing_attributes(db, u)):
        raise unprocessable("ATTRIBUTES_REQUIRED", "Fill in: " + ", ".join(gaps))
    await audit(db, cu, "unit.updated", "Unit", u.id, old={**old, **({"attributes": before} if before else {})}, new={**new, **({"attributes": after} if after else {})})
    await db.commit()
    return ok((await unit_labels(db, [u]))[0])


@router.post("/units/{unit_id}/status")
async def change_unit_status(unit_id: uuid.UUID, payload: StatusBody, cu: CurrentUser = Depends(require_permission("units", "update")), db: AsyncSession = Depends(get_db)):
    """BR-PROP-002: Reserved and Occupied come from agreements and move-ins; this endpoint takes the manual changes only."""
    await scoped_unit(db, cu, unit_id)
    u = (await us.lock_units(db, [unit_id]))[unit_id]
    target, manual = payload.to_status, {
        "UNAVAILABLE": ["AVAILABLE", "RETIRED"], "AVAILABLE": ["UNDER_MAINTENANCE", "RETIRED"], "OCCUPIED": ["UNDER_MAINTENANCE"], "UNDER_MAINTENANCE": ["AVAILABLE", "OCCUPIED", "RETIRED"]}
    if u.status == "OCCUPIED" and target == "AVAILABLE":  # AT-PROP-02
        from app.services.lease_service import open_steps
        steps = await open_steps(db, u) or ["move-out inspection"]
        raise conflict("MOVE_OUT_INCOMPLETE", f"Complete the move-out first: {', '.join(steps)}", "ត្រូវបញ្ចប់ការប្រគល់បន្ទប់វិញជាមុនសិន", {"open_steps": steps})
    us.assert_transition(manual, u.status, target, "Unit")
    moved_in = (await db.execute(select(AgreementUnit.id).join(RentalAgreement, RentalAgreement.id == AgreementUnit.agreement_id).where(
        AgreementUnit.unit_id == u.id, AgreementUnit.blocking.is_(True), AgreementUnit.moved_in_on.is_not(None)).limit(1))).first() is not None
    if target == "RETIRED":
        if await us.has_commitment(db, u.id):
            raise conflict("UNIT_HAS_AGREEMENT", "The unit has an active or future agreement", "បន្ទប់នេះមានកិច្ចសន្យាសកម្ម ឬនាពេលខាងមុខ")
        if not cu.has_permission("units", "approve"):
            await _no_pending(db, u, "UNIT_RETIRE")
            req = await create_request(db, cu, request_type="UNIT_RETIRE", title=f"Retire unit {u.code}", entity_type="Unit", entity_id=u.id, approver_roles=["GM", "OWNER"], reason=payload.reason, property_id=u.property_id)
            await db.commit()
            return ok({"id": str(u.id), "status": u.status, "approval_request_id": str(req.id)})
    elif u.status == "UNDER_MAINTENANCE" and (target == "OCCUPIED") != moved_in:
        raise conflict("INVALID_STATE_TRANSITION", "A unit with a tenant returns to Occupied" if moved_in else "The unit has no tenant, so it returns to Available")
    elif target == "AVAILABLE" and (gaps := await us.missing_attributes(db, u)):
        raise unprocessable("ATTRIBUTES_REQUIRED", "Fill in first: " + ", ".join(gaps), "សូមបំពេញព័ត៌មានជាមុនសិន", {"missing": gaps})
    await us.set_status(db, cu, u, target, payload.reason)
    if target == "AVAILABLE" and await us.has_commitment(db, u.id):
        await us.hold(db, cu, [u], "An agreement holds this unit")
    await db.commit()
    return ok({"id": str(u.id), "status": u.status, "approval_request_id": None})


async def _no_pending(db: AsyncSession, u: RentableUnit, request_type: str) -> None:
    if (await db.execute(select(ApprovalRequest.id).where(ApprovalRequest.entity_id == str(u.id), ApprovalRequest.request_type == request_type, ApprovalRequest.status == "PENDING"))).first():
        raise conflict("REQUEST_PENDING", "The same request is already waiting for approval", "សំណើដូចគ្នានេះកំពុងរង់ចាំការអនុម័ត")


@on_decision("UNIT_RETIRE")
async def _retire_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    if approved:
        uid = uuid.UUID(req.entity_id)
        u = (await us.lock_units(db, [uid]))[uid]
        if await us.has_commitment(db, u.id):
            raise conflict("UNIT_HAS_AGREEMENT", "The unit has an active or future agreement", "បន្ទប់នេះមានកិច្ចសន្យាសកម្ម ឬនាពេលខាងមុខ")
        await us.set_status(db, cu, u, "RETIRED", req.reason or "Retired")


# ------------------------------------------------------------------------------- base price (FR-PROP-010)
async def _set_price(db: AsyncSession, cu: CurrentUser, u: RentableUnit, amount: Decimal, since: date, reason: Optional[str], requested_by: uuid.UUID) -> None:
    p = (await db.execute(select(UnitBasePrice).where(UnitBasePrice.unit_id == u.id, UnitBasePrice.effective_from == since))).scalar_one_or_none()
    old = {"base_price": p.amount if p else await us.price_on(db, u, since)}
    if p is None:
        p = UnitBasePrice(unit_id=u.id, currency=u.currency, effective_from=since, created_by=requested_by)
        db.add(p)
    p.amount, p.reason, p.approved_by = amount, reason, cu.id
    await db.flush()
    u.base_price = await us.price_on(db, u, date.today())
    u.row_version += 1
    await audit(db, cu, "unit.base_price_changed", "Unit", u.id, old=old, new={"base_price": amount, "effective_from": since}, reason=reason)


@router.post("/units/{unit_id}/base-price")
async def change_base_price(unit_id: uuid.UUID, payload: PriceBody, cu: CurrentUser = Depends(require_permission("units", "update")), db: AsyncSession = Depends(get_db)):
    """AT-PROP-03: agreements keep their amounts. Without approval rights the change waits for the General Manager."""
    u = await scoped_unit(db, cu, unit_id, lock=True)
    if payload.effective_from < date.today():
        raise unprocessable("INVALID_DATE", "A base price cannot start in the past", "តម្លៃមិនអាចចាប់ផ្តើមក្នុងអតីតកាលទេ")
    if u.status == "RETIRED":
        raise conflict("UNIT_RETIRED", "A retired unit cannot be changed")
    if cu.has_permission("units", "approve"):
        await _set_price(db, cu, u, payload.amount, payload.effective_from, payload.reason, cu.id)
        request_id = None
    else:
        await _no_pending(db, u, "UNIT_PRICE")
        req = await create_request(db, cu, request_type="UNIT_PRICE", title=f"Base price of {u.code}: {u.base_price} to {payload.amount} {u.currency} from {payload.effective_from}", entity_type="Unit",
                                   entity_id=u.id, approver_roles=["GM", "OWNER"], payload={"amount": str(payload.amount), "effective_from": payload.effective_from.isoformat()}, reason=payload.reason, property_id=u.property_id)
        request_id = str(req.id)
    await db.commit()
    return ok({"id": str(u.id), "base_price": str(u.base_price), "approval_request_id": request_id})


@on_decision("UNIT_PRICE")
async def _price_decided(db: AsyncSession, cu: CurrentUser, req: ApprovalRequest, approved: bool) -> None:
    if approved:
        uid = uuid.UUID(req.entity_id)
        u = (await us.lock_units(db, [uid]))[uid]
        since = max(date.fromisoformat(req.payload["effective_from"]), date.today())  # a late approval never changes the past
        await _set_price(db, cu, u, Decimal(req.payload["amount"]), since, req.reason, req.requested_by)


# ------------------------------------------------------------------------------- inventory (FR-PROP-008)
@router.post("/units/{unit_id}/inventory", status_code=201)
async def add_inventory(unit_id: uuid.UUID, payload: InventoryBody, cu: CurrentUser = Depends(require_permission("units", "update")), db: AsyncSession = Depends(get_db)):
    u = await scoped_unit(db, cu, unit_id)
    i = UnitInventoryItem(**payload.model_dump(), unit_id=u.id, created_by=cu.id)
    db.add(i)
    await audit(db, cu, "unit.inventory_added", "Unit", u.id, new=payload.model_dump())
    await db.commit()
    return ok(row(i))


@router.put("/units/{unit_id}/inventory/{item_id}")
async def update_inventory(unit_id: uuid.UUID, item_id: uuid.UUID, payload: InventoryBody, cu: CurrentUser = Depends(require_permission("units", "update")), db: AsyncSession = Depends(get_db)):
    """Set is_active to false to take an item off the list; past inspections keep it."""
    u = await scoped_unit(db, cu, unit_id)
    i = (await db.execute(select(UnitInventoryItem).where(and_(UnitInventoryItem.id == item_id, UnitInventoryItem.unit_id == u.id)).with_for_update())).scalar_one_or_none()
    if i is None:
        raise await deny_as_missing(db, cu, "UnitInventoryItem", item_id, "Inventory item")
    old, new = apply_changes(i, payload.model_dump())
    await audit(db, cu, "unit.inventory_updated", "Unit", u.id, old=old, new=new)
    await db.commit()
    return ok(row(i))
