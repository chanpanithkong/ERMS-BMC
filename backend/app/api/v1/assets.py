"""Vehicle and equipment rental: asset types, bookings by date and time, check-out and check-in (FR-AST-001..005)."""
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.finance_common import Currency3, Money, Reason, in_scope, labels, scoped, usernames
from app.api.v1.tenants import scoped_tenant
from app.api.v1.units import scoped_unit
from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, require_permission
from app.core.exceptions import conflict, not_found, unprocessable
from app.models.asset import AssetBooking, AssetType, UsageReading
from app.models.base import as_utc, utc_now
from app.models.billing import Invoice
from app.models.property import Property
from app.models.tenant import Tenant
from app.models.unit import RentableUnit, UnitAttributeDefinition, UnitType
from app.schemas.common import StrictModel, ok
from app.services import asset_service as svc
from app.services import unit_service as us
from app.services.billing_service import draft
from app.services.common import apply_changes, apply_sort, assert_transition, audit, json_safe, like, paginate, row
from app.services.idempotency import Once, once
from app.services.numbering import next_number
from app.services.options import option

TRANSITIONS = {"BOOKED": ["CHECKED_OUT", "CANCELLED"], "CHECKED_OUT": ["RETURNED"]}


async def enabled(_: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> None:
    """D-12: the module is off until the company switches it on."""
    if not await option(db, "assets_enabled"):
        raise not_found("Page")


router = APIRouter(tags=["Vehicle and equipment rental"], dependencies=[Depends(enabled)])


# ------------------------------------------------------------------------------- types
class TypeBody(StrictModel):
    name_en: str = Field(..., min_length=2, max_length=80)
    name_km: Optional[str] = Field(default=None, max_length=80)
    meter_unit: Literal["KMS", "HOURS", "NONE"] = "KMS"
    buffer_minutes: int = Field(default=60, ge=0, le=10_080)
    grace_minutes: int = Field(default=30, ge=0, le=1440)


class NewType(TypeBody):
    code: str = Field(..., pattern=r"^[A-Z][A-Z0-9_]{1,29}$")


@router.get("/asset-types")
async def list_types(cu: CurrentUser = Depends(require_permission("units", "view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(AssetType, UnitType).join(UnitType, UnitType.id == AssetType.unit_type_id).order_by(UnitType.name_en))).tuples().all()
    return ok([{**row(a), "code": t.code, "name_en": t.name_en, "name_km": t.name_km} for a, t in rows])


@router.post("/asset-types", status_code=201)
async def create_type(payload: NewType, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(UnitType.id).where(UnitType.code == payload.code))).first():
        raise conflict("CODE_IN_USE", "This code is used already", "លេខកូដនេះត្រូវបានប្រើរួចហើយ")
    t = UnitType(id=uuid.uuid4(), code=payload.code, name_en=payload.name_en, name_km=payload.name_km, capacity=1, created_by=cu.id)
    db.add(t)
    await db.flush()
    for n, (key, en, km, kind, unit, required) in enumerate(svc.ATTRIBUTES):
        db.add(UnitAttributeDefinition(unit_type_id=t.id, key=key, name_en=en, name_km=km, data_type=kind, unit_label=unit, required=required, options=[], sort_order=n))
    a = AssetType(id=uuid.uuid4(), unit_type_id=t.id, meter_unit=payload.meter_unit, buffer_minutes=payload.buffer_minutes, grace_minutes=payload.grace_minutes, created_by=cu.id)
    db.add(a)
    await audit(db, cu, "asset_type.created", "AssetType", a.id, new=payload.model_dump())
    await db.commit()
    return ok({**row(a), "code": t.code})


@router.put("/asset-types/{type_id}")
async def change_type(type_id: uuid.UUID, payload: TypeBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    a = (await db.execute(select(AssetType).where(AssetType.id == type_id).with_for_update())).scalar_one_or_none()
    if a is None:
        raise not_found("Asset type")
    values = payload.model_dump()
    t = await db.get(UnitType, a.unit_type_id)
    t.name_en, t.name_km = values.pop("name_en"), values.pop("name_km")
    old, new = apply_changes(a, values)
    await audit(db, cu, "asset_type.updated", "AssetType", a.id, old=old, new=new)
    await db.commit()
    return ok(row(a))


@router.get("/assets")
async def list_assets(property_id: Optional[uuid.UUID] = None, start_at: Optional[AwareDatetime] = None, end_at: Optional[AwareDatetime] = None, cu: CurrentUser = Depends(require_permission("units", "view")), db: AsyncSession = Depends(get_db)):
    """Every asset in scope with its next booking; with a period also whether it is free."""
    q = select(RentableUnit, AssetType, UnitType).join(AssetType, AssetType.unit_type_id == RentableUnit.unit_type_id).join(UnitType, UnitType.id == RentableUnit.unit_type_id).where(in_scope(cu, RentableUnit.property_id), RentableUnit.status != "RETIRED").order_by(RentableUnit.code)
    if property_id:
        q = q.where(RentableUnit.property_id == property_id)
    found = (await db.execute(q)).tuples().all()
    names = await labels(db, [u for u, _, _ in found])
    ends: Dict[uuid.UUID, List[Any]] = {}
    for uid, d, day in await svc.expiries(db, [u.id for u, _, _ in found]):
        ends.setdefault(uid, []).append({"name_en": d.name_en, "name_km": d.name_km, "date": day.isoformat(), "expired": day < date.today()})
    out = []
    for (u, a, t), n in zip(found, names):
        free = None
        if start_at and end_at and end_at > start_at:
            free = u.status not in ("UNAVAILABLE", "UNDER_MAINTENANCE") and not await svc.overlaps(db, u.id, start_at, end_at, a.buffer_minutes) and all(date.fromisoformat(x["date"]) >= end_at.astimezone().date() for x in ends.get(u.id, []))
        reading = await svc.last_reading(db, u.id)
        out.append({"id": str(u.id), "code": u.code, "status": u.status, "property_id": str(u.property_id), **n, "type_en": t.name_en, "type_km": t.name_km, "meter_unit": a.meter_unit, "base_price": str(u.base_price), "price_period": u.price_period, "currency": u.currency,
                    "default_deposit": str(u.default_deposit), "last_reading": str(reading) if reading is not None else None, "documents": ends.get(u.id, []), "free": free})
    return ok(out)


# ------------------------------------------------------------------------------- bookings
class BookingBody(StrictModel):
    unit_id: uuid.UUID
    tenant_id: uuid.UUID
    start_at: AwareDatetime
    end_at: AwareDatetime
    currency: Currency3 = "USD"
    rate: Money
    rate_period: Literal["HOUR", "DAY"] = "DAY"
    daily_limit: Optional[Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]] = None
    overage_rate: Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=4)] = Decimal("0")
    late_rate: Money = Decimal("0")
    deposit: Money = Decimal("0")
    notes: Optional[str] = Field(default=None, max_length=2000)


def _view(b: AssetBooking, extra: Dict[str, Any]) -> Dict[str, Any]:
    return {**row(b), "start_at": as_utc(b.start_at).isoformat(), "end_at": as_utc(b.end_at).isoformat(), **extra}


async def _asset(db: AsyncSession, cu: CurrentUser, unit_id: uuid.UUID) -> RentableUnit:
    await scoped_unit(db, cu, unit_id)
    return (await us.lock_units(db, [unit_id]))[unit_id]


@router.get("/asset-bookings")
async def list_bookings(q: Optional[str] = None, status: Optional[str] = None, unit_id: Optional[uuid.UUID] = None, property_id: Optional[uuid.UUID] = None, date_from: Optional[date] = None, date_to: Optional[date] = None, late: bool = False,
                        sort: str = "-start_at", page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(require_permission("agreements", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(AssetBooking).join(RentableUnit, RentableUnit.id == AssetBooking.unit_id).join(Tenant, Tenant.id == AssetBooking.tenant_id).where(in_scope(cu, AssetBooking.property_id))
    if q:
        stmt = stmt.where(or_(*(c.ilike(like(q), escape="\\") for c in (AssetBooking.booking_no, RentableUnit.code, Tenant.name_en, Tenant.name_km, Tenant.tenant_code))))
    for column, value in ((AssetBooking.status, status), (AssetBooking.unit_id, unit_id), (AssetBooking.property_id, property_id)):
        if value:
            stmt = stmt.where(column == value)
    if date_from:
        stmt = stmt.where(AssetBooking.end_at >= datetime.combine(date_from, datetime.min.time()).astimezone())
    if date_to:
        stmt = stmt.where(AssetBooking.start_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time()).astimezone())
    if late:
        stmt = stmt.where(AssetBooking.status == "CHECKED_OUT", AssetBooking.end_at < utc_now())
    rows, total, page, page_size = await paginate(db, apply_sort(stmt, AssetBooking, sort, ("start_at", "end_at", "booking_no", "status")), page, page_size)
    codes = dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.id.in_([b.unit_id for b in rows])))).tuples().all())
    return ok([_view(b, {**n, "unit_code": codes[b.unit_id], "is_late": b.status == "CHECKED_OUT" and as_utc(b.end_at) < utc_now()}) for b, n in zip(rows, await labels(db, rows))], page=page, page_size=page_size, total=total)


@router.get("/asset-bookings/{booking_id}")
async def get_booking(booking_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("agreements", "view")), db: AsyncSession = Depends(get_db)):
    b = await scoped(db, cu, AssetBooking, booking_id, "Booking")
    unit, users = await db.get(RentableUnit, b.unit_id), await usernames(db)
    t, inv = await svc.type_of(db, unit), await db.get(Invoice, b.invoice_id) if b.invoice_id else None
    readings = (await db.execute(select(UsageReading).where(UsageReading.booking_id == b.id).order_by(UsageReading.taken_at))).scalars()
    last = await svc.last_reading(db, unit.id)
    return ok(_view(b, {**(await labels(db, [b]))[0], "unit_code": unit.code, "meter_unit": t.meter_unit, "grace_minutes": t.grace_minutes, "last_reading": str(last) if last is not None else None, "is_late": b.status == "CHECKED_OUT" and as_utc(b.end_at) < utc_now(), "expected_rent": str(b.rate * svc.units_of(b)),
                        "invoice_no": inv.invoice_no if inv else None, "invoice_status": inv.status if inv else None, "deposit_received": str(max(await svc.free_credit(db, b), Decimal("0"))) if b.status != "RETURNED" else None,
                        "readings": [{**row(r), "taken_at": as_utc(r.taken_at).isoformat(), "by": users.get(r.created_by)} for r in readings]}))


@router.post("/asset-bookings", status_code=201)
async def book(payload: BookingBody, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("agreements", "create")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    if payload.end_at <= payload.start_at or payload.end_at - payload.start_at > timedelta(days=366):
        raise unprocessable("INVALID_DATES", "The return must be after the start, within one year", "ពេលប្រគល់ត្រូវនៅក្រោយពេលចាប់ផ្តើម")
    if payload.start_at < utc_now() - timedelta(hours=24):
        raise unprocessable("INVALID_DATES", "The start is in the past", "ពេលចាប់ផ្តើមស្ថិតនៅអតីតកាល")
    tenant = await scoped_tenant(db, cu, payload.tenant_id)
    if tenant.status == "FLAGGED":
        raise conflict("TENANT_FLAGGED", "This tenant is flagged. Resolve the flag first.", "អ្នកជួលនេះត្រូវបានដាក់សញ្ញា។ សូមដោះស្រាយជាមុនសិន។")
    unit = await _asset(db, cu, payload.unit_id)
    prop = await db.get(Property, unit.property_id)
    if tenant.company_id != prop.company_id:
        raise unprocessable("OTHER_COMPANY", "The tenant belongs to another company")
    t = await svc.check_free(db, unit, payload.start_at, payload.end_at)
    if payload.daily_limit is not None and t.meter_unit == "NONE":
        raise unprocessable("NO_METER", "This type has no usage meter", "ប្រភេទនេះមិនមានឧបករណ៍រាប់ការប្រើប្រាស់ទេ")
    company, branch = await svc.place(db, prop)
    b = AssetBooking(id=uuid.uuid4(), **payload.model_dump(), company_id=prop.company_id, property_id=prop.id, booking_no=await next_number(db, "BOOKING", company, branch, prop.code), status="BOOKED", row_version=1, charges=[], created_by=cu.id)
    db.add(b)
    await audit(db, cu, "asset_booking.created", "AssetBooking", b.id, new={"booking_no": b.booking_no, **payload.model_dump()})
    return await o.finish(ok({"id": str(b.id), "booking_no": b.booking_no, "status": b.status, "expected_rent": str(b.rate * svc.units_of(b))}))


async def _locked(db: AsyncSession, cu: CurrentUser, booking_id: uuid.UUID) -> tuple[AssetBooking, RentableUnit]:
    """Unit first, then the booking: the same order as in book()."""
    b = await scoped(db, cu, AssetBooking, booking_id, "Booking")
    unit = await _asset(db, cu, b.unit_id)
    return await scoped(db, cu, AssetBooking, booking_id, "Booking", True), unit


class ExtendBody(StrictModel):
    end_at: AwareDatetime


@router.post("/asset-bookings/{booking_id}/extend")
async def extend(booking_id: uuid.UUID, payload: ExtendBody, cu: CurrentUser = Depends(require_permission("agreements", "update")), db: AsyncSession = Depends(get_db)):
    b, unit = await _locked(db, cu, booking_id)
    if b.status not in svc.HOLDS:
        raise conflict("INVALID_STATE_TRANSITION", "This booking is over", "ការកក់នេះបានបញ្ចប់ហើយ")
    if payload.end_at <= as_utc(b.end_at) or payload.end_at <= utc_now():
        raise unprocessable("INVALID_DATES", "The new return must be later than the present one", "ពេលប្រគល់ថ្មីត្រូវនៅក្រោយពេលបច្ចុប្បន្ន")
    await svc.check_free(db, unit, as_utc(b.start_at), payload.end_at, b.id)
    old, b.end_at, b.row_version = b.end_at, payload.end_at, b.row_version + 1
    await audit(db, cu, "asset_booking.extended", "AssetBooking", b.id, old={"end_at": old}, new={"end_at": b.end_at})
    await db.commit()
    return ok({"id": str(b.id), "expected_rent": str(b.rate * svc.units_of(b))})


class CancelBody(StrictModel):
    reason: Reason


@router.post("/asset-bookings/{booking_id}/cancel")
async def cancel(booking_id: uuid.UUID, payload: CancelBody, cu: CurrentUser = Depends(require_permission("agreements", "update")), db: AsyncSession = Depends(get_db)):
    b, _ = await _locked(db, cu, booking_id)
    assert_transition(TRANSITIONS, b.status, "CANCELLED", "Booking")
    b.status, b.cancel_reason, b.row_version = "CANCELLED", payload.reason, b.row_version + 1
    await audit(db, cu, "asset_booking.cancelled", "AssetBooking", b.id, reason=payload.reason)
    await db.commit()
    return ok({"id": str(b.id), "status": b.status})


class CheckBody(StrictModel):
    taken_at: Optional[AwareDatetime] = None
    reading: Optional[Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]] = None
    fuel_pct: Optional[int] = Field(default=None, ge=0, le=100)
    condition: Literal["GOOD", "FAIR", "DAMAGED"]
    remarks: Optional[str] = Field(default=None, max_length=2000)
    signatory: Optional[str] = Field(default=None, max_length=150)


class ExtraCharge(StrictModel):
    charge_code: Literal["DAMAGE", "FUEL", "OTHER"]
    description: str = Field(..., min_length=3, max_length=280)
    amount: Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2)]


class ReturnBody(CheckBody):
    charges: List[ExtraCharge] = Field(default_factory=list, max_length=20)


async def _reading(db: AsyncSession, cu: CurrentUser, b: AssetBooking, unit: RentableUnit, kind: str, p: CheckBody) -> UsageReading:
    """BR-UTIL-001: a meter never runs backwards."""
    t, at = await svc.type_of(db, unit), p.taken_at or utc_now()
    if at > utc_now() + timedelta(minutes=5):
        raise unprocessable("INVALID_DATES", "The time is in the future", "ពេលវេលាស្ថិតនៅអនាគត")
    if t.meter_unit != "NONE" and p.reading is None:
        raise unprocessable("READING_REQUIRED", "Enter the odometer or hour meter", "សូមបញ្ចូលលេខគីឡូម៉ែត្រ ឬម៉ោងប្រើប្រាស់")
    last = await svc.last_reading(db, unit.id)
    if p.reading is not None and last is not None and p.reading < last:
        raise unprocessable("READING_TOO_LOW", f"The last reading was {last.normalize():f}", f"លេខចុងក្រោយគឺ {last.normalize():f}")
    if p.condition == "DAMAGED" and not (p.remarks or "").strip():
        raise unprocessable("REMARKS_REQUIRED", "Describe the damage", "សូមពិពណ៌នាការខូចខាត")
    r = UsageReading(id=uuid.uuid4(), booking_id=b.id, unit_id=unit.id, kind=kind, taken_at=at, created_by=cu.id, **p.model_dump(include={"reading", "fuel_pct", "condition", "remarks", "signatory"}))
    db.add(r)
    return r


@router.post("/asset-bookings/{booking_id}/check-out")
async def check_out(booking_id: uuid.UUID, payload: CheckBody, cu: CurrentUser = Depends(require_permission("inspections", "update")), db: AsyncSession = Depends(get_db)):
    b, unit = await _locked(db, cu, booking_id)
    assert_transition(TRANSITIONS, b.status, "CHECKED_OUT", "Booking")
    await svc.check_free(db, unit, min(as_utc(b.start_at), utc_now()), as_utc(b.end_at), b.id)  # repair or an expired document since the booking
    if utc_now() >= as_utc(b.end_at):
        raise conflict("BOOKING_OVER", "The booked time is over. Extend it or cancel it.", "ពេលកក់បានផុតកំណត់។ សូមពន្យារ ឬបោះបង់។")
    have = await svc.free_credit(db, b)
    if have < b.deposit:
        raise conflict("DEPOSIT_REQUIRED", f"The deposit of {b.deposit} {b.currency} is not received ({max(have, Decimal('0'))}). Record it as a payment without an invoice.", f"ប្រាក់កក់ {b.deposit} {b.currency} មិនទាន់បានទទួលទេ", {"required": str(b.deposit), "received": str(have)})
    r = await _reading(db, cu, b, unit, "OUT", payload)
    b.status, b.row_version = "CHECKED_OUT", b.row_version + 1
    await us.set_status(db, cu, unit, "OCCUPIED", f"Booking {b.booking_no}")
    await audit(db, cu, "asset_booking.checked_out", "AssetBooking", b.id, new=payload.model_dump() | {"taken_at": r.taken_at})
    await db.commit()
    return ok({"id": str(b.id), "status": b.status})


@router.post("/asset-bookings/{booking_id}/check-in")
async def check_in(booking_id: uuid.UUID, payload: ReturnBody, cu: CurrentUser = Depends(require_permission("inspections", "update")), db: AsyncSession = Depends(get_db)):
    """Records the return and proposes the charges as a draft invoice; finance staff check and issue it."""
    b, unit = await _locked(db, cu, booking_id)
    assert_transition(TRANSITIONS, b.status, "RETURNED", "Booking")
    out = (await db.execute(select(UsageReading).where(UsageReading.booking_id == b.id, UsageReading.kind == "OUT"))).scalar_one()
    r = await _reading(db, cu, b, unit, "IN", payload)
    if as_utc(r.taken_at) <= as_utc(out.taken_at):
        raise unprocessable("INVALID_DATES", "The return must be after the check-out", "ពេលប្រគល់ត្រូវនៅក្រោយពេលចេញ")
    lines = await svc.charges(db, b, await svc.type_of(db, unit), out, r, unit, [x.model_dump() for x in payload.charges])
    b.charges = json_safe({"x": [{k: x[k] for k in ("charge_code", "description", "quantity", "unit_price", "amount")} for x in lines]})["x"]
    if lines:
        inv = await draft(db, company_id=b.company_id, property_id=b.property_id, tenant_id=b.tenant_id, agreement_id=None, currency=b.currency, due_date=date.today(), grace_days=0, lines=lines, kind="MIXED" if len(lines) > 1 else None,
                          period=(lines[0]["period_start"], lines[0]["period_end"]), notes=f"Booking {b.booking_no}", user_id=cu.id)
        await db.flush()
        b.invoice_id = inv.id
    b.status, b.row_version = "RETURNED", b.row_version + 1
    await us.set_status(db, cu, unit, "AVAILABLE", f"Returned, booking {b.booking_no}")
    if payload.condition == "DAMAGED":  # not to be rented out before someone has looked at it
        await us.set_status(db, cu, unit, "UNDER_MAINTENANCE", f"Damage reported at the return of {b.booking_no}")
    await audit(db, cu, "asset_booking.returned", "AssetBooking", b.id, new=payload.model_dump() | {"taken_at": r.taken_at, "proposed": b.charges})
    await db.commit()
    return ok({"id": str(b.id), "status": b.status, "charges": b.charges, "invoice_id": str(b.invoice_id) if b.invoice_id else None})
