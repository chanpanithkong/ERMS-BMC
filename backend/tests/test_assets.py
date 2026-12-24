"""Vehicle and equipment rental: AT-AST-01, FR-AST-001..005."""
import asyncio
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import update

from app.core.database import AsyncSessionLocal
from app.models.asset import AssetBooking
from tests.conftest import As, code, draft_body, new_tenant, pay, property_id

pytestmark = pytest.mark.asyncio(loop_scope="session")
NOW = datetime.now(timezone.utc).replace(microsecond=0)


def at(hours: float) -> str:
    return (NOW + timedelta(hours=hours)).isoformat()


async def car(insured: int = 365) -> str:
    admin, gm = await As.user("sysadmin"), await As.user("gm")
    await admin.put("/settings/options", {"assets_enabled": True}, 200)
    types = {t["code"]: t["unit_type_id"] for t in await gm.get("/asset-types")}
    if "CAR" not in types:
        await admin.post("/asset-types", {"code": "CAR", "name_en": "Car", "name_km": "រថយន្ត", "meter_unit": "KMS", "buffer_minutes": 60, "grace_minutes": 30}, 201)
        types = {t["code"]: t["unit_type_id"] for t in await gm.get("/asset-types")}
    r = await gm.post("/units", {"property_id": await property_id(gm, "P1"), "unit_type_id": types["CAR"], "code": f"CAR-{uuid.uuid4().hex[:6].upper()}", "size": "1", "base_price": "40", "default_deposit": "0",
                                 "attributes": {"plate_no": "2AB-1234", "serial_no": "VIN123", "model": "Prius", "insurance_expiry": str(date.today() + timedelta(days=insured))}}, 201)
    uid = r.json()["data"]["id"]
    await gm.post(f"/units/{uid}/status", {"to_status": "AVAILABLE", "reason": "Ready"}, 200)
    return uid


async def book(unit: str, tenant: str, start: float, end: float, expect: int = 201, **extra):
    return await (await As.user("rentoff")).post("/asset-bookings", {"unit_id": unit, "tenant_id": tenant, "start_at": at(start), "end_at": at(end), "rate": "40", **extra}, expect)


async def test_mileage_above_the_limit():  # AT-AST-01
    unit, t, ins, acct = await car(), await new_tenant(), await As.user("inspector"), await As.user("accountant")
    b = (await book(unit, t, 1, 49, daily_limit="200", overage_rate="0.15", late_rate="5", deposit="100")).json()["data"]
    assert b["expected_rent"] == "80.00"
    out = {"reading": "10000", "fuel_pct": 90, "condition": "GOOD"}
    assert code(await ins.post(f"/asset-bookings/{b['id']}/check-out", out, 409)) == "DEPOSIT_REQUIRED"
    await pay(acct, t, "100")
    assert code(await ins.post(f"/asset-bookings/{b['id']}/check-out", {"condition": "GOOD"}, 422)) == "READING_REQUIRED"
    await ins.post(f"/asset-bookings/{b['id']}/check-out", out, 200)
    assert (await ins.get(f"/units/{unit}"))["status"] == "OCCUPIED"
    async with AsyncSessionLocal() as db:  # two days pass; back 3 hours and 10 minutes late
        from app.models.asset import UsageReading
        await db.execute(update(AssetBooking).where(AssetBooking.id == uuid.UUID(b["id"])).values(start_at=NOW - timedelta(hours=51, minutes=10), end_at=NOW - timedelta(hours=3, minutes=10)))
        await db.execute(update(UsageReading).where(UsageReading.booking_id == uuid.UUID(b["id"])).values(taken_at=NOW - timedelta(hours=51)))
        await db.commit()
    assert [x["id"] for x in await (await As.user("rentoff")).get("/asset-bookings?late=true")] == [b["id"]]
    back = {"taken_at": at(0), "reading": "10550", "fuel_pct": 40, "condition": "GOOD", "charges": [{"charge_code": "FUEL", "description": "Half a tank", "amount": "20"}]}
    assert code(await ins.post(f"/asset-bookings/{b['id']}/check-in", {**back, "reading": "9999"}, 422)) == "READING_TOO_LOW"
    r = (await ins.post(f"/asset-bookings/{b['id']}/check-in", back, 200)).json()["data"]
    got = {c["charge_code"]: Decimal(str(c["amount"])) for c in r["charges"]}
    assert got == {"RENT": Decimal("80"), "USAGE": Decimal("22.50"), "LATE_RETURN": Decimal("20"), "FUEL": Decimal("20")}
    assert "150 km" in next(c["description"] for c in r["charges"] if c["charge_code"] == "USAGE")
    i = await acct.get(f"/invoices/{r['invoice_id']}")
    assert (i["status"], i["total"]) == ("DRAFT", "142.50")
    await acct.post(f"/invoices/{r['invoice_id']}/issue", {}, 200)
    d = await (await As.user("rentoff")).get(f"/asset-bookings/{b['id']}")
    assert (d["status"], len(d["readings"]), (await ins.get(f"/units/{unit}"))["status"]) == ("RETURNED", 2, "AVAILABLE")


async def test_no_double_booking():
    unit, t = await car(), await new_tenant()
    rs = await asyncio.gather(*(book(unit, t, 24, 48, expect=None) for _ in range(2)))
    assert sorted(r.status_code for r in rs) == [201, 409]
    assert code(await book(unit, t, 48.5, 60, 409)) == "UNIT_NOT_AVAILABLE"  # inside the hour between two rentals
    b = (await book(unit, t, 49, 60)).json()["data"]
    off = await As.user("rentoff")
    assert code(await off.post(f"/asset-bookings/{b['id']}/extend", {"end_at": at(50)}, 422)) == "INVALID_DATES"
    await off.post(f"/asset-bookings/{b['id']}/extend", {"end_at": at(72)}, 200)
    await book(unit, t, 70, 80, 409)
    await off.post(f"/asset-bookings/{b['id']}/cancel", {"reason": "Plans changed"}, 200)
    await book(unit, t, 70, 80)
    # an ordinary agreement cannot take a vehicle
    aid = (await off.post("/agreements", await draft_body(off, {unit: "600"}, date.today() + timedelta(days=30), date.today() + timedelta(days=394)))).json()
    if "data" in aid:
        assert code(await off.post(f"/agreements/{aid['data']['id']}/submit", {})) == "USE_BOOKING"
    else:
        assert aid["error"]["code"] == "USE_BOOKING"


async def test_expired_documents_and_damage_block():
    unit, t = await car(insured=5), await new_tenant()
    assert code(await book(unit, t, 24, 24 * 7, 409)) == "DOCUMENT_EXPIRED"
    b = (await book(unit, t, 1, 24)).json()["data"]
    from app.services.asset_service import remind_documents
    async with AsyncSessionLocal() as db:
        n = await remind_documents(db)
        assert n > 0 and await remind_documents(db) == 0
    ins = await As.user("inspector")
    await ins.post(f"/asset-bookings/{b['id']}/check-out", {"reading": "5", "condition": "GOOD"}, 200)
    await asyncio.sleep(1.1)
    assert code(await ins.post(f"/asset-bookings/{b['id']}/check-in", {"reading": "9", "condition": "DAMAGED"}, 422)) == "REMARKS_REQUIRED"
    await ins.post(f"/asset-bookings/{b['id']}/check-in", {"reading": "9", "condition": "DAMAGED", "remarks": "Broken mirror"}, 200)
    assert (await ins.get(f"/units/{unit}"))["status"] == "UNDER_MAINTENANCE"
    assert code(await book(unit, t, 30, 40, 409)) == "UNIT_NOT_AVAILABLE"


async def test_the_module_can_be_off():
    await (await As.user("sysadmin")).put("/settings/options", {"assets_enabled": False}, 200)
    await (await As.user("gm")).get("/asset-types", 404)
