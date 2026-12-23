"""Units: AT-PROP-02, 03, 103-110."""
from datetime import date, timedelta

import pytest

from tests.conftest import As, active, code, draft_body, make_unit, property_id

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()


async def test_register_attributes_and_status_history():
    mgr = await As.user("propmgr")
    types = {t["code"]: t["id"] for t in await mgr.get("/unit-types")}
    body = {"property_id": await property_id(mgr, "P1"), "unit_type_id": types["APARTMENT"], "code": "u-1", "size": "50", "base_price": "500", "attributes": {"bedrooms": "2"}}
    u = (await mgr.post("/units", body, 201)).json()["data"]
    assert (u["code"], u["status"]) == ("U-1", "UNAVAILABLE")
    assert code(await mgr.post("/units", body, 409)) == "DUPLICATE_CODE"
    r = await mgr.post(f"/units/{u['id']}/status", {"to_status": "AVAILABLE", "reason": "Ready"}, 422)
    assert code(r) == "ATTRIBUTES_REQUIRED" and r.json()["error"]["details"]["missing"] == ["Bathrooms"]
    assert code(await mgr.patch(f"/units/{u['id']}", {"attributes": {"bathrooms": "many"}}, u["row_version"], 422)) == "INVALID_ATTRIBUTE"
    assert code(await mgr.patch(f"/units/{u['id']}", {"attributes": {"pool": 1}}, u["row_version"], 422)) == "UNKNOWN_ATTRIBUTE"
    assert code(await mgr.patch(f"/units/{u['id']}", {"status": "AVAILABLE"}, u["row_version"], 422)) == "READ_ONLY_FIELD"
    await mgr.patch(f"/units/{u['id']}", {"attributes": {"bathrooms": 1}, "floor": "2"}, u["row_version"], 200)
    await mgr.post(f"/units/{u['id']}/status", {"to_status": "AVAILABLE", "reason": "Ready"}, 200)
    d = await mgr.get(f"/units/{u['id']}")
    assert [(h["from_status"], h["to_status"], h["username"]) for h in d["status_history"]] == [("UNAVAILABLE", "AVAILABLE", "propmgr"), (None, "UNAVAILABLE", "propmgr")]
    assert code(await mgr.patch(f"/units/{u['id']}", {"attributes": {"bathrooms": None}}, d["row_version"], 422)) == "ATTRIBUTES_REQUIRED"


async def test_invalid_transitions_and_maintenance():
    mgr, uid = await As.user("propmgr"), await make_unit("U-2")
    assert code(await mgr.post(f"/units/{uid}/status", {"to_status": "OCCUPIED", "reason": "Shortcut"}, 409)) == "INVALID_STATE_TRANSITION"
    await mgr.post(f"/units/{uid}/status", {"to_status": "UNDER_MAINTENANCE", "reason": "Painting"}, 200)
    assert code(await mgr.post(f"/units/{uid}/status", {"to_status": "OCCUPIED", "reason": "No tenant"}, 409)) == "INVALID_STATE_TRANSITION"
    await mgr.post(f"/units/{uid}/status", {"to_status": "AVAILABLE", "reason": "Done"}, 200)
    viewer = await As.user("viewer")
    await viewer.post(f"/units/{uid}/status", {"to_status": "UNDER_MAINTENANCE", "reason": "Nope"}, 403)


async def test_scope_of_units():  # AT-AUTH-01 with a unit
    owner, mgr = await As.user("owner"), await As.user("propmgr")
    shop = next(u for u in await owner.get("/units?page_size=200") if u["code"] == "S-01")
    await mgr.get(f"/units/{shop['id']}", 404)
    assert "S-01" not in [u["code"] for u in await mgr.get("/units?page_size=200")]
    assert any(e["entity_id"] == shop["id"] for e in await owner.get("/audit-logs?action=access.denied&page_size=200"))


async def test_retirement_needs_general_manager():  # AT-PROP-109
    mgr, gm, uid = await As.user("propmgr"), await As.user("gm"), await make_unit("U-3")
    r = (await mgr.post(f"/units/{uid}/status", {"to_status": "RETIRED", "reason": "Building sold"}, 200)).json()["data"]
    assert r["status"] == "AVAILABLE" and r["approval_request_id"]
    assert code(await mgr.post(f"/units/{uid}/status", {"to_status": "RETIRED", "reason": "Building sold"}, 409)) == "REQUEST_PENDING"
    await gm.post(f"/approvals/{r['approval_request_id']}/approve", {}, 200)
    u = await gm.get(f"/units/{uid}")
    assert u["status"] == "RETIRED"
    assert code(await gm.patch(f"/units/{uid}", {"floor": "9"}, u["row_version"], 409)) == "UNIT_RETIRED"


async def test_base_price_history_does_not_change_agreements():  # AT-PROP-03
    mgr, gm, uid = await As.user("propmgr"), await As.user("gm"), await make_unit("U-4")
    aid = await active(await draft_body(gm, {uid: "600"}, TODAY, TODAY + timedelta(days=364)))
    r = (await mgr.post(f"/units/{uid}/base-price", {"amount": "650", "effective_from": str(TODAY), "reason": "Market"}, 200)).json()["data"]
    assert r["base_price"] == "600.00"  # waits for approval
    await gm.post(f"/approvals/{r['approval_request_id']}/approve", {}, 200)
    await gm.post(f"/units/{uid}/base-price", {"amount": "700", "effective_from": str(TODAY + timedelta(days=30)), "reason": "Next season"}, 200)
    u = await gm.get(f"/units/{uid}")
    assert u["base_price"] == "650.00" and [p["amount"] for p in u["base_prices"]] == ["700.00", "650.00"]
    s = await gm.get(f"/agreements/{aid}/schedule")
    assert {b["items"][0]["full_amount"] for b in s["preview"]} == {"600.00"}
    assert code(await gm.post(f"/units/{uid}/base-price", {"amount": "1", "effective_from": "2020-01-01", "reason": "Past"}, 422)) == "INVALID_DATE"


async def test_availability_search():  # AT-PROP-105
    gm = await As.user("gm")
    free, taken = await make_unit("U-5", size="77"), await make_unit("U-6", size="77")
    start, end = TODAY + timedelta(days=100), TODAY + timedelta(days=200)
    off = await As.user("rentoff")
    aid = (await off.post("/agreements", await draft_body(off, {taken: "600"}, start, end), 201)).json()["data"]["id"]

    async def found(query=""):
        return {u["code"] for u in await gm.get(f"/units?available_from={start}&available_to={end}&min_size=77&max_size=77{query}")}

    assert await found() == {"U-5", "U-6"}  # D-05: a draft holds nothing
    await off.post(f"/agreements/{aid}/submit", {}, 200)
    assert await found() == {"U-5"}
    assert await found("&attr=bedrooms>=3") == set() and await found("&attr=bedrooms>=2&max_price=600") == {"U-5"}
    later = await gm.get(f"/units?available_from={end + timedelta(days=1)}&min_size=77&max_size=77")
    assert {u["code"] for u in later} == {"U-5", "U-6"}
    assert (await gm.get(f"/units/{taken}"))["status"] == "RESERVED" and (await gm.get(f"/units/{free}"))["status"] == "AVAILABLE"
    assert code(await gm.get("/units?attr=bad", 422)) == "INVALID_FILTER"


async def test_inventory():
    mgr, uid = await As.user("propmgr"), await make_unit("U-7")
    i = (await mgr.post(f"/units/{uid}/inventory", {"name_en": "Desk", "quantity": 2}, 201)).json()["data"]
    await mgr.put(f"/units/{uid}/inventory/{i['id']}", {"name_en": "Desk", "quantity": 1, "condition": "FAIR"}, 200)
    assert [(x["quantity"], x["condition"]) for x in (await mgr.get(f"/units/{uid}"))["inventory"]] == [(1, "FAIR")]
    await mgr.put(f"/units/{uid}/inventory/{i['id']}", {"name_en": "Desk", "is_active": False}, 200)
    assert (await mgr.get(f"/units/{uid}"))["inventory"] == []


async def test_import_preview_and_commit():  # AT-PROP-110
    mgr = await As.user("propmgr")
    head = "code,property_code,building_code,unit_type_code,size,base_price,attr:bedrooms,attr:bathrooms\n"

    async def send(text, commit=False, expect=200):
        return await mgr.req("POST", f"/units/import?commit={str(commit).lower()}", expect, files={"file": ("units.csv", text.encode("utf-8-sig"), "text/csv")})

    bad = head + "I-1,P1,A,APARTMENT,40,300,1,1\nI-1,P1,A,APARTMENT,40,300,1,1\nI-2,P2,,APARTMENT,40,300,1,1\nI-3,P1,,APARTMENT,-4,300,1,1\n"
    d = (await send(bad, True)).json()["data"]
    assert (d["valid"], d["invalid"], d["imported"]) == (1, 3, 0)
    assert [bool(r["errors"]) for r in d["rows"]] == [False, True, True, True]  # duplicate, out of scope, negative size
    assert not [u for u in await mgr.get("/units?q=I-1")]
    good = head + "I-1,P1,A,APARTMENT,40,300,1,1\nI-2,P1,B,APARTMENT,41,310,1,1\n"
    assert (await send(good)).json()["data"]["imported"] == 0
    assert not await mgr.get("/units?q=I-1")
    assert (await send(good, True)).json()["data"]["imported"] == 2
    assert [u["status"] for u in await mgr.get("/units?q=I-1")] == ["UNAVAILABLE"]
    assert code(await send("a,b\n1,2\n", expect=422)) == "INVALID_COLUMNS"
    await (await As.user("rentoff")).req("GET", "/units/import-template", 403)


async def test_unit_types_and_attributes():  # AT-PROP-104
    admin, mgr = await As.user("sysadmin"), await As.user("propmgr")
    t = (await admin.put("/unit-types", {"code": "STUDIO", "name_en": "Studio"}, 200)).json()["data"]
    await admin.put(f"/unit-types/{t['id']}/attributes", {"key": "view", "name_en": "View", "data_type": "CHOICE", "options": ["River", "City"], "required": True}, 200)
    await admin.put(f"/unit-types/{t['id']}/attributes", {"key": "bad", "name_en": "Bad", "data_type": "CHOICE"}, 422)
    await mgr.put("/unit-types", {"code": "X", "name_en": "Xx"}, 403)
    body = {"property_id": await property_id(mgr, "P1"), "unit_type_id": t["id"], "code": "ST-1", "size": "20", "base_price": "200"}
    assert code(await mgr.post("/units", {**body, "attributes": {"view": "Sea"}}, 422)) == "INVALID_ATTRIBUTE"
    await mgr.post("/units", {**body, "attributes": {"view": "River"}}, 201)
