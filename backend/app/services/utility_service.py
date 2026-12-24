"""Meters, readings, rates, shared costs and their way onto invoices (SRS 6.10, section 12)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, not_found, unprocessable
from app.models.agreement import AgreementUnit, RentalAgreement
from app.models.auth import ApprovalRequest
from app.models.billing import Invoice, InvoiceLine
from app.models.expense import ExpenseCategory
from app.models.inspection import Inspection, OpeningReading
from app.models.lease_end import MoveOut
from app.models.property import Property
from app.models.unit import RentableUnit
from app.models.utility import MeterReading, SharedCostAllocation, SharedCostPool, UtilityArrangement, UtilityBillLine, UtilityMeter, UtilityRate, UtilityType
from app.services import billing_service as bs
from app.services import utility_calc as calc
from app.services.approval_service import create_request, on_decision
from app.services.common import audit
from app.services.options import option

ZERO = Decimal("0")
DAY = timedelta(days=1)
LIVE = ("ACTIVE", "RENEWED", "TERMINATED", "EXPIRED")


# ------------------------------------------------------------------------------- who uses a unit
async def occupancies(db: AsyncSession, unit_ids: Iterable[uuid.UUID], start: date, end: date) -> Dict[uuid.UUID, List[Tuple[RentalAgreement, date, date]]]:
    """The agreements of each unit with the days they used it inside start..end. A tenant who stays on after the end counts until the move-out."""
    q = (select(AgreementUnit, RentalAgreement, MoveOut.moved_out_on).join(RentalAgreement, RentalAgreement.id == AgreementUnit.agreement_id)
         .outerjoin(MoveOut, and_(MoveOut.agreement_id == AgreementUnit.agreement_id, MoveOut.unit_id == AgreementUnit.unit_id))
         .where(AgreementUnit.unit_id.in_(list(unit_ids)), RentalAgreement.status.in_(LIVE)).order_by(AgreementUnit.occupancy_start))
    out: Dict[uuid.UUID, List[Tuple[RentalAgreement, date, date]]] = {}
    for au, a, moved_out in (await db.execute(q)).all():
        since = au.moved_in_on or au.occupancy_start
        until = moved_out or (None if a.status == "ACTIVE" and au.moved_in_on else au.occupancy_end)
        s, e = max(since, start), min(until, end) if until else end
        if s <= e:
            out.setdefault(au.unit_id, []).append((a, s, e))
    return out


async def user_of(db: AsyncSession, unit_id: Optional[uuid.UUID], day: date) -> Optional[uuid.UUID]:
    """Who pays for a reading of that day: whoever held the unit; on a day of change the one who leaves."""
    if unit_id is None:
        return None
    rows = (await occupancies(db, [unit_id], day - DAY, day)).get(unit_id, [])
    return rows[0][0].id if rows else None


# ------------------------------------------------------------------------------- readings
async def last_reading(db: AsyncSession, meter_id: uuid.UUID, before: Optional[MeterReading] = None) -> Optional[MeterReading]:
    q = select(MeterReading).where(MeterReading.meter_id == meter_id, MeterReading.status == "VALID")
    if before is not None:
        q = q.where(or_(MeterReading.reading_date < before.reading_date, and_(MeterReading.reading_date == before.reading_date, MeterReading.created_at < before.created_at)), MeterReading.id != before.id)
    return (await db.execute(q.order_by(MeterReading.reading_date.desc(), MeterReading.created_at.desc()).limit(1))).scalar_one_or_none()


async def average(db: AsyncSession, meter_id: uuid.UUID) -> Optional[Decimal]:
    n = int(await option(db, "reading_average_periods"))
    rows = (await db.execute(select(MeterReading.consumption).where(MeterReading.meter_id == meter_id, MeterReading.status == "VALID", MeterReading.kind.in_(("REGULAR", "ESTIMATE", "ROLLOVER"))).order_by(MeterReading.reading_date.desc()).limit(n))).scalars().all()
    return sum(rows, ZERO) / len(rows) if rows else None


async def record(db: AsyncSession, cu: Any, meter: UtilityMeter, value: Decimal, day: date, *, kind: str = "REGULAR", source: str = "MANUAL", photo_id: Optional[uuid.UUID] = None, reason: Optional[str] = None,
                 agreement_id: Any = "find") -> MeterReading:
    """FR-UTIL-003. The caller has locked the meter."""
    if meter.status != "ACTIVE" and kind != "CLOSING":
        raise conflict("METER_NOT_ACTIVE", "This meter is no longer in use", "កុងទ័រនេះមិនប្រើទៀតទេ")
    if day > date.today():
        raise unprocessable("INVALID_DATE", "The reading date is in the future", "កាលបរិច្ឆេទអានស្ថិតនៅពេលអនាគត")
    if day < meter.installed_on:
        raise unprocessable("INVALID_DATE", "The reading is before the installation of the meter", "ការអាននៅមុនថ្ងៃដំឡើងកុងទ័រ")
    if meter.max_value is not None and value > meter.max_value:
        raise unprocessable("READING_ABOVE_MAXIMUM", f"This meter shows at most {calc.plain(meter.max_value)}", "លេខអានលើសពីអតិបរមារបស់កុងទ័រ")
    if (await db.execute(select(MeterReading.id).where(MeterReading.meter_id == meter.id, MeterReading.status == "PENDING").limit(1))).first():
        raise conflict("REQUEST_PENDING", "A reading of this meter is waiting for approval", "ការអានរបស់កុងទ័រនេះកំពុងរង់ចាំការអនុម័ត")
    prev = await last_reading(db, meter.id)
    used = ZERO
    if prev:
        if day < prev.reading_date or (day == prev.reading_date and kind not in ("OPENING", "CLOSING") and prev.kind != "OPENING"):
            raise unprocessable("READING_DATE_ORDER", f"The date must be after the last reading of {prev.reading_date:%d/%m/%Y}", "កាលបរិច្ឆេទត្រូវនៅក្រោយការអានចុងក្រោយ")
        if kind == "ROLLOVER":
            used = (meter.max_value + 1 - prev.value + value) * meter.multiplier
        elif value < prev.value:
            raise unprocessable("READING_BELOW_PREVIOUS", f"{calc.plain(value)} is below the previous reading {calc.plain(prev.value)}. Correct the previous reading, or record a replaced meter or a rollover.",
                                f"លេខអាន {calc.plain(value)} តិចជាងលេខមុន {calc.plain(prev.value)}", {"previous": calc.plain(prev.value), "previous_id": str(prev.id), "previous_date": prev.reading_date.isoformat(), "options": ["CORRECT_PREVIOUS", "METER_REPLACED", "ROLLOVER"]})
        else:
            used = (value - prev.value) * meter.multiplier
    owner = agreement_id if agreement_id != "find" else None if prev is None or kind == "OPENING" else await user_of(db, meter.unit_id, day)
    flags = []
    if prev and kind in ("REGULAR", "ROLLOVER"):
        usual = await average(db, meter.id)
        if usual and used > usual * Decimal(str(await option(db, "reading_high_factor"))):
            flags.append("HIGH")
        if used == 0 and owner:
            flags.append("ZERO")
    waits = kind in ("ROLLOVER", "ESTIMATE")
    r = MeterReading(id=uuid.uuid4(), meter_id=meter.id, property_id=meter.property_id, unit_id=meter.unit_id, agreement_id=owner, reading_date=day, value=value, previous_id=prev.id if prev else None, previous_value=prev.value if prev else None,
                     previous_date=prev.reading_date if prev else None, consumption=used, kind="OPENING" if prev is None else kind, status="PENDING" if waits else "VALID", source=source, flags=flags, reviewed=not flags, version_no=1, photo_id=photo_id, reason=reason, created_by=cu.id if cu else None)
    db.add(r)
    await db.flush()
    await audit(db, cu, "reading.recorded", "MeterReading", r.id, new={"meter": meter.meter_no, "value": value, "date": day, "consumption": used, "kind": r.kind, "flags": flags})
    if waits:
        await create_request(db, cu, request_type="METER_READING", title=f"{'Meter rollover' if kind == 'ROLLOVER' else 'Estimated reading'} of {meter.meter_no}: {calc.plain(value)}, used {calc.plain(used)}", entity_type="MeterReading", entity_id=r.id,
                             approver_roles=["PROPMGR", "GM", "OWNER"], reason=reason, property_id=meter.property_id)
    return r


async def lock_meter(db: AsyncSession, meter_id: uuid.UUID) -> UtilityMeter:
    return (await db.execute(select(UtilityMeter).where(UtilityMeter.id == meter_id).with_for_update().execution_options(populate_existing=True))).scalar_one()


async def estimate(db: AsyncSession, cu: Any, meter: UtilityMeter, day: date, reason: str) -> MeterReading:
    """FR-UTIL-006: the average use, approved by someone else and marked as an estimate."""
    prev, usual = await last_reading(db, meter.id), await average(db, meter.id)
    if prev is None or usual is None:
        raise conflict("NO_HISTORY", "There are no earlier readings to estimate from", "មិនមានការអានមុនសម្រាប់ប៉ាន់ស្មានទេ")
    return await record(db, cu, meter, (prev.value + usual / meter.multiplier).quantize(Decimal("0.001")), day, kind="ESTIMATE", source="SYSTEM", reason=reason)


@on_decision("METER_READING")
async def _reading_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    r = (await db.execute(select(MeterReading).where(MeterReading.id == uuid.UUID(req.entity_id)).with_for_update())).scalar_one()
    r.status, r.reviewed = ("VALID" if approved else "REJECTED"), True
    await audit(db, cu, "reading.approved" if approved else "reading.rejected", "MeterReading", r.id, new={"value": r.value, "kind": r.kind})


async def replace_meter(db: AsyncSession, cu: Any, old: UtilityMeter, *, closing: Decimal, day: date, meter_no: str, opening: Decimal, multiplier: Decimal, max_value: Optional[Decimal], reason: str) -> UtilityMeter:
    """FR-UTIL-004: both readings on the same day, so nothing is lost or counted twice."""
    await record(db, cu, old, closing, day, kind="CLOSING", reason=reason)
    old.status, old.removed_on = "REPLACED", day
    await db.flush()
    new = UtilityMeter(id=uuid.uuid4(), property_id=old.property_id, unit_id=old.unit_id, area=old.area, utility_type_id=old.utility_type_id, meter_no=meter_no, multiplier=multiplier, max_value=max_value, installed_on=day, status="ACTIVE", created_by=cu.id)
    db.add(new)
    await db.flush()
    old.replaced_by_id = new.id
    await record(db, cu, new, opening, day, kind="OPENING", reason=reason, agreement_id=None)
    await audit(db, cu, "meter.replaced", "UtilityMeter", old.id, old={"meter_no": old.meter_no, "closing": closing}, new={"meter_no": meter_no, "opening": opening}, reason=reason)
    return new


# ------------------------------------------------------------------------------- corrections (BR-UTIL-002)
async def next_reading(db: AsyncSession, r: MeterReading) -> Optional[MeterReading]:
    return (await db.execute(select(MeterReading).where(MeterReading.previous_id == r.id, MeterReading.status == "VALID").with_for_update())).scalar_one_or_none()


async def check_correction(db: AsyncSession, meter: UtilityMeter, r: MeterReading, value: Decimal) -> None:
    after = await next_reading(db, r)
    if r.kind == "ROLLOVER" or (after and after.kind == "ROLLOVER"):
        raise conflict("ROLLOVER_READING", "A reading next to a rollover cannot be corrected here", "មិនអាចកែការអាននៅជិតការវិលជុំកុងទ័រទេ")
    if (r.previous_value is not None and value < r.previous_value) or (after and value > after.value) or (meter.max_value is not None and value > meter.max_value):
        raise unprocessable("READING_OUT_OF_RANGE", f"The value must lie between {calc.plain(r.previous_value or ZERO)} and {calc.plain(after.value) if after else 'the maximum of the meter'}", "តម្លៃត្រូវស្ថិតនៅចន្លោះការអានមុន និងបន្ទាប់")


async def ask_correction(db: AsyncSession, cu: Any, meter: UtilityMeter, r: MeterReading, value: Decimal, reason: str) -> ApprovalRequest:
    if r.status != "VALID":
        raise conflict("INVALID_STATE_TRANSITION", "Only a valid reading can be corrected", "អាចកែបានតែការអានដែលមានសុពលភាព")
    await check_correction(db, meter, r, value)
    if value == r.value:
        raise unprocessable("NO_CHANGE", "The value is the same", "តម្លៃដដែល")
    return await create_request(db, cu, request_type="READING_CORRECTION", title=f"Correct meter {meter.meter_no}: {calc.plain(r.value)} to {calc.plain(value)}", entity_type="MeterReading", entity_id=r.id, approver_roles=["PROPMGR", "GM", "OWNER"],
                                payload={"value": str(value)}, reason=reason, property_id=meter.property_id)


def _version(r: MeterReading, user_id: Any, reason: Optional[str], **changes: Any) -> MeterReading:
    keep = ("meter_id", "property_id", "unit_id", "agreement_id", "reading_date", "value", "previous_id", "previous_value", "previous_date", "consumption", "kind", "source", "photo_id", "bill_line_id")
    return MeterReading(**{**{k: getattr(r, k) for k in keep}, **changes}, id=uuid.uuid4(), status="VALID", flags=[], reviewed=True, version_no=r.version_no + 1, corrects_id=r.id, reason=reason, created_by=user_id)


@on_decision("READING_CORRECTION")
async def _correction_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    if not approved:
        return
    found = (await db.execute(select(MeterReading).where(MeterReading.id == uuid.UUID(req.entity_id)))).scalar_one()
    meter = await lock_meter(db, found.meter_id)
    r = (await db.execute(select(MeterReading).where(MeterReading.id == found.id).with_for_update().execution_options(populate_existing=True))).scalar_one()
    value = Decimal(req.payload["value"])
    if r.status != "VALID":
        raise conflict("INVALID_STATE_TRANSITION", "This reading was corrected in the meantime", "ការអាននេះត្រូវបានកែរួចហើយ")
    await check_correction(db, meter, r, value)
    after = await next_reading(db, r)
    touched = {r.bill_line_id, after.bill_line_id if after else None} - {None}
    r.status = "CORRECTED"
    if after:
        after.status = "CORRECTED"
    await db.flush()  # the old rows leave the unique index first
    new = _version(r, req.requested_by, req.reason, value=value, consumption=(value - r.previous_value) * meter.multiplier if r.previous_value is not None else ZERO)
    db.add(new)
    await db.flush()
    if after:
        db.add(_version(after, req.requested_by, "Previous reading corrected", previous_id=new.id, previous_value=value, consumption=(after.value - value) * meter.multiplier if after.kind != "OPENING" or after.agreement_id else after.consumption))
        await db.flush()
    await audit(db, cu, "reading.corrected", "MeterReading", new.id, old={"value": r.value, "consumption": r.consumption}, new={"value": value, "consumption": new.consumption}, reason=req.reason)
    for line_id in touched:
        await adjust_bill(db, cu, line_id, req.reason or "Meter reading corrected")


async def adjust_bill(db: AsyncSession, cu: Any, line_id: uuid.UUID, reason: str) -> None:
    """A billed reading changed: the difference becomes a credit note or a draft invoice, never a change of the issued one."""
    line = await db.get(UtilityBillLine, line_id)
    inv = await bs.lock_invoice(db, line.invoice_id)
    il = await db.get(InvoiceLine, line.invoice_line_id)
    a = await db.get(RentalAgreement, line.agreement_id)
    used = Decimal((await db.execute(select(func.sum(MeterReading.consumption)).where(MeterReading.bill_line_id == line.id, MeterReading.status == "VALID"))).scalar() or 0)
    billed = line.amount + Decimal((await db.execute(select(func.sum(UtilityBillLine.amount)).where(UtilityBillLine.adjusts_id == line.id))).scalar() or 0)
    rate = await db.get(UtilityRate, line.rate_id)
    units = await bs.minor_units(db, a.currency)
    right, text = calc.charge(rate.method, rate.price, rate.tiers, rate.minimum_charge, used, await bs.minor_units(db, rate.currency))
    if rate.currency != a.currency:  # at the exchange rate of the first bill, so only the reading makes a difference
        first = calc.charge(rate.method, rate.price, rate.tiers, rate.minimum_charge, line.consumption, await bs.minor_units(db, rate.currency))[0]
        right = bs.money(right * line.amount / first, units) if first else (await price(db, rate, used, a.currency, a.company_id))[0]
    delta = right - billed
    if delta == 0:
        return
    note = f"Correction: {text} instead of {billed}"
    if delta < 0:
        if inv.status == "DRAFT":
            raise conflict("INVOICE_IS_DRAFT", "Issue or cancel the draft invoice of this reading first", "សូមចេញ ឬលុបចោលវិក្កយបត្រព្រាងជាមុនសិន")
        lines = await bs.credit_lines(db, inv, [(il.id, -delta)])
        tax = sum((x.tax_amount for x in lines), ZERO)
        await bs.propose_credit(db, cu, inv, -delta + tax, tax, reason[:480], "CREDIT", lines)
        db.add(UtilityBillLine(invoice_id=inv.id, invoice_line_id=il.id, agreement_id=line.agreement_id, unit_id=line.unit_id, utility_type_id=line.utility_type_id, rate_id=line.rate_id, period_start=line.period_start, period_end=line.period_end, consumption=used - line.consumption, amount=delta, calculation=note, adjusts_id=line.id))
        return
    extra = await bs.draft(db, company_id=inv.company_id, property_id=inv.property_id, tenant_id=inv.tenant_id, agreement_id=inv.agreement_id, currency=inv.currency, due_date=max(inv.due_date, date.today()), grace_days=inv.grace_days, related_id=inv.id, user_id=cu.id if cu else None, notes=reason,
                           lines=[{"charge_code": il.charge_code, "description": f"{il.description} (correction)", "amount": delta, "unit_id": il.unit_id, "tax_code_id": il.tax_code_id, "period_start": il.period_start, "period_end": il.period_end, "source": "ADJUSTMENT"}])
    first = (await bs.lines_of(db, extra.id))[0]
    db.add(UtilityBillLine(invoice_id=extra.id, invoice_line_id=first.id, agreement_id=line.agreement_id, unit_id=line.unit_id, utility_type_id=line.utility_type_id, rate_id=line.rate_id, period_start=line.period_start, period_end=line.period_end, consumption=used - line.consumption, amount=delta, calculation=note, adjusts_id=line.id))


# ------------------------------------------------------------------------------- prices
async def rate_for(db: AsyncSession, company_id: uuid.UUID, property_id: uuid.UUID, utility_type_id: uuid.UUID, day: date) -> UtilityRate:
    """BR-UTIL-004: the approved price in force on the last day of the period; the property's own price wins."""
    rows = (await db.execute(select(UtilityRate).where(UtilityRate.company_id == company_id, UtilityRate.utility_type_id == utility_type_id, UtilityRate.status == "ACTIVE", UtilityRate.effective_from <= day,
                                                       or_(UtilityRate.effective_to.is_(None), UtilityRate.effective_to >= day), or_(UtilityRate.property_id == property_id, UtilityRate.property_id.is_(None))))).scalars().all()
    if not rows:
        t = await db.get(UtilityType, utility_type_id)
        raise unprocessable("RATE_NOT_ACTIVE", f"No approved {t.name_en.lower()} price is in force on {day:%d/%m/%Y}", f"មិនមានតម្លៃ {t.name_km or t.name_en} ដែលបានអនុម័តសម្រាប់ថ្ងៃ {day:%d/%m/%Y}")
    return sorted(rows, key=lambda r: (r.property_id is None, -r.effective_from.toordinal()))[0]


async def price(db: AsyncSession, rate: UtilityRate, used: Decimal, currency: str, company_id: uuid.UUID) -> Tuple[Decimal, str]:
    """In the currency of the agreement; a price in the other currency is converted at today's rate, the day of the invoice."""
    from app.services.payment_service import convert
    amount, text = calc.charge(rate.method, rate.price, rate.tiers, rate.minimum_charge, used, await bs.minor_units(db, rate.currency))
    if rate.currency == currency:
        return amount, text
    done, _, fx = await convert(db, company_id, amount, rate.currency, currency, date.today())
    return done, f"{text} {rate.currency} at {calc.plain(fx.rate)} = {done} {currency}"


@on_decision("UTILITY_RATE")
async def _rate_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    r = (await db.execute(select(UtilityRate).where(UtilityRate.id == uuid.UUID(req.entity_id)).with_for_update())).scalar_one()
    if approved:
        same = (await db.execute(select(UtilityRate).where(UtilityRate.id != r.id, UtilityRate.company_id == r.company_id, UtilityRate.utility_type_id == r.utility_type_id, UtilityRate.status == "ACTIVE",
                                                           UtilityRate.property_id == r.property_id if r.property_id else UtilityRate.property_id.is_(None)).with_for_update())).scalars().all()
        for o in same:
            if o.effective_from >= r.effective_from and (r.effective_to is None or o.effective_from <= r.effective_to):
                raise conflict("RATE_OVERLAP", f"Another price starts on {o.effective_from:%d/%m/%Y}", "តម្លៃផ្សេងមួយត្រួតគ្នានឹងរយៈពេលនេះ")
            if o.effective_from < r.effective_from and (o.effective_to is None or o.effective_to >= r.effective_from):
                o.effective_to = r.effective_from - DAY
    r.status = "ACTIVE" if approved else "REJECTED"
    r.row_version += 1
    await audit(db, cu, "utility_rate.approved" if approved else "utility_rate.rejected", "UtilityRate", r.id, new={"method": r.method, "price": r.price, "from": r.effective_from})


# ------------------------------------------------------------------------------- shared costs (12.5)
async def shares_of(db: AsyncSession, pool: SharedCostPool) -> List[Dict[str, Any]]:
    """Who bears what. Reads only, so the page can show it before anyone approves."""
    q = select(RentableUnit).where(RentableUnit.property_id == pool.property_id, RentableUnit.status != "RETIRED").order_by(RentableUnit.code)
    if pool.unit_ids:
        q = q.where(RentableUnit.id.in_([uuid.UUID(x) for x in pool.unit_ids]))
    units = list((await db.execute(q)).scalars())
    used_by = await occupancies(db, [u.id for u in units], pool.period_start, pool.period_end)
    days = (pool.period_end - pool.period_start).days + 1
    rows: List[Tuple[RentableUnit, Optional[RentalAgreement], Decimal]] = []
    consumption: Dict[Tuple[uuid.UUID, Any], Decimal] = {}
    if pool.basis == "CONSUMPTION":
        q = (select(MeterReading.unit_id, MeterReading.agreement_id, func.sum(MeterReading.consumption)).join(UtilityMeter, UtilityMeter.id == MeterReading.meter_id)
             .where(MeterReading.unit_id.in_([u.id for u in units]), UtilityMeter.utility_type_id == pool.utility_type_id, MeterReading.status == "VALID", MeterReading.reading_date >= pool.period_start, MeterReading.reading_date <= pool.period_end)
             .group_by(MeterReading.unit_id, MeterReading.agreement_id))
        consumption = {(u, a): Decimal(c or 0) for u, a, c in (await db.execute(q)).all()}
    for u in units:
        tenants = used_by.get(u.id, [])
        if pool.basis == "CONSUMPTION":
            known = {a.id: a for a, _, _ in tenants}
            rows += [(u, known.get(aid), c) for (uid, aid), c in consumption.items() if uid == u.id and c > 0]
            continue
        spans = [(a, Decimal((e - s).days + 1)) for a, s, e in tenants]
        if pool.basis == "OCCUPANCY":
            rows += [(u, a, n) for a, n in spans]
            continue
        weight = {"UNIT_COUNT": Decimal(1), "AREA": u.size or ZERO}.get(pool.basis) if pool.basis != "WEIGHTS" else Decimal((pool.weights or {}).get(str(u.id), "0"))
        taken = sum((n for _, n in spans), ZERO)
        base = max(taken, Decimal(days))  # several tenants share a unit by their days
        rows += [(u, a, weight * n / base) for a, n in spans]
        if taken < days and pool.vacant_policy == "LANDLORD":  # D-09
            rows.append((u, None, weight * (base - taken) / base))
    rows = [(u, a, w.quantize(calc.SIX)) for u, a, w in rows if w.quantize(calc.SIX) > 0]
    if not rows:
        raise unprocessable("NO_WEIGHTS", "Nothing to divide the cost by in this period", "មិនមានមូលដ្ឋានសម្រាប់បែងចែកចំណាយក្នុងរយៈពេលនេះទេ")
    amounts = calc.split(pool.amount, [(u.code, w) for u, _, w in rows], await bs.minor_units(db, pool.currency))
    return [{"unit_id": u.id, "unit_code": u.code, "agreement_id": a.id if a else None, "agreement_no": a.agreement_no if a else None, "weight": w, "amount": x} for (u, a, w), x in zip(rows, amounts)]


@on_decision("SHARED_COST")
async def _shared_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    from app.services import expense_service as es
    pool = (await db.execute(select(SharedCostPool).where(SharedCostPool.id == uuid.UUID(req.entity_id)).with_for_update())).scalar_one()
    pool.row_version += 1
    if not approved:
        pool.status = "DRAFT"
        return
    rows = await shares_of(db, pool)
    db.add_all([SharedCostAllocation(id=uuid.uuid4(), pool_id=pool.id, unit_id=x["unit_id"], agreement_id=x["agreement_id"], weight=x["weight"], amount=x["amount"]) for x in rows])
    pool.status = "APPROVED"
    if pool.expense_id is None:  # J6: the supplier's bill is a cost of the property; what the tenants do not pay stays there
        category = (await db.execute(select(ExpenseCategory).where(ExpenseCategory.mapping_key == "EXPENSE:UTILITY").order_by(ExpenseCategory.code).limit(1))).scalar_one()
        e = await es.create(db, cu, prop=await db.get(Property, pool.property_id), category=category, description=pool.description, amount=pool.amount, currency=pool.currency, expense_date=min(pool.period_end, date.today()), approved=True, allocation={"pool_id": str(pool.id)})
        pool.expense_id = e.id
    await audit(db, cu, "sharedcost.allocated", "SharedCostPool", pool.id, new={"amount": pool.amount, "basis": pool.basis, "shares": [{"unit": x["unit_code"], "amount": x["amount"], "agreement": x["agreement_no"]} for x in rows]})


# ------------------------------------------------------------------------------- lines for the invoices (FR-UTIL-010/011)
async def waiting(db: AsyncSession, agreements: Sequence[RentalAgreement], first: date, last: date, since: Optional[date] = None) -> Tuple[Dict[uuid.UUID, List[Dict[str, Any]]], List[Dict[str, Any]]]:
    """Everything up to `last` that is not billed yet, and what stands in the way. since: the oldest day a reading may have."""
    lines: Dict[uuid.UUID, List[Dict[str, Any]]] = {}
    problems: List[Dict[str, Any]] = []
    by_id = {a.id: a for a in agreements}
    if not by_id:
        return lines, problems
    types = {t.id: t for t in (await db.execute(select(UtilityType))).scalars()}
    codes = dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.property_id.in_({a.property_id for a in agreements})))).tuples().all())
    fixed = {(x.agreement_id, x.unit_id, x.utility_type_id): x for x in (await db.execute(select(UtilityArrangement).where(UtilityArrangement.agreement_id.in_(by_id)))).scalars()}

    def stop(a: RentalAgreement, code: str, message: str) -> None:
        problems.append({"agreement_id": str(a.id), "agreement_no": a.agreement_no, "code": code, "message": message})

    def add(a: RentalAgreement, t: UtilityType, unit_id: Any, amount: Decimal, text: str, start: date, end: date, key: str, **more: Any) -> None:
        name = f"{t.name_en} {codes.get(unit_id, '')} {start:%d/%m/%Y} - {end:%d/%m/%Y}: {text}"
        lines.setdefault(a.id, []).append({"charge_code": t.charge_code, "unit_id": unit_id, "description": " ".join(name.split()), "source": "UTILITY", "amount": amount, "quantity": Decimal(1), "unit_price": amount, "tax_code_id": None,
                                           "period_start": start, "period_end": end, "dedupe_key": key, "prorated": False, "utility": {"utility_type_id": t.id, "calculation": text, **more}})

    # metered use: everything of one unit and utility together, so a replaced meter gives one line
    q = (select(MeterReading, UtilityMeter).join(UtilityMeter, UtilityMeter.id == MeterReading.meter_id)
         .where(MeterReading.agreement_id.in_(by_id), MeterReading.status == "VALID", MeterReading.bill_line_id.is_(None), MeterReading.previous_id.is_not(None), MeterReading.reading_date <= last).order_by(MeterReading.reading_date, MeterReading.created_at))
    groups: Dict[tuple, List[Tuple[MeterReading, UtilityMeter]]] = {}
    for r, m in (await db.execute(q)).all():
        groups.setdefault((r.agreement_id, r.unit_id, m.utility_type_id), []).append((r, m))
    for (aid, unit_id, type_id), rows in groups.items():
        a, t = by_id[aid], types[type_id]
        if (aid, unit_id, type_id) in fixed:
            continue
        if any(not r.reviewed for r, _ in rows):
            stop(a, "READING_NEEDS_REVIEW", f"{t.name_en} {codes.get(unit_id, '')}")
            continue
        end, start = max(r.reading_date for r, _ in rows), min(r.previous_date for r, _ in rows)
        used = sum((r.consumption for r, _ in rows), ZERO)
        try:
            rate = await rate_for(db, a.company_id, a.property_id, type_id, end)
            if rate.method == "FIXED":
                continue
            amount, text = await price(db, rate, used, a.currency, a.company_id)
        except Exception as exc:
            stop(a, getattr(exc, "code", type(exc).__name__), getattr(exc, "message", "Could not be calculated"))
            continue
        # the first version of the reading names the line: a corrected reading keeps the key of the original
        add(a, t, unit_id, amount, f"{calc.plain(used)} {t.unit_of_measure}, {text}" + (" (estimate)" if any(r.kind == "ESTIMATE" for r, _ in rows) else ""), start, end, f"READING:{rows[0][0].id}", rate_id=rate.id, used=used, readings=[r.id for r, _ in rows])

    # shared costs
    q = (select(SharedCostAllocation, SharedCostPool).join(SharedCostPool, SharedCostPool.id == SharedCostAllocation.pool_id)
         .where(SharedCostAllocation.agreement_id.in_(by_id), SharedCostPool.status == "APPROVED", SharedCostAllocation.bill_line_id.is_(None), SharedCostAllocation.amount > 0, SharedCostPool.period_end <= last))
    for s, pool in (await db.execute(q)).all():
        a, t, amount, text = by_id[s.agreement_id], types[pool.utility_type_id], s.amount, f"{pool.description}, share {calc.plain(s.weight)}"
        if pool.currency != a.currency:
            from app.services.payment_service import convert
            try:
                amount, _, fx = await convert(db, a.company_id, s.amount, pool.currency, a.currency, date.today())
                text += f", {s.amount} {pool.currency} at {calc.plain(fx.rate)}"
            except Exception as exc:
                stop(a, getattr(exc, "code", type(exc).__name__), getattr(exc, "message", "Could not be converted"))
                continue
        if amount > 0:
            add(a, t, s.unit_id, amount, text, pool.period_start, pool.period_end, f"SHARE:{s.id}", pool_id=pool.id, allocation=s.id)

    # fixed monthly charges, for the month itself
    done = set((await db.execute(select(InvoiceLine.dedupe_key).where(InvoiceLine.agreement_id.in_(by_id), InvoiceLine.dedupe_key.like("FIXED:%"), InvoiceLine.is_cancelled.is_(False)))).scalars())
    for (aid, unit_id, type_id), x in fixed.items():
        a, t, key = by_id[aid], types[type_id], f"FIXED:{aid}:{unit_id}:{type_id}:{first:%Y%m}"
        if x.arrangement != "FIXED" or key in done:
            continue
        spans = [(s, e) for o, s, e in (await occupancies(db, [unit_id], first, last)).get(unit_id, []) if o.id == aid]
        if not spans:
            continue
        s, e = spans[0]
        try:
            rate = await rate_for(db, a.company_id, a.property_id, type_id, last)
            if rate.method != "FIXED":
                raise unprocessable("RATE_NOT_ACTIVE", f"{t.name_en} has no fixed monthly price")
            amount, text = await price(db, rate, ZERO, a.currency, a.company_id)
        except Exception as exc:
            stop(a, getattr(exc, "code", type(exc).__name__), getattr(exc, "message", "Could not be calculated"))
            continue
        n, whole = (e - s).days + 1, (last - first).days + 1
        if n < whole:
            amount = bs.money(amount * n / whole, await bs.minor_units(db, a.currency))
            text += f", {n} of {whole} days"
        if amount > 0:
            add(a, t, unit_id, amount, text, s, e, key, rate_id=rate.id)

    # units with a meter nobody read
    held = (await db.execute(select(AgreementUnit.agreement_id, AgreementUnit.unit_id).where(AgreementUnit.agreement_id.in_([a.id for a in agreements if a.status == "ACTIVE"]), AgreementUnit.blocking.is_(True), AgreementUnit.moved_in_on.is_not(None), AgreementUnit.moved_in_on < (since or first)))).all()
    owner = {u: a for a, u in held}
    meters = (await db.execute(select(UtilityMeter).where(UtilityMeter.unit_id.in_(owner), UtilityMeter.status == "ACTIVE", UtilityMeter.installed_on < (since or first)))).scalars().all()
    read = set((await db.execute(select(MeterReading.meter_id).where(MeterReading.meter_id.in_([m.id for m in meters]), MeterReading.status == "VALID", MeterReading.reading_date >= (since or first), MeterReading.reading_date <= last))).scalars())
    for m in meters:
        aid = owner[m.unit_id]
        if m.id not in read and (aid, m.unit_id, m.utility_type_id) not in fixed:
            stop(by_id[aid], "MISSING_METER_READING", f"{types[m.utility_type_id].name_en} {codes.get(m.unit_id, '')} ({m.meter_no})")
    return lines, problems


async def link(db: AsyncSession, cu: Any, inv: Invoice, wanted: Sequence[Dict[str, Any]]) -> None:
    """After the invoice exists: remember the calculation and mark the readings and shares as billed."""
    rows = {x.dedupe_key: x for x in await bs.lines_of(db, inv.id) if x.dedupe_key}
    done = 0
    for w in wanted:
        u = w.get("utility")
        if not u:
            continue
        b = UtilityBillLine(id=uuid.uuid4(), invoice_id=inv.id, invoice_line_id=rows[w["dedupe_key"]].id, agreement_id=inv.agreement_id, unit_id=w["unit_id"], utility_type_id=u["utility_type_id"], rate_id=u.get("rate_id"), pool_id=u.get("pool_id"),
                            period_start=w["period_start"], period_end=w["period_end"], consumption=u.get("used", ZERO), amount=w["amount"], calculation=u["calculation"], created_by=cu.id if cu else None)
        db.add(b)
        await db.flush()
        for model, ids in ((MeterReading, u.get("readings", [])), (SharedCostAllocation, [u["allocation"]] if u.get("allocation") else [])):
            if ids and (await db.execute(update(model).where(model.id.in_(ids), model.bill_line_id.is_(None)).values(bill_line_id=b.id).execution_options(synchronize_session=False))).rowcount != len(ids):
                raise conflict("ALREADY_INVOICED", "The utility charge is already on another invoice", "ថ្លៃទឹកភ្លើងនេះមានក្នុងវិក្កយបត្រផ្សេងរួចហើយ")
        done += 1
    if done:
        await audit(db, cu, "utility.billed", "Invoice", inv.id, new={"invoice_no": inv.invoice_no, "lines": done})


async def release(db: AsyncSession, inv: Invoice) -> None:
    """A cancelled invoice gives its readings and shares back."""
    ids = list((await db.execute(select(UtilityBillLine.id).where(UtilityBillLine.invoice_id == inv.id))).scalars())
    if not ids:
        return
    for model in (MeterReading, SharedCostAllocation):
        await db.execute(update(model).where(model.bill_line_id.in_(ids)).values(bill_line_id=None).execution_options(synchronize_session=False))
    for x in (await db.execute(select(UtilityBillLine).where(UtilityBillLine.id.in_(ids), UtilityBillLine.adjusts_id.is_not(None)))).scalars():
        x.amount, x.consumption, x.calculation = ZERO, ZERO, f"Cancelled. {x.calculation}"  # the correction is open again


# ------------------------------------------------------------------------------- meters that come with a move-in or move-out
async def from_inspection(db: AsyncSession, cu: Any, i: Inspection, kind: str) -> None:
    """OPENING at the move-in: the use before it is the landlord's. CLOSING at the move-out: the last use is the tenant's."""
    unit = await db.get(RentableUnit, i.unit_id)
    types = {t.code: t for t in (await db.execute(select(UtilityType))).scalars()}
    for o in (await db.execute(select(OpeningReading).where(OpeningReading.inspection_id == i.id))).scalars():
        t = types.get(o.utility)
        if t is None:
            continue
        m = (await db.execute(select(UtilityMeter).where(UtilityMeter.unit_id == unit.id, UtilityMeter.utility_type_id == t.id, UtilityMeter.status == "ACTIVE").order_by(UtilityMeter.created_at).limit(1).with_for_update())).scalar_one_or_none()
        if m is None:
            m = UtilityMeter(id=uuid.uuid4(), property_id=unit.property_id, unit_id=unit.id, utility_type_id=t.id, meter_no=o.meter_no or f"{unit.code}-{t.code[:1]}", multiplier=Decimal(1), installed_on=o.read_on, status="ACTIVE", created_by=cu.id if cu else None)
            db.add(m)
            await db.flush()
        last = await last_reading(db, m.id)
        if last and kind == "OPENING" and last.reading_date >= o.read_on and last.value == o.reading:
            continue
        if last and last.reading_date > o.read_on:
            if kind == "OPENING" and last.agreement_id is None:
                continue
            raise conflict("READING_DATE_ORDER", f"Meter {m.meter_no} was already read on {last.reading_date:%d/%m/%Y}", "កុងទ័រនេះបានអានរួចហើយនៅថ្ងៃក្រោយ")
        await record(db, cu, m, o.reading, o.read_on, kind=kind, source="INSPECTION", agreement_id=None if kind == "OPENING" else i.agreement_id)


async def bring_in_meters(db: AsyncSession) -> int:
    """Move-ins recorded before this module existed: their first readings become meters."""
    from app.models.inspection import Inspection as I
    have = select(UtilityMeter.unit_id).where(UtilityMeter.unit_id.is_not(None))
    todo = (await db.execute(select(I).where(I.inspection_type == "MOVE_IN", I.status == "COMPLETED", I.unit_id.notin_(have), I.id.in_(select(OpeningReading.inspection_id))).order_by(I.completed_at))).scalars().all()
    for i in todo:
        await from_inspection(db, None, i, "OPENING")
    return len(todo)


async def get_meter(db: AsyncSession, unit_id: uuid.UUID, code: str) -> UtilityMeter:
    m = (await db.execute(select(UtilityMeter).join(UtilityType, UtilityType.id == UtilityMeter.utility_type_id).where(UtilityMeter.unit_id == unit_id, UtilityType.code == code, UtilityMeter.status == "ACTIVE").limit(1))).scalar_one_or_none()
    if m is None:
        raise not_found("Meter")
    return m
