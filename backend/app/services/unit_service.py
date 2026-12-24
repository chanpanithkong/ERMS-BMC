"""Unit rules: status machine, holds, availability, base prices (BR-PROP-002/003, BR-AGR-002)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, conflict, unprocessable
from app.models.asset import AssetType
from app.models.agreement import AgreementUnit, RentalAgreement
from app.models.property import Property
from app.models.unit import RentableUnit, UnitAttributeDefinition, UnitAttributeValue, UnitBasePrice, UnitStatusHistory, UnitType
from app.services.common import assert_transition, audit

TRANSITIONS = {
    "UNAVAILABLE": ["AVAILABLE", "RETIRED"],
    "AVAILABLE": ["RESERVED", "OCCUPIED", "UNDER_MAINTENANCE", "RETIRED"],
    "RESERVED": ["AVAILABLE", "OCCUPIED"],
    "OCCUPIED": ["AVAILABLE", "UNDER_MAINTENANCE"],
    "UNDER_MAINTENANCE": ["AVAILABLE", "OCCUPIED", "RETIRED"],
    "RETIRED": [],
}


async def set_status(db: AsyncSession, cu: Any, unit: RentableUnit, target: str, reason: str) -> None:
    assert_transition(TRANSITIONS, unit.status, target, "Unit")
    old, unit.status = unit.status, target
    unit.row_version += 1
    db.add(UnitStatusHistory(unit_id=unit.id, from_status=old, to_status=target, reason=reason[:500], user_id=cu.id if cu else None))
    await audit(db, cu, "unit.status_changed", "Unit", unit.id, old={"status": old}, new={"status": target}, reason=reason)


async def lock_units(db: AsyncSession, unit_ids: Iterable[uuid.UUID]) -> Dict[uuid.UUID, RentableUnit]:
    """Requests that hold or release the same units run one after the other."""
    await db.flush()
    if db.bind.dialect.name != "postgresql":
        await db.execute(text("UPDATE rentable_units SET row_version = row_version WHERE 1 = 0"))  # takes the write lock of SQLite
    q = select(RentableUnit).where(RentableUnit.id.in_(set(unit_ids))).order_by(RentableUnit.id).with_for_update().execution_options(populate_existing=True)
    return {u.id: u for u in (await db.execute(q)).scalars()}


def _overlap(start: date, end: Optional[date]):
    conds = [or_(AgreementUnit.occupancy_end.is_(None), AgreementUnit.occupancy_end >= start)]
    if end:
        conds.append(AgreementUnit.occupancy_start <= end)
    return conds


def held_units(start: date, end: Optional[date]):
    """Units without room in the period. A shared unit counts every agreement that touches the period."""
    return (select(AgreementUnit.unit_id).join(RentableUnit, RentableUnit.id == AgreementUnit.unit_id).join(UnitType, UnitType.id == RentableUnit.unit_type_id)
            .where(AgreementUnit.blocking.is_(True), *_overlap(start, end)).group_by(AgreementUnit.unit_id, UnitType.capacity)
            .having(func.count(AgreementUnit.id) >= UnitType.capacity))


async def find_conflicts(db: AsyncSession, unit: RentableUnit, start: date, end: Optional[date], exclude: Optional[uuid.UUID]) -> List[Dict[str, Any]]:
    q = (select(RentalAgreement, AgreementUnit).join(AgreementUnit, AgreementUnit.agreement_id == RentalAgreement.id)
         .where(AgreementUnit.unit_id == unit.id, AgreementUnit.blocking.is_(True), *_overlap(start, end)))
    if exclude:
        q = q.where(RentalAgreement.id != exclude)
    rows = (await db.execute(q.order_by(AgreementUnit.occupancy_start))).all()
    capacity = (await db.execute(select(UnitType.capacity).where(UnitType.id == unit.unit_type_id))).scalar_one()
    if len(rows) < capacity:
        return []
    return [{"unit_code": unit.code, "agreement_id": str(a.id), "agreement_no": a.agreement_no, "status": a.status, "start": au.occupancy_start.isoformat(),
             "end": au.occupancy_end.isoformat() if au.occupancy_end else None} for a, au in rows]


def not_available(conflicts: List[Dict[str, Any]]) -> AppException:
    names = "; ".join(f"{c['unit_code']}: {c['agreement_no'] or c['status']} ({c['start']} - {c['end'] or '...'})" for c in conflicts)
    return conflict("UNIT_NOT_AVAILABLE", f"Not available for these dates. {names}", f"មិនទំនេរសម្រាប់កាលបរិច្ឆេទនេះទេ។ {names}", {"conflicts": conflicts})


async def check_available(db: AsyncSession, units: Dict[uuid.UUID, RentableUnit], wanted: Dict[uuid.UUID, tuple[date, Optional[date]]], exclude: Optional[uuid.UUID]) -> None:
    """BR-AGR-002. Call after lock_units()."""
    conflicts: List[Dict[str, Any]] = []
    for uid, (start, end) in wanted.items():
        unit = units[uid]
        if (await db.execute(select(AssetType.id).where(AssetType.unit_type_id == unit.unit_type_id))).first():
            raise conflict("USE_BOOKING", f"{unit.code} is a vehicle or equipment. Use a booking.", f"{unit.code} ជាយានយន្ត ឬឧបករណ៍។ សូមប្រើការកក់។")
        if unit.status in ("UNAVAILABLE", "UNDER_MAINTENANCE", "RETIRED"):
            raise conflict("UNIT_NOT_AVAILABLE", f"Unit {unit.code} is {unit.status}", f"បន្ទប់ {unit.code} មិនអាចជួលបានទេ", {"unit_code": unit.code, "status": unit.status, "conflicts": []})
        conflicts += await find_conflicts(db, unit, start, end, exclude)
    if conflicts:
        raise not_available(conflicts)


async def has_commitment(db: AsyncSession, unit_id: uuid.UUID, exclude: Optional[uuid.UUID] = None) -> bool:
    """An agreement in a holding status, today or later. A tenant who moved in counts even after the end date (BR-AGR-006)."""
    q = select(AgreementUnit.id).join(RentalAgreement, RentalAgreement.id == AgreementUnit.agreement_id).where(
        AgreementUnit.unit_id == unit_id, AgreementUnit.blocking.is_(True),
        or_(and_(RentalAgreement.status == "ACTIVE", AgreementUnit.moved_in_on.is_not(None)), AgreementUnit.occupancy_end.is_(None), AgreementUnit.occupancy_end >= date.today()))
    if exclude:
        q = q.where(AgreementUnit.agreement_id != exclude)
    return (await db.execute(q.limit(1))).first() is not None


async def hold(db: AsyncSession, cu: Any, units: Iterable[RentableUnit], reason: str) -> None:
    for u in units:
        if u.status == "AVAILABLE":
            await set_status(db, cu, u, "RESERVED", reason)


async def release(db: AsyncSession, cu: Any, units: Iterable[RentableUnit], reason: str) -> None:
    """Call after the holds of the agreement were removed."""
    await db.flush()
    for u in units:
        if u.status == "RESERVED" and not await has_commitment(db, u.id):
            await set_status(db, cu, u, "AVAILABLE", reason)


async def missing_attributes(db: AsyncSession, unit: RentableUnit) -> List[str]:
    q = (select(UnitAttributeDefinition.name_en)
         .outerjoin(UnitAttributeValue, (UnitAttributeValue.definition_id == UnitAttributeDefinition.id) & (UnitAttributeValue.unit_id == unit.id))
         .where(UnitAttributeDefinition.unit_type_id == unit.unit_type_id, UnitAttributeDefinition.required.is_(True), UnitAttributeDefinition.is_active.is_(True), UnitAttributeValue.id.is_(None)))
    return list((await db.execute(q)).scalars())


async def price_on(db: AsyncSession, unit: RentableUnit, on: date) -> Decimal:
    q = select(UnitBasePrice.amount).where(UnitBasePrice.unit_id == unit.id, UnitBasePrice.effective_from <= on).order_by(UnitBasePrice.effective_from.desc()).limit(1)
    found = (await db.execute(q)).scalar_one_or_none()
    return unit.base_price if found is None else found


async def apply_due_prices(db: AsyncSession) -> int:
    """Daily job: a base price planned for a later date becomes the current one on that date."""
    latest = (select(UnitBasePrice.unit_id, func.max(UnitBasePrice.effective_from).label("since")).where(UnitBasePrice.effective_from <= date.today())
              .group_by(UnitBasePrice.unit_id).subquery())
    q = (select(RentableUnit, UnitBasePrice.amount).join(latest, latest.c.unit_id == RentableUnit.id)
         .join(UnitBasePrice, (UnitBasePrice.unit_id == RentableUnit.id) & (UnitBasePrice.effective_from == latest.c.since))
         .where(RentableUnit.base_price != UnitBasePrice.amount))
    changed = (await db.execute(q)).all()
    for unit, amount in changed:
        old, unit.base_price = unit.base_price, amount
        unit.row_version += 1
        await audit(db, None, "unit.base_price_effective", "Unit", unit.id, old={"base_price": old}, new={"base_price": amount})
    return len(changed)


def attribute_value(d: UnitAttributeDefinition, raw: Any) -> tuple[str, Optional[Decimal]]:
    """Check one value against its definition; returns (text, number)."""
    def bad(why: str) -> AppException:
        return unprocessable("INVALID_ATTRIBUTE", f"{d.name_en}: {why}", f"{d.name_km or d.name_en}: តម្លៃមិនត្រឹមត្រូវ", {"attribute": d.key})

    value = str(raw).strip()
    if d.data_type == "NUMBER":
        try:
            number = Decimal(value)
        except ArithmeticError:
            raise bad("enter a number")
        if not number.is_finite() or abs(number) >= Decimal("1e13"):
            raise bad("enter a number")
        if (d.min_value is not None and number < d.min_value) or (d.max_value is not None and number > d.max_value):
            raise bad(f"must be between {d.min_value if d.min_value is not None else '...'} and {d.max_value if d.max_value is not None else '...'}")
        return format(number.normalize(), "f"), number
    if d.data_type == "DATE":
        try:
            return date.fromisoformat(value).isoformat(), None
        except ValueError:
            raise bad("enter a date")
    if d.data_type == "BOOLEAN":
        if value.lower() not in ("true", "false", "yes", "no", "1", "0"):
            raise bad("use yes or no")
        return ("true" if value.lower() in ("true", "yes", "1") else "false"), None
    if d.data_type == "CHOICE" and value not in d.options:
        raise bad("choose one of " + ", ".join(d.options))
    if len(value) > 300:
        raise bad("the text is too long")
    return value, None


def unit_scope(cu: Any):
    return RentableUnit.property_id.in_(select(Property.id).where(cu.property_filter()))
