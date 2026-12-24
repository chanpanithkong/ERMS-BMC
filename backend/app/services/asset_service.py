"""Vehicle and equipment rental (SRS module AST): availability by the minute, usage and late charges."""
import math
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, unprocessable
from app.models.asset import AssetBooking, AssetType, UsageReading
from app.models.base import as_utc, utc_now
from app.models.billing import TenantCredit
from app.models.org import Branch, Company
from app.models.property import Property
from app.models.unit import RentableUnit, UnitAttributeDefinition, UnitAttributeValue
from app.services.billing import money
from app.services.billing_service import minor_units
from app.services.messaging import raise_event
from app.services.unit_service import find_conflicts, not_available

ZERO = Decimal("0")
HOLDS = ("BOOKED", "CHECKED_OUT")
# FR-AST-001. A DATE attribute whose key ends in _expiry blocks bookings after that day (FR-AST-005).
ATTRIBUTES = [
    ("plate_no", "Plate number", "ស្លាកលេខ", "TEXT", None, False), ("serial_no", "VIN or serial number", "លេខតួ ឬលេខស៊េរី", "TEXT", None, True), ("model", "Make and model", "ម៉ាក និងម៉ូដែល", "TEXT", None, True),
    ("year", "Year", "ឆ្នាំ", "NUMBER", None, False), ("capacity", "Capacity", "សមត្ថភាព", "TEXT", None, False), ("insurance_expiry", "Insurance", "ធានារ៉ាប់រង", "DATE", None, False), ("registration_expiry", "Registration", "ការចុះបញ្ជី", "DATE", None, False),
]


async def type_of(db: AsyncSession, unit: RentableUnit) -> AssetType:
    t = (await db.execute(select(AssetType).where(AssetType.unit_type_id == unit.unit_type_id))).scalar_one_or_none()
    if t is None:
        raise unprocessable("NOT_AN_ASSET", "Choose a vehicle or equipment", "សូមជ្រើសរើសយានយន្ត ឬឧបករណ៍")
    return t


async def expiries(db: AsyncSession, unit_ids: Optional[List[uuid.UUID]] = None) -> List[Tuple[uuid.UUID, UnitAttributeDefinition, date]]:
    q = select(UnitAttributeValue.unit_id, UnitAttributeDefinition, UnitAttributeValue.value).join(UnitAttributeDefinition, UnitAttributeDefinition.id == UnitAttributeValue.definition_id).where(UnitAttributeDefinition.data_type == "DATE", UnitAttributeDefinition.key.like("%\\_expiry", escape="\\"))
    if unit_ids is not None:
        q = q.where(UnitAttributeValue.unit_id.in_(unit_ids))
    return [(u, d, date.fromisoformat(v)) for u, d, v in (await db.execute(q)).tuples().all()]


async def overlaps(db: AsyncSession, unit_id: uuid.UUID, start: datetime, end: datetime, buffer: int, exclude: Optional[uuid.UUID] = None) -> List[AssetBooking]:
    gap = timedelta(minutes=buffer)
    q = select(AssetBooking).where(AssetBooking.unit_id == unit_id, AssetBooking.status.in_(HOLDS), AssetBooking.start_at < end + gap)
    if exclude:
        q = q.where(AssetBooking.id != exclude)
    # One that is still out holds the asset until it comes back, also after its planned end.
    return [b for b in (await db.execute(q.order_by(AssetBooking.start_at))).scalars() if (max(as_utc(b.end_at), utc_now()) if b.status == "CHECKED_OUT" else as_utc(b.end_at)) + gap > start]


async def check_free(db: AsyncSession, unit: RentableUnit, start: datetime, end: datetime, exclude: Optional[uuid.UUID] = None) -> AssetType:
    """BR-AGR-002 for date and time. The caller holds the lock on the unit row."""
    t = await type_of(db, unit)
    if unit.status in ("UNAVAILABLE", "UNDER_MAINTENANCE", "RETIRED"):
        raise conflict("UNIT_NOT_AVAILABLE", f"{unit.code} is {unit.status}", f"{unit.code} មិនអាចជួលបានទេ", {"status": unit.status})
    last = end.astimezone().date()
    for _, d, day in await expiries(db, [unit.id]):
        if day < last:
            raise conflict("DOCUMENT_EXPIRED", f"{d.name_en} of {unit.code} ends on {day:%d/%m/%Y}", f"{d.name_km or d.name_en} នៃ {unit.code} ផុតកំណត់ថ្ងៃ {day:%d/%m/%Y}", {"attribute": d.key, "date": day.isoformat()})
    if taken := await overlaps(db, unit.id, start, end, t.buffer_minutes, exclude):
        b = taken[0]
        span = f"{as_utc(b.start_at).astimezone():%d/%m/%Y %H:%M} - {as_utc(b.end_at).astimezone():%d/%m/%Y %H:%M}"
        raise conflict("UNIT_NOT_AVAILABLE", f"{unit.code} is booked: {b.booking_no}, {span}, with {t.buffer_minutes} minutes between two rentals", f"{unit.code} ត្រូវបានកក់៖ {b.booking_no}, {span}", {"booking_no": b.booking_no})
    if held := await find_conflicts(db, unit, start.astimezone().date(), last, None):
        raise not_available(held)
    return t


def units_of(b: AssetBooking) -> int:
    """Started days or hours of the booked time."""
    seconds = (as_utc(b.end_at) - as_utc(b.start_at)).total_seconds()
    return max(1, math.ceil(seconds / (3600 if b.rate_period == "HOUR" else 86400)))


def booked_days(b: AssetBooking) -> int:
    return max(1, math.ceil((as_utc(b.end_at) - as_utc(b.start_at)).total_seconds() / 86400))


async def charges(db: AsyncSession, b: AssetBooking, t: AssetType, out: UsageReading, back: UsageReading, unit: RentableUnit, extra: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """BR-PRC-002, AT-AST-01: rent, usage above the limit, late return, and what staff add (damage, fuel)."""
    minor, n = await minor_units(db, b.currency), units_of(b)
    period = (as_utc(b.start_at).astimezone().date(), as_utc(b.end_at).astimezone().date())
    lines = [{"charge_code": "RENT", "description": f"{unit.code}, {n} {'hour' if b.rate_period == 'HOUR' else 'day'}{'s' if n > 1 else ''}", "quantity": n, "unit_price": b.rate, "amount": b.rate * n}]
    if b.daily_limit is not None and out.reading is not None and back.reading is not None:
        used, free = back.reading - out.reading, b.daily_limit * booked_days(b)
        over = max(used - free, ZERO)
        if over and b.overage_rate:
            what = "km" if t.meter_unit == "KMS" else "hours"
            lines.append({"charge_code": "USAGE", "description": f"{over.normalize():f} {what} above the included {free.normalize():f} {what}", "quantity": over, "unit_price": b.overage_rate, "amount": money(over * b.overage_rate, minor)})
    late = (as_utc(back.taken_at) - as_utc(b.end_at)).total_seconds() / 60
    if late > t.grace_minutes and b.late_rate:
        hours = math.ceil(late / 60)
        lines.append({"charge_code": "LATE_RETURN", "description": f"Returned {hours} hour{'s' if hours > 1 else ''} late", "quantity": hours, "unit_price": b.late_rate, "amount": b.late_rate * hours})
    lines += [{"charge_code": x["charge_code"], "description": x["description"], "quantity": 1, "unit_price": x["amount"], "amount": x["amount"]} for x in extra]
    return [{**x, "unit_id": unit.id, "period_start": period[0], "period_end": period[1]} for x in lines if Decimal(x["amount"]) > 0]


async def free_credit(db: AsyncSession, b: AssetBooking) -> Decimal:
    """Money of the tenant that is not yet promised to another asset that is out."""
    have = sum((c.remaining for c in (await db.execute(select(TenantCredit).where(TenantCredit.tenant_id == b.tenant_id, TenantCredit.property_id == b.property_id, TenantCredit.currency == b.currency, TenantCredit.remaining > 0).with_for_update())).scalars()), ZERO)
    used = sum((x.deposit for x in (await db.execute(select(AssetBooking).where(AssetBooking.tenant_id == b.tenant_id, AssetBooking.property_id == b.property_id, AssetBooking.currency == b.currency, AssetBooking.status == "CHECKED_OUT", AssetBooking.id != b.id))).scalars()), ZERO)
    return have - used


async def last_reading(db: AsyncSession, unit_id: uuid.UUID) -> Optional[Decimal]:
    return (await db.execute(select(UsageReading.reading).where(UsageReading.unit_id == unit_id, UsageReading.reading.is_not(None)).order_by(UsageReading.reading.desc()).limit(1))).scalar_one_or_none()


async def remind_documents(db: AsyncSession, today: Optional[date] = None) -> int:
    """FR-AST-005. Commits."""
    from app.models.messaging import NotificationRule
    from app.services.messaging import _step
    today = today or date.today()
    rule = (await db.execute(select(NotificationRule).where(NotificationRule.event == "ASSET_DOCUMENT", NotificationRule.is_active.is_(True)))).scalar_one_or_none()
    n = 0
    for uid, d, day in await expiries(db) if rule else []:
        step = _step(rule.offsets, day, today)
        unit = await db.get(RentableUnit, uid)
        if step is None or unit.status == "RETIRED":
            continue
        p = await db.get(Property, unit.property_id)
        n += await raise_event(db, "ASSET_DOCUMENT", f"{uid}:{d.key}:{day}:{step}", {"unit": unit.code, "title": (d.name_en, d.name_km), "date": f"{day:%d/%m/%Y}", "property": (p.name_en, p.name_km)}, prop=p, href=f"/units/{uid}", severity="WARNING")
    await db.commit()
    return n


async def place(db: AsyncSession, prop: Property) -> Tuple[Company, Branch]:
    return await db.get(Company, prop.company_id), await db.get(Branch, prop.branch_id)
