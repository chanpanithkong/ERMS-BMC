"""Utilities: worked examples U1-U8, readings, corrections, prices, shared costs, billing (AC-12)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.services.utility_calc import charge, check_tiers, split
from tests.conftest import As, active, code, draft_body, make_unit, new_tenant_code, property_id

pytestmark = pytest.mark.asyncio(loop_scope="session")
TIERS = [{"upto": "10", "price": "0.30"}, {"upto": "20", "price": "0.45"}, {"upto": None, "price": "0.60"}]


def test_worked_examples():
    assert charge("FLAT", D("0.20"), [], D(0), D(180))[0] == D("36.00")
    assert charge("TIERED", D(0), TIERS, D(0), D(23))[0] == D("9.30")
    assert charge("FLAT", D(820), [], D(0), D(180), 0)[0] == D(147600)
    assert charge("FLAT", D("0.20"), [], D(5), D(3))[0] == D("5.00")
    assert split(D(100), [("A", D(1)), ("B", D(1)), ("C", D(1))]) == [D("33.34"), D("33.33"), D("33.33")]
    assert split(D(250), [("A", D(120)), ("B", D(80)), ("C", D(50))]) == [D(120), D(80), D(50)]
    assert split(D(90), [("A", D(30)), ("B", D(15))]) == [D(60), D(30)]
    assert check_tiers(TIERS) and not check_tiers(TIERS[:2]) and not check_tiers([TIERS[1], TIERS[0], TIERS[2]])


def first_of_month(back: int = 0) -> date:
    d = date.today().replace(day=1)
    for _ in range(back):
        d = (d - timedelta(days=1)).replace(day=1)
    return d


async def tenancy(rent: str = "600", prop: str = "P1") -> tuple[str, str]:
    """An active agreement since three months ago whose tenant has moved in, without the paper work of the move-in."""
    from app.core.database import AsyncSessionLocal
    from app.models.agreement import AgreementUnit
    from sqlalchemy import update
    off = await As.user("rentoff")
    unit = await make_unit(f"U-{uuid.uuid4().hex[:6].upper()}", prop=prop, price=rent)
    start = first_of_month(3)
    aid = await active(await draft_body(off, {unit: rent}, start, start.replace(year=start.year + 1) - timedelta(days=1), prop=prop, tenant=(await new_tenant_code())[1]))
    async with AsyncSessionLocal() as db:
        await db.execute(update(AgreementUnit).where(AgreementUnit.agreement_id == uuid.UUID(aid)).values(moved_in_on=start))
        await db.commit()
    return aid, unit


async def types(user: As) -> dict:
    return {t["code"]: t["id"] for t in await user.get("/utilities/types")}


async def meter(user: As, unit: str, opening: str, kind: str = "ELECTRICITY", prop: str = "P1", on: date | None = None, **extra) -> dict:
    r = await user.post("/utilities/meters", {"property_id": await property_id(user, prop), "unit_id": unit, "utility_type_id": (await types(user))[kind], "meter_no": f"M-{uuid.uuid4().hex[:8]}", "installed_on": str(on or first_of_month(3)), "opening_reading": opening, **extra}, 201)
    return r.json()["data"]


async def read(user: As, meter_id: str, value: str, on: date, expect: int = 201, **extra):
    r = await user.post("/meter-readings", {"readings": [{"meter_id": meter_id, "value": value, "reading_date": str(on), **extra}]}, expect)
    return r.json()["data"]["readings"][0] if expect == 201 else r


async def decide(user: As, entity_type: str, entity_id: str, approve: bool = True, expect: int = 200):
    from app.core.database import AsyncSessionLocal
    from app.models.auth import ApprovalRequest
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        rid = (await db.execute(select(ApprovalRequest.id).where(ApprovalRequest.entity_type == entity_type, ApprovalRequest.entity_id == entity_id, ApprovalRequest.status == "PENDING"))).scalar_one()
    return await user.post(f"/approvals/{rid}/{'approve' if approve else 'reject'}", {"comment": "Checked"}, expect)


async def utility_run(user: As, prop: str = "P1", month: date | None = None) -> dict:
    company = next(p["company_id"] for p in await user.get("/properties?page_size=200") if p["code"] == prop)
    return (await user.post("/billing-runs", {"period": str(month or date.today()), "company_id": company, "property_id": await property_id(user, prop), "kind": "UTILITY"}, 201)).json()["data"]


def of(run: dict, aid: str) -> list:
    return [c for c in run["candidates"] if c["agreement_id"] == aid]


@pytest.mark.asyncio(loop_scope="session")
async def test_reading_rules_and_billing_once(client):
    acct = await As.user("accountant")
    aid, unit = await tenancy()
    m = await meter(acct, unit, "1250")
    r = await read(acct, m["id"], "1180", first_of_month(), 422)
    assert code(r) == "READING_BELOW_PREVIOUS" and r.json()["error"]["details"]["options"]
    done = await read(acct, m["id"], "1430", first_of_month())
    assert done["consumption"] == "180" and done["flags"] == []
    assert code(await read(acct, m["id"], "1500", first_of_month(), 422)) == "READING_DATE_ORDER"

    run = await utility_run(acct)
    [c] = of(run, aid)
    assert c["total"] == "36.00" and "180 x 0.2 = 36.00" in c["lines"][0]["description"]
    # the rent run carries the same line on the monthly invoice
    company = next(p["company_id"] for p in await acct.get("/properties?page_size=200") if p["code"] == "P1")
    rent = (await acct.post("/billing-runs", {"period": str(date.today()), "company_id": company, "property_id": await property_id(acct, "P1")}, 201)).json()["data"]
    lines = [x for k in of(rent, aid) for x in k["lines"]]
    assert {x["charge_code"] for x in lines} == {"RENT", "ELECTRICITY"}

    made = (await acct.post(f"/billing-runs/{run['id']}/commit", {}, 200)).json()["data"]
    inv = next(i for i in await acct.get(f"/invoices?agreement_id={aid}") if i["invoice_type"] == "UTILITY")
    assert inv["total"] == "36.00" and any(x["id"] == inv["id"] for x in made["created"])
    assert of(await utility_run(acct), aid) == []  # never twice
    assert (await acct.get(f"/agreements/{aid}/utilities"))["bills"][0]["consumption"] == "180.000"
    # cancelling gives the reading back
    await acct.post(f"/invoices/{inv['id']}/cancel", {"reason": "Wrong run"}, 200)
    if (await acct.get(f"/invoices/{inv['id']}"))["status"] != "CANCELLED":
        await decide(await As.user("gm"), "Invoice", inv["id"])
    assert of(await utility_run(acct), aid)[0]["total"] == "36.00"


@pytest.mark.asyncio(loop_scope="session")
async def test_replacement_rollover_estimate_and_flags(client):
    acct, mgr = await As.user("accountant"), await As.user("propmgr")
    aid, unit = await tenancy()
    m = await meter(acct, unit, "900", max_value="99999")
    new = (await acct.post(f"/utilities/meters/{m['id']}/replace", {"closing_reading": "960", "replaced_on": str(first_of_month(1)), "meter_no": "NEW-" + m["meter_no"], "opening_reading": "0", "max_value": "999", "reason": "Display broken"}, 201)).json()["data"]
    await read(acct, new["id"], "75", first_of_month())
    assert of(await utility_run(acct), aid)[0]["lines"][0]["description"].startswith("Electricity") and "135 kWh" in of(await utility_run(acct), aid)[0]["lines"][0]["description"]
    high = await read(acct, new["id"], "900", date.today()) if date.today().day > 1 else None
    if high:
        assert high["flags"] == ["HIGH"]
        run = await utility_run(acct)
        assert of(run, aid) == [] and any(x["code"] == "READING_NEEDS_REVIEW" for x in run["excluded"] if x["agreement_id"] == aid)
        await acct.post(f"/meter-readings/{high['id']}/review", {"value": "900", "reason": "New air conditioners"}, 200)
        assert "960 kWh" in of(await utility_run(acct), aid)[0]["lines"][0]["description"]
    # rollover 990 -> 15 on a three-digit meter uses 25, after approval by someone else
    other = await meter(acct, unit, "990", "WATER", max_value="999")
    r = await read(acct, other["id"], "15", first_of_month(), kind="ROLLOVER", reason="Passed 999")
    assert r["consumption"] == "25" and r["status"] == "PENDING"
    assert all("WATER" != x["charge_code"] for c in of(await utility_run(acct), aid) for x in c["lines"])
    await decide(mgr, "MeterReading", r["id"])
    if date.today().day > 1:
        e = (await acct.post("/meter-readings/estimate", {"meter_id": other["id"], "reading_date": str(date.today()), "reason": "No access"}, 201)).json()["data"]
        assert e["status"] == "PENDING" and e["consumption"] == "25"
        await decide(mgr, "MeterReading", e["id"])


@pytest.mark.asyncio(loop_scope="session")
async def test_correction_after_billing_makes_a_credit_note(client):
    acct, mgr = await As.user("accountant"), await As.user("propmgr")
    aid, unit = await tenancy()
    m = await meter(acct, unit, "100")
    r = await read(acct, m["id"], "300", first_of_month())
    run = await utility_run(acct)
    await acct.post(f"/billing-runs/{run['id']}/commit", {}, 200)
    inv = next(i for i in await acct.get(f"/invoices?agreement_id={aid}") if i["invoice_type"] == "UTILITY")
    assert inv["total"] == "40.00"
    await acct.post(f"/meter-readings/{r['id']}/correct", {"value": "280", "reason": "Misread"}, 201)
    assert code(await decide(acct, "MeterReading", r["id"], expect=403)) in ("SOD_VIOLATION", "ERR_PERMISSION_DENIED", "APPROVAL_REQUIRED")
    await decide(mgr, "MeterReading", r["id"])
    notes = [n for n in await acct.get("/credit-notes?page_size=200") if n["invoice_id"] == inv["id"]]
    assert [n["total"] for n in notes] == ["4.00"]
    history = (await acct.get(f"/utilities/meters/{m['id']}"))["readings"]
    assert {(x["value"], x["status"], x["version_no"]) for x in history if x["kind"] == "REGULAR"} == {("300.000", "CORRECTED", 1), ("280.000", "VALID", 2)}
    now = next(x for x in history if x["status"] == "VALID" and x["kind"] == "REGULAR")
    await acct.post(f"/meter-readings/{now['id']}/correct", {"value": "330", "reason": "Second look"}, 201)
    await decide(mgr, "MeterReading", now["id"])
    extra = [i for i in await acct.get(f"/invoices?agreement_id={aid}") if i["status"] == "DRAFT" and i["id"] != inv["id"]]
    assert [i["total"] for i in extra] == ["10.00"]  # 46.00 in all, 36.00 billed after the credit
    assert (await acct.get("/accounting/reconciliation"))["balanced"]


@pytest.mark.asyncio(loop_scope="session")
async def test_prices_need_approval_and_a_date(client):
    acct, gm = await As.user("accountant"), await As.user("gm")
    aid, unit = await tenancy(prop="P3")
    m = await meter(acct, unit, "0", "WATER", prop="P3")
    await read(acct, m["id"], "23", first_of_month())
    assert of(await utility_run(acct, "P3"), aid)[0]["total"] == "9.30"
    pid = await property_id(acct, "P3")
    company = next(p["company_id"] for p in await acct.get("/properties?page_size=200") if p["code"] == "P3")
    body = {"company_id": company, "property_id": pid, "utility_type_id": (await types(acct))["WATER"], "method": "FLAT", "currency": "KHR", "price": "4100", "effective_from": str(first_of_month(1)), "source_reference": "Supplier letter 12"}
    rate = (await acct.post("/utility-rates", body, 201)).json()["data"]
    assert of(await utility_run(acct, "P3"), aid)[0]["total"] == "9.30"  # not approved yet
    await decide(gm, "UtilityRate", rate["id"])
    assert of(await utility_run(acct, "P3"), aid)[0]["total"] == "23.00"  # 23 x 4,100 KHR at 4,100
    assert (await acct.post("/utility-rates", {**body, "method": "TIERED", "tiers": TIERS[:2]})).status_code == 422
    # a fixed monthly service of the agreement
    await acct.put(f"/agreements/{aid}/utilities", {"unit_id": unit, "utility_type_id": (await types(acct))["INTERNET"], "arrangement": "FIXED"}, 200)
    assert {(x["charge_code"], x["amount"]) for c in of(await utility_run(acct, "P3"), aid) for x in c["lines"]} == {("WATER", "23.00"), ("INTERNET", "15.00")}


@pytest.mark.asyncio(loop_scope="session")
async def test_shared_cost(client):
    acct, mgr = await As.user("accountant"), await As.user("propmgr")
    (a1, u1), (a2, u2) = await tenancy(), await tenancy()
    empty = await make_unit(f"U-{uuid.uuid4().hex[:6].upper()}")
    start = first_of_month(1)
    end = first_of_month() - timedelta(days=1)
    body = {"property_id": await property_id(acct, "P1"), "utility_type_id": (await types(acct))["SHARED"], "description": "Lift electricity", "period_start": str(start), "period_end": str(end), "amount": "100", "currency": "USD", "basis": "UNIT_COUNT", "unit_ids": [u1, u2, empty]}
    pool = (await acct.post("/shared-costs", body, 201)).json()["data"]
    seen = await acct.get(f"/shared-costs/{pool['id']}")
    assert sorted(x["amount"] for x in seen["shares"]) == ["33.33", "33.33", "33.34"] and sum(x["agreement_id"] is None for x in seen["shares"]) == 1
    await acct.post(f"/shared-costs/{pool['id']}/allocate", expect=200)
    assert of(await utility_run(acct), a1) == []
    await decide(mgr, "SharedCostPool", pool["id"])
    got = D(of(await utility_run(acct), a1)[0]["total"]) + D(of(await utility_run(acct), a2)[0]["total"])
    vacant = next(D(x["amount"]) for x in (await acct.get(f"/shared-costs/{pool['id']}"))["shares"] if x["agreement_id"] is None)
    assert got + vacant == 100
    assert (await acct.get("/accounting/reconciliation"))["balanced"]  # the supplier's 100.00 is an open payable
    p2 = (await acct.post("/shared-costs", {**body, "vacant_policy": "REDISTRIBUTE", "basis": "AREA"}, 201)).json()["data"]
    assert [x["amount"] for x in (await acct.get(f"/shared-costs/{p2['id']}"))["shares"]] == ["50.00", "50.00"]


@pytest.mark.asyncio(loop_scope="session")
async def test_import_scope_and_roles(client):
    acct = await As.user("accountant")
    aid, unit = await tenancy()
    m = await meter(acct, unit, "10")
    text = f"property_code,meter_no,reading_date,value\r\nP1,{m['meter_no']},{first_of_month()},60\r\nP1,NOPE,{first_of_month()},5\r\n"
    r = (await acct.req("POST", "/meter-readings/import", 200, data={"commit": "true"}, files={"file": ("r.csv", text.encode(), "text/csv")})).json()["data"]
    assert (r["valid"], r["invalid"], r["imported"]) == (1, 1, 0), r
    good = text.rsplit("P1,NOPE", 1)[0]
    r = (await acct.req("POST", "/meter-readings/import", 200, data={"commit": "true"}, files={"file": ("r.csv", good.encode(), "text/csv")})).json()["data"]
    assert r["imported"] == 1, r
    assert r["rows"][0]["consumption"] == "50"
    inspector = await As.user("inspector")
    await inspector.get("/meter-readings")
    assert (await inspector.post("/utility-rates", {})).status_code == 403
    for name in ("viewer", "cashier"):
        assert (await (await As.user(name)).post("/meter-readings", {"readings": []})).status_code == 403
