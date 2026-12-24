"""Meters, readings, prices, shared costs (FR-UTIL-001..015, PG-18, PG-19)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from pydantic import Field, model_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.finance_common import Amount, Currency3, Money, Reason, in_scope, nothing_pending, pending_request, request_view, scoped, usernames
from app.api.v1.agreements import scoped_agreement
from app.api.v1.properties import scoped_property
from app.api.v1.units import read_table, scoped_unit
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.models.agreement import AgreementUnit, RentalAgreement
from app.models.billing import Invoice
from app.models.document import Attachment
from app.models.expense import Expense
from app.models.property import Property
from app.models.unit import RentableUnit
from app.models.utility import MeterReading, SharedCostAllocation, SharedCostPool, UtilityArrangement, UtilityBillLine, UtilityMeter, UtilityRate, UtilityType
from app.schemas.common import Code, StrictModel, ok
from app.services import unit_service as us
from app.services import utility_calc as calc
from app.services import utility_service as uts
from app.services.approval_service import create_request
from app.services.charges import CHARGES
from app.services.common import apply_changes, audit, check_version, like, paginate, row
from app.services.document_service import store_generated
from app.services.file_check import check_type, scan
from app.services.idempotency import Once, once

router = APIRouter(tags=["Utilities"])
Reading = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=3)]
Price = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=4)]
view, create, change = (require_permission("utilities", x) for x in ("view", "create", "update"))


# ------------------------------------------------------------------------------- types
class TypeBody(StrictModel):
    code: Code
    name_en: str = Field(..., min_length=2, max_length=100)
    name_km: Optional[str] = Field(default=None, max_length=100)
    unit_of_measure: str = Field(..., min_length=1, max_length=15)
    billing_method: Literal["METERED", "FIXED", "SHARED"]
    charge_code: str = "SHARED_COST"
    is_active: bool = True

    @model_validator(mode="after")
    def known(self):
        if self.charge_code not in CHARGES or CHARGES[self.charge_code][2] not in ("UTILITY", "SERVICE"):
            raise ValueError("Choose a utility or service charge")
        return self


@router.get("/utilities/types")
async def list_types(cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    return ok([row(t) for t in (await db.execute(select(UtilityType).order_by(UtilityType.code))).scalars()])


@router.post("/utilities/types", status_code=201)
async def create_type(payload: TypeBody, cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(UtilityType.id).where(UtilityType.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", "This code exists already", "លេខកូដនេះមានរួចហើយ")
    t = UtilityType(id=uuid.uuid4(), **payload.model_dump(), created_by=cu.id)
    db.add(t)
    await audit(db, cu, "utility_type.created", "UtilityType", t.id, new=payload.model_dump())
    await db.commit()
    return ok(row(t))


# ------------------------------------------------------------------------------- meters
class MeterBody(StrictModel):
    property_id: uuid.UUID
    unit_id: Optional[uuid.UUID] = None
    area: Optional[str] = Field(default=None, max_length=100)
    utility_type_id: uuid.UUID
    meter_no: str = Field(..., min_length=1, max_length=40)
    multiplier: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=4)] = Decimal("1")
    max_value: Optional[Reading] = None
    installed_on: date
    opening_reading: Reading

    @model_validator(mode="after")
    def somewhere(self):
        if self.unit_id is None and not (self.area or "").strip():
            raise ValueError("Choose a unit or name the common area")
        return self


class MeterEdit(StrictModel):
    area: Optional[str] = Field(default=None, max_length=100)
    max_value: Optional[Reading] = None
    status: Optional[Literal["REMOVED"]] = None


async def scoped_meter(db: AsyncSession, cu: CurrentUser, meter_id: uuid.UUID, lock: bool = False) -> UtilityMeter:
    return await scoped(db, cu, UtilityMeter, meter_id, "Meter", lock)


async def _type(db: AsyncSession, type_id: uuid.UUID) -> UtilityType:
    t = await db.get(UtilityType, type_id)
    if t is None or not t.is_active:
        raise not_found("Utility")
    return t


async def _meter_rows(db: AsyncSession, meters: List[UtilityMeter]) -> List[Dict[str, Any]]:
    types = {t.id: t for t in (await db.execute(select(UtilityType))).scalars()}
    units = dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.id.in_([m.unit_id for m in meters if m.unit_id])))).tuples().all())
    props = dict((await db.execute(select(Property.id, Property.code).where(Property.id.in_([m.property_id for m in meters])))).tuples().all())
    out = []
    for m in meters:
        last, t = await uts.last_reading(db, m.id), types[m.utility_type_id]
        out.append({**row(m), "unit_code": units.get(m.unit_id), "property_code": props.get(m.property_id), "utility": t.code, "utility_en": t.name_en, "utility_km": t.name_km, "unit_of_measure": t.unit_of_measure,
                    "last_value": str(last.value) if last else None, "last_date": last.reading_date.isoformat() if last else None, "last_id": str(last.id) if last else None, "last_consumption": str(last.consumption) if last else None})
    return out


@router.get("/utilities/meters")
async def list_meters(q: Optional[str] = None, property_id: Optional[uuid.UUID] = None, unit_id: Optional[uuid.UUID] = None, utility_type_id: Optional[uuid.UUID] = None, status: Optional[str] = None, unread_since: Optional[date] = None,
                      page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    """unread_since: only meters without a valid reading since that day, the list for the round."""
    stmt = select(UtilityMeter).outerjoin(RentableUnit, RentableUnit.id == UtilityMeter.unit_id).where(in_scope(cu, UtilityMeter.property_id))
    if q:
        stmt = stmt.where(or_(*(c.ilike(like(q), escape="\\") for c in (UtilityMeter.meter_no, UtilityMeter.area, RentableUnit.code))))
    for column, value in ((UtilityMeter.property_id, property_id), (UtilityMeter.unit_id, unit_id), (UtilityMeter.utility_type_id, utility_type_id), (UtilityMeter.status, status)):
        if value:
            stmt = stmt.where(column == value)
    if unread_since:
        stmt = stmt.where(UtilityMeter.id.notin_(select(MeterReading.meter_id).where(MeterReading.status == "VALID", MeterReading.reading_date >= unread_since)))
    rows, total, page, page_size = await paginate(db, stmt.order_by(RentableUnit.code, UtilityMeter.meter_no, UtilityMeter.id), page, page_size)
    return ok(await _meter_rows(db, rows), page=page, page_size=page_size, total=total)


@router.post("/utilities/meters", status_code=201)
async def create_meter(payload: MeterBody, cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    prop, t = await scoped_property(db, cu, payload.property_id), await _type(db, payload.utility_type_id)
    if t.billing_method != "METERED":
        raise unprocessable("NOT_METERED", "This utility is not billed by meter", "សេវានេះមិនគិតតាមកុងទ័រទេ")
    if payload.unit_id and (await scoped_unit(db, cu, payload.unit_id)).property_id != prop.id:
        raise unprocessable("INVALID_UNIT", "Choose units of this property", "សូមជ្រើសរើសបន្ទប់របស់អចលនទ្រព្យនេះ")
    if (await db.execute(select(UtilityMeter.id).where(UtilityMeter.property_id == prop.id, UtilityMeter.utility_type_id == t.id, UtilityMeter.meter_no == payload.meter_no, UtilityMeter.status == "ACTIVE"))).first():
        raise conflict("DUPLICATE_METER", "This meter number is already in use at the property", "លេខកុងទ័រនេះកំពុងប្រើនៅអចលនទ្រព្យនេះ")
    m = UtilityMeter(id=uuid.uuid4(), **payload.model_dump(exclude={"opening_reading"}), status="ACTIVE", created_by=cu.id)
    db.add(m)
    await db.flush()
    await uts.record(db, cu, m, payload.opening_reading, payload.installed_on, kind="OPENING")
    await audit(db, cu, "meter.created", "UtilityMeter", m.id, new={"meter_no": m.meter_no, "unit_id": m.unit_id, "opening": payload.opening_reading})
    await db.commit()
    return ok((await _meter_rows(db, [m]))[0])


@router.get("/utilities/meters/{meter_id}")
async def get_meter(meter_id: uuid.UUID, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    m = await scoped_meter(db, cu, meter_id)
    readings = (await db.execute(select(MeterReading).where(MeterReading.meter_id == m.id).order_by(MeterReading.reading_date.desc(), MeterReading.created_at.desc()).limit(200))).scalars().all()
    return ok({**(await _meter_rows(db, [m]))[0], "readings": await _reading_rows(db, cu, readings)})


@router.patch("/utilities/meters/{meter_id}")
async def update_meter(meter_id: uuid.UUID, payload: MeterEdit, request: Request, cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    m = await scoped_meter(db, cu, meter_id, lock=True)
    check_version(request, m)
    values = payload.model_dump(exclude_unset=True)
    if values.get("status"):
        if m.status != "ACTIVE":
            raise conflict("METER_NOT_ACTIVE", "This meter is no longer in use", "កុងទ័រនេះមិនប្រើទៀតទេ")
        m.removed_on = date.today()
    old, new = apply_changes(m, values)
    await audit(db, cu, "meter.updated", "UtilityMeter", m.id, old=old, new=new)
    await db.commit()
    return ok(row(m))


class ReplaceBody(StrictModel):
    closing_reading: Reading
    replaced_on: date
    meter_no: str = Field(..., min_length=1, max_length=40)
    opening_reading: Reading = Decimal("0")
    multiplier: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=4)] = Decimal("1")
    max_value: Optional[Reading] = None
    reason: Reason


@router.post("/utilities/meters/{meter_id}/replace", status_code=201)
async def replace_meter(meter_id: uuid.UUID, payload: ReplaceBody, o: Once = Depends(once), cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    old = await scoped_meter(db, cu, meter_id, lock=True)
    new = await uts.replace_meter(db, cu, old, closing=payload.closing_reading, day=payload.replaced_on, meter_no=payload.meter_no, opening=payload.opening_reading, multiplier=payload.multiplier, max_value=payload.max_value, reason=payload.reason)
    return await o.finish(ok({"id": str(new.id), "meter_no": new.meter_no}))


# ------------------------------------------------------------------------------- readings
class ReadingIn(StrictModel):
    meter_id: uuid.UUID
    value: Reading
    reading_date: date
    kind: Literal["REGULAR", "ROLLOVER"] = "REGULAR"
    reason: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def explained(self):
        if self.kind == "ROLLOVER" and len((self.reason or "").strip()) < 3:
            raise ValueError("Explain the rollover")
        return self


class ReadingsBody(StrictModel):
    readings: List[ReadingIn] = Field(..., min_length=1, max_length=500)


async def _reading_rows(db: AsyncSession, cu: CurrentUser, rows: List[MeterReading]) -> List[Dict[str, Any]]:
    users = await usernames(db)
    meters = {m.id: m for m in (await db.execute(select(UtilityMeter).where(UtilityMeter.id.in_([r.meter_id for r in rows])))).scalars()}
    types = {t.id: t for t in (await db.execute(select(UtilityType))).scalars()}
    units = dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.id.in_([r.unit_id for r in rows if r.unit_id])))).tuples().all())
    numbers = dict((await db.execute(select(RentalAgreement.id, RentalAgreement.agreement_no).where(RentalAgreement.id.in_([r.agreement_id for r in rows if r.agreement_id])))).tuples().all())
    bills = {b: (i, n) for b, i, n in (await db.execute(select(UtilityBillLine.id, Invoice.id, Invoice.invoice_no).join(Invoice, Invoice.id == UtilityBillLine.invoice_id).where(UtilityBillLine.id.in_([r.bill_line_id for r in rows if r.bill_line_id])))).all()}
    out = []
    for r in rows:
        m = meters[r.meter_id]
        t, bill = types[m.utility_type_id], bills.get(r.bill_line_id)
        out.append({**row(r), "meter_no": m.meter_no, "area": m.area, "utility": t.code, "utility_en": t.name_en, "utility_km": t.name_km, "unit_of_measure": t.unit_of_measure, "unit_code": units.get(r.unit_id), "agreement_no": numbers.get(r.agreement_id), "reader": users.get(r.created_by, "system"),
                    "invoice_id": str(bill[0]) if bill else None, "invoice_no": bill[1] if bill else None, "pending_request": request_view(cu, await pending_request(db, "MeterReading", r.id)) if r.status in ("PENDING", "VALID") else None})
    return out


@router.get("/meter-readings")
async def list_readings(property_id: Optional[uuid.UUID] = None, meter_id: Optional[uuid.UUID] = None, unit_id: Optional[uuid.UUID] = None, status: Optional[str] = None, to_review: bool = False, date_from: Optional[date] = None, date_to: Optional[date] = None,
                        page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    stmt = select(MeterReading).where(in_scope(cu, MeterReading.property_id))
    for column, value in ((MeterReading.property_id, property_id), (MeterReading.meter_id, meter_id), (MeterReading.unit_id, unit_id), (MeterReading.status, status)):
        if value:
            stmt = stmt.where(column == value)
    if to_review:
        stmt = stmt.where(or_(MeterReading.status == "PENDING", (MeterReading.status == "VALID") & MeterReading.reviewed.is_(False)))
    if date_from:
        stmt = stmt.where(MeterReading.reading_date >= date_from)
    if date_to:
        stmt = stmt.where(MeterReading.reading_date <= date_to)
    rows, total, page, page_size = await paginate(db, stmt.order_by(MeterReading.reading_date.desc(), MeterReading.created_at.desc(), MeterReading.id), page, page_size)
    return ok(await _reading_rows(db, cu, rows), page=page, page_size=page_size, total=total)


@router.post("/meter-readings", status_code=201)
async def record_readings(payload: ReadingsBody, o: Once = Depends(once), cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    """A round: all readings are saved, or none."""
    if again := await o.start():
        return again
    out = []
    for x in sorted(payload.readings, key=lambda x: (x.reading_date, str(x.meter_id))):
        m = await scoped_meter(db, cu, x.meter_id, lock=True)
        if x.kind == "ROLLOVER" and m.max_value is None:
            raise unprocessable("MAXIMUM_MISSING", "Enter the highest number this meter can show first", "សូមបញ្ចូលលេខអតិបរមារបស់កុងទ័រជាមុនសិន")
        try:
            r = await uts.record(db, cu, m, x.value, x.reading_date, kind=x.kind, reason=x.reason)
        except AppException as exc:
            exc.details = {**(exc.details or {}), "meter_id": str(m.id), "meter_no": m.meter_no}
            raise
        out.append({"id": str(r.id), "meter_id": str(m.id), "meter_no": m.meter_no, "consumption": calc.plain(r.consumption), "flags": r.flags, "status": r.status})
    return await o.finish(ok({"readings": out}))


class EstimateBody(StrictModel):
    meter_id: uuid.UUID
    reading_date: date
    reason: Reason


@router.post("/meter-readings/estimate", status_code=201)
async def estimate_reading(payload: EstimateBody, o: Once = Depends(once), cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    r = await uts.estimate(db, cu, await scoped_meter(db, cu, payload.meter_id, lock=True), payload.reading_date, payload.reason)
    return await o.finish(ok({"id": str(r.id), "value": calc.plain(r.value), "consumption": calc.plain(r.consumption), "status": r.status}))


class CorrectBody(StrictModel):
    value: Reading
    reason: Reason


@router.post("/meter-readings/{reading_id}/correct", status_code=201)
async def correct_reading(reading_id: uuid.UUID, payload: CorrectBody, o: Once = Depends(once), cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    """Changes nothing yet: someone else approves, then a new version replaces the reading and a billed amount is settled by credit note or invoice."""
    if again := await o.start():
        return again
    r = await scoped(db, cu, MeterReading, reading_id, "Reading", lock=True)
    await nothing_pending(db, "MeterReading", r.id)
    req = await uts.ask_correction(db, cu, await scoped_meter(db, cu, r.meter_id), r, payload.value, payload.reason)
    return await o.finish(ok({"id": str(r.id), "request_id": str(req.id)}))


@router.post("/meter-readings/{reading_id}/review")
async def review_reading(reading_id: uuid.UUID, payload: CorrectBody, cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    """The unusual value was checked and is right. The value is sent again, so nobody confirms a number they did not look at."""
    r = await scoped(db, cu, MeterReading, reading_id, "Reading", lock=True)
    if r.reviewed or r.status != "VALID":
        raise conflict("INVALID_STATE_TRANSITION", "This reading does not need a review", "ការអាននេះមិនត្រូវការពិនិត្យទេ")
    if payload.value != r.value:
        raise unprocessable("VALUE_DIFFERS", f"The reading is {calc.plain(r.value)}. Ask for a correction if that is wrong.", "តម្លៃមិនដូចគ្នា។ សូមស្នើសុំកែតម្រូវ")
    r.reviewed = True
    await audit(db, cu, "reading.reviewed", "MeterReading", r.id, new={"value": r.value, "flags": r.flags}, reason=payload.reason)
    await db.commit()
    return ok({"id": str(r.id), "reviewed": True})


@router.post("/meter-readings/{reading_id}/photo")
async def reading_photo(reading_id: uuid.UUID, file: UploadFile = File(...), cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    from app.services.common import get_system_settings
    r = await scoped(db, cu, MeterReading, reading_id, "Reading", lock=True)
    limit = (await get_system_settings(db)).max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise unprocessable("FILE_TOO_LARGE", "The file is too large")
    kind = check_type(file.filename or "photo.jpg", data)
    if not kind.startswith("image/"):
        raise unprocessable("INVALID_FILE", "Take a photo or choose a picture", "សូមជ្រើសរើសរូបភាព")
    await scan(data)
    m = await db.get(UtilityMeter, r.meter_id)
    entity = ("UNIT", m.unit_id) if m.unit_id else ("PROPERTY", m.property_id)
    a: Attachment = await store_generated(db, cu, entity_type=entity[0], entity_id=entity[1], category="UTILITY", title=f"Meter {m.meter_no} {r.reading_date:%d/%m/%Y}", file_name=file.filename or "photo.jpg", data=data)
    r.photo_id = a.id
    await audit(db, cu, "reading.photo_added", "MeterReading", r.id, new={"attachment_id": a.id})
    await db.commit()
    return ok({"id": str(r.id), "photo_id": str(a.id)})


IMPORT = ("property_code", "meter_no", "reading_date", "value")


@router.get("/meter-readings/import-template")
async def import_template(property_id: uuid.UUID, cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    prop = await scoped_property(db, cu, property_id)
    rows = (await db.execute(select(UtilityMeter.meter_no).where(UtilityMeter.property_id == prop.id, UtilityMeter.status == "ACTIVE").order_by(UtilityMeter.meter_no))).scalars()
    body = "\r\n".join([",".join(IMPORT), *(f"{prop.code},{n},{date.today():%Y-%m-%d}," for n in rows)]) + "\r\n"
    return Response("\ufeff" + body, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="readings-{prop.code}.csv"'})


@router.post("/meter-readings/import")
async def import_readings(commit: bool = Form(False), file: UploadFile = File(...), cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    """FR-UTIL-013. Without commit: a check of every row. With commit: all rows or none."""
    rows = await read_table(db, file, IMPORT, IMPORT)
    await us.lock_units(db, [])  # opens the transaction, so the savepoints below never commit by themselves on SQLite
    meters = {(code, m.meter_no): m for m, code in (await db.execute(select(UtilityMeter, Property.code).join(Property, Property.id == UtilityMeter.property_id).where(cu.property_filter(), UtilityMeter.status == "ACTIVE").with_for_update(of=UtilityMeter))).all()}
    from pydantic import ValidationError
    out, bad = [], 0
    for n, r in enumerate(rows, start=2):
        errors, m = [], meters.get((r.get("property_code", "").upper(), r.get("meter_no", "")))
        done = None
        if m is None:
            errors.append("Unknown meter")
        else:
            try:
                x = ReadingIn(meter_id=m.id, value=r.get("value"), reading_date=(r.get("reading_date") or "")[:10])
                async with db.begin_nested():
                    done = await uts.record(db, cu, m, x.value, x.reading_date, source="IMPORT")
            except ValidationError as exc:
                errors += [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
            except AppException as exc:
                errors.append(exc.message)
        bad += bool(errors)
        out.append({"row": n, **{k: r.get(k) for k in IMPORT}, "consumption": calc.plain(done.consumption) if done else None, "flags": done.flags if done else [], "errors": errors})
    if commit and not bad:
        await audit(db, cu, "reading.imported", "MeterReading", None, new={"file": file.filename, "readings": len(out)})
        await db.commit()
    else:
        await db.rollback()
    return ok({"rows": out, "valid": len(out) - bad, "invalid": bad, "imported": len(out) if commit and not bad else 0})


# ------------------------------------------------------------------------------- prices
class Tier(StrictModel):
    upto: Optional[Reading] = None
    price: Price


class RateBody(StrictModel):
    company_id: uuid.UUID
    property_id: Optional[uuid.UUID] = None
    utility_type_id: uuid.UUID
    method: Literal["FLAT", "TIERED", "FIXED"]
    currency: Currency3
    price: Price = Decimal("0")
    tiers: List[Tier] = Field(default_factory=list, max_length=20)
    minimum_charge: Money = Decimal("0.00")
    effective_from: date
    effective_to: Optional[date] = None
    source_reference: str = Field(..., min_length=3, max_length=300)

    @model_validator(mode="after")
    def complete(self):
        if self.method == "TIERED" and not calc.check_tiers([t.model_dump() for t in self.tiers]):
            raise ValueError("The steps must rise, and the last one must be open")
        if self.method != "TIERED" and self.price <= 0:
            raise ValueError("Enter the price")
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("The end is before the start")
        return self


@router.get("/utility-rates")
async def list_rates(cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    companies = select(Property.company_id).where(cu.property_filter())
    rows = (await db.execute(select(UtilityRate).where(UtilityRate.company_id.in_(companies), or_(UtilityRate.property_id.is_(None), in_scope(cu, UtilityRate.property_id))).order_by(UtilityRate.effective_from.desc(), UtilityRate.created_at.desc()))).scalars().all()
    types, props = {t.id: t for t in (await db.execute(select(UtilityType))).scalars()}, dict((await db.execute(select(Property.id, Property.code))).tuples().all())
    return ok([{**row(r), "utility": types[r.utility_type_id].code, "utility_en": types[r.utility_type_id].name_en, "utility_km": types[r.utility_type_id].name_km, "unit_of_measure": types[r.utility_type_id].unit_of_measure, "property_code": props.get(r.property_id),
                "pending_request": request_view(cu, await pending_request(db, "UtilityRate", r.id)) if r.status == "PENDING" else None} for r in rows])


@router.post("/utility-rates", status_code=201)
async def create_rate(payload: RateBody, o: Once = Depends(once), cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    """FR-UTIL-007: in force only after someone else approved it."""
    if again := await o.start():
        return again
    t = await _type(db, payload.utility_type_id)
    if payload.property_id:
        if (await scoped_property(db, cu, payload.property_id)).company_id != payload.company_id:
            raise not_found("Property")
    elif payload.company_id not in cu.scopes["COMPANY"]:
        raise not_found("Company")
    r = UtilityRate(id=uuid.uuid4(), **{**payload.model_dump(exclude={"tiers"}), "tiers": [{"upto": calc.plain(x.upto) if x.upto is not None else None, "price": str(x.price)} for x in payload.tiers]}, status="PENDING", created_by=cu.id)
    db.add(r)
    await db.flush()
    await create_request(db, cu, request_type="UTILITY_RATE", title=f"{t.name_en} price from {r.effective_from:%d/%m/%Y}", entity_type="UtilityRate", entity_id=r.id, approver_roles=["GM", "OWNER"], reason=r.source_reference, property_id=r.property_id)
    await audit(db, cu, "utility_rate.proposed", "UtilityRate", r.id, new=payload.model_dump())
    return await o.finish(ok({"id": str(r.id), "status": r.status}))


class CalcBody(StrictModel):
    rate_id: uuid.UUID
    consumption: Reading


@router.post("/utility-rates/calculate")
async def calculate(payload: CalcBody, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    r = await db.get(UtilityRate, payload.rate_id)
    if r is None or not (await db.execute(select(Property.id).where(Property.company_id == r.company_id, cu.property_filter()).limit(1))).first():
        raise not_found("Price")
    from app.services.billing_service import minor_units
    amount, text = calc.charge(r.method, r.price, r.tiers, r.minimum_charge, payload.consumption, await minor_units(db, r.currency))
    return ok({"amount": str(amount), "currency": r.currency, "calculation": text})


# ------------------------------------------------------------------------------- what an agreement says
class ArrangementBody(StrictModel):
    unit_id: uuid.UUID
    utility_type_id: uuid.UUID
    arrangement: Literal["METERED", "FIXED", "INCLUDED"]


@router.get("/agreements/{agreement_id}/utilities")
async def agreement_utilities(agreement_id: uuid.UUID, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id)
    fixed = {(x.unit_id, x.utility_type_id): x.arrangement for x in (await db.execute(select(UtilityArrangement).where(UtilityArrangement.agreement_id == a.id))).scalars()}
    units = (await db.execute(select(RentableUnit).join(AgreementUnit, AgreementUnit.unit_id == RentableUnit.id).where(AgreementUnit.agreement_id == a.id).order_by(RentableUnit.code))).scalars().all()
    types = (await db.execute(select(UtilityType).where(UtilityType.is_active.is_(True), UtilityType.billing_method != "SHARED").order_by(UtilityType.code))).scalars().all()
    bills = (await db.execute(select(UtilityBillLine, Invoice.invoice_no, Invoice.currency).join(Invoice, Invoice.id == UtilityBillLine.invoice_id).where(UtilityBillLine.agreement_id == a.id, Invoice.status != "CANCELLED").order_by(UtilityBillLine.period_end.desc()).limit(100))).all()
    names, codes = {t.id: t for t in types}, {u.id: u.code for u in units}
    return ok({"arrangements": [{"unit_id": str(u.id), "unit_code": u.code, "utility_type_id": str(t.id), "utility_en": t.name_en, "utility_km": t.name_km, "arrangement": fixed.get((u.id, t.id), "METERED" if t.billing_method == "METERED" else "NONE")} for u in units for t in types],
               "bills": [{**row(b), "invoice_no": n, "currency": c, "unit_code": codes.get(b.unit_id), "utility_en": names[b.utility_type_id].name_en if b.utility_type_id in names else None, "utility_km": names[b.utility_type_id].name_km if b.utility_type_id in names else None} for b, n, c in bills]})


@router.put("/agreements/{agreement_id}/utilities")
async def set_arrangement(agreement_id: uuid.UUID, payload: ArrangementBody, cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    t = await _type(db, payload.utility_type_id)
    if not (await db.execute(select(AgreementUnit.id).where(AgreementUnit.agreement_id == a.id, AgreementUnit.unit_id == payload.unit_id))).first():
        raise unprocessable("INVALID_UNIT", "Choose a unit of this agreement", "សូមជ្រើសរើសបន្ទប់របស់កិច្ចសន្យានេះ")
    x = (await db.execute(select(UtilityArrangement).where(UtilityArrangement.agreement_id == a.id, UtilityArrangement.unit_id == payload.unit_id, UtilityArrangement.utility_type_id == t.id))).scalar_one_or_none()
    old = x.arrangement if x else "METERED"
    if payload.arrangement == "METERED":
        if x:
            await db.delete(x)
    elif x:
        x.arrangement = payload.arrangement
    else:
        db.add(UtilityArrangement(agreement_id=a.id, unit_id=payload.unit_id, utility_type_id=t.id, arrangement=payload.arrangement, created_by=cu.id))
    await audit(db, cu, "agreement.utility_changed", "RentalAgreement", a.id, old={t.code: old}, new={t.code: payload.arrangement})
    await db.commit()
    return ok({"arrangement": payload.arrangement})


# ------------------------------------------------------------------------------- shared costs
class PoolBody(StrictModel):
    property_id: uuid.UUID
    utility_type_id: uuid.UUID
    description: str = Field(..., min_length=3, max_length=200)
    period_start: date
    period_end: date
    amount: Amount
    currency: Currency3
    basis: Literal["UNIT_COUNT", "OCCUPANCY", "AREA", "CONSUMPTION", "WEIGHTS"]
    weights: Optional[Dict[uuid.UUID, Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=6)]]] = None
    method_note: Optional[str] = Field(default=None, max_length=500)
    unit_ids: Optional[List[uuid.UUID]] = Field(default=None, min_length=1, max_length=1000)
    vacant_policy: Literal["LANDLORD", "REDISTRIBUTE"] = "LANDLORD"
    supplier_reference: Optional[str] = Field(default=None, max_length=120)
    expense_id: Optional[uuid.UUID] = None

    @model_validator(mode="after")
    def complete(self):
        if self.period_end < self.period_start:
            raise ValueError("The end is before the start")
        if self.basis == "WEIGHTS" and (not self.weights or not (self.method_note or "").strip()):
            raise ValueError("Enter the weights and explain the formula")
        return self


@router.get("/shared-costs")
async def list_pools(property_id: Optional[uuid.UUID] = None, status: Optional[str] = None, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    stmt = select(SharedCostPool).where(in_scope(cu, SharedCostPool.property_id)).order_by(SharedCostPool.period_end.desc(), SharedCostPool.created_at.desc())
    for column, value in ((SharedCostPool.property_id, property_id), (SharedCostPool.status, status)):
        if value:
            stmt = stmt.where(column == value)
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    props, types = dict((await db.execute(select(Property.id, Property.code))).tuples().all()), {t.id: t for t in (await db.execute(select(UtilityType))).scalars()}
    return ok([{**row(p), "property_code": props.get(p.property_id), "utility_en": types[p.utility_type_id].name_en, "utility_km": types[p.utility_type_id].name_km, "pending_request": request_view(cu, await pending_request(db, "SharedCostPool", p.id)) if p.status == "PENDING" else None} for p in rows], page=page, page_size=page_size, total=total)


@router.post("/shared-costs", status_code=201)
async def create_pool(payload: PoolBody, o: Once = Depends(once), cu: CurrentUser = Depends(create), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    prop, t = await scoped_property(db, cu, payload.property_id), await _type(db, payload.utility_type_id)
    allowed = set((await db.execute(select(RentableUnit.id).where(RentableUnit.property_id == prop.id))).scalars())
    if set(payload.unit_ids or []) - allowed or set(payload.weights or {}) - allowed:
        raise unprocessable("INVALID_UNIT", "Choose units of this property", "សូមជ្រើសរើសបន្ទប់របស់អចលនទ្រព្យនេះ")
    if payload.expense_id:
        e = await db.get(Expense, payload.expense_id)
        if e is None or e.property_id != prop.id or e.status in ("REJECTED", "CANCELLED", "PENDING") or e.total != payload.amount or e.currency != payload.currency:
            raise unprocessable("INVALID_EXPENSE", "The expense must belong to the property, be approved and have the same amount", "ចំណាយត្រូវតែជារបស់អចលនទ្រព្យនេះ បានអនុម័ត និងមានចំនួនដូចគ្នា")
        if (await db.execute(select(SharedCostPool.id).where(SharedCostPool.expense_id == e.id, SharedCostPool.status != "CANCELLED"))).first():
            raise conflict("ALREADY_ALLOCATED", "This expense is already divided", "ចំណាយនេះបានបែងចែករួចហើយ")
    p = SharedCostPool(id=uuid.uuid4(), company_id=prop.company_id, **{**payload.model_dump(), "weights": {str(k): str(v) for k, v in payload.weights.items()} if payload.weights else None, "unit_ids": [str(x) for x in payload.unit_ids] if payload.unit_ids else None}, status="DRAFT", created_by=cu.id)
    db.add(p)
    await db.flush()
    await audit(db, cu, "sharedcost.created", "SharedCostPool", p.id, new={"description": p.description, "amount": p.amount, "basis": p.basis, "utility": t.code})
    return await o.finish(ok({"id": str(p.id), "status": p.status}))


@router.get("/shared-costs/{pool_id}")
async def get_pool(pool_id: uuid.UUID, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    """The saved shares, or a preview while nobody has approved them."""
    p = await scoped(db, cu, SharedCostPool, pool_id, "Shared cost")
    out = {**row(p), "preview": p.status in ("DRAFT", "PENDING"), "problem": None, "shares": []}
    if out["preview"]:
        try:
            out["shares"] = [{k: str(v) if v is not None else None for k, v in x.items()} for x in await uts.shares_of(db, p)]
        except AppException as exc:
            out["problem"] = exc.message
    else:
        q = (select(SharedCostAllocation, RentableUnit.code, RentalAgreement.agreement_no, Invoice.invoice_no).join(RentableUnit, RentableUnit.id == SharedCostAllocation.unit_id).outerjoin(RentalAgreement, RentalAgreement.id == SharedCostAllocation.agreement_id)
             .outerjoin(UtilityBillLine, UtilityBillLine.id == SharedCostAllocation.bill_line_id).outerjoin(Invoice, Invoice.id == UtilityBillLine.invoice_id).where(SharedCostAllocation.pool_id == p.id).order_by(RentableUnit.code))
        out["shares"] = [{**row(s), "unit_code": code, "agreement_no": no, "invoice_no": inv} for s, code, no, inv in (await db.execute(q)).all()]
    return ok(out)


@router.post("/shared-costs/{pool_id}/allocate")
async def allocate_pool(pool_id: uuid.UUID, o: Once = Depends(once), cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    p = await scoped(db, cu, SharedCostPool, pool_id, "Shared cost", lock=True)
    if p.status != "DRAFT":
        raise conflict("INVALID_STATE_TRANSITION", "This cost was already sent for approval", "ចំណាយនេះបានដាក់ស្នើរួចហើយ")
    rows = await uts.shares_of(db, p)
    p.status = "PENDING"
    p.row_version += 1
    await create_request(db, cu, request_type="SHARED_COST", title=f"Divide {p.description}: {p.amount} {p.currency}", entity_type="SharedCostPool", entity_id=p.id, approver_roles=["PROPMGR", "GM", "OWNER"], reason=f"{p.basis}, {len(rows)} shares", property_id=p.property_id)
    return await o.finish(ok({"id": str(p.id), "status": p.status, "shares": [{"unit_code": x["unit_code"], "agreement_no": x["agreement_no"], "weight": str(x["weight"]), "amount": str(x["amount"])} for x in rows]}))


@router.post("/shared-costs/{pool_id}/cancel")
async def cancel_pool(pool_id: uuid.UUID, cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    p = await scoped(db, cu, SharedCostPool, pool_id, "Shared cost", lock=True)
    if p.status != "DRAFT":
        raise conflict("INVALID_STATE_TRANSITION", "Only a draft can be cancelled", "អាចលុបចោលបានតែសេចក្តីព្រាង")
    p.status = "CANCELLED"
    p.row_version += 1
    await audit(db, cu, "sharedcost.cancelled", "SharedCostPool", p.id, new={"description": p.description})
    await db.commit()
    return ok({"id": str(p.id), "status": p.status})
