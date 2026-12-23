"""Move-in: AT-INS-101..106, WF-04, AT-PROP-02."""
from datetime import date, timedelta

import pytest

from tests.conftest import PNG, As, active, code, draft_body, make_unit, signed, upload

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()
YEAR = TODAY + timedelta(days=364)


async def test_move_in_from_plan_to_occupied():
    off, ins, mgr, uid = await As.user("rentoff"), await As.user("inspector"), await As.user("propmgr"), await make_unit("M-1", electricity_meter="E-1")
    await mgr.post(f"/units/{uid}/inventory", {"name_en": "Bed", "quantity": 2}, 201)
    aid = await active(await draft_body(off, {uid: "600"}, TODAY, YEAR))
    assert any(x["unit_id"] == uid for x in (await off.get("/inspections/planning"))["units"])
    plan = {"agreement_id": aid, "unit_id": uid, "scheduled_on": str(TODAY), "scheduled_time": "09:30", "inspector_id": ins.me["id"]}
    iid = (await off.post("/inspections", plan, 201)).json()["data"]["id"]
    assert code(await off.post("/inspections", plan, 409)) == "INSPECTION_EXISTS"
    assert any("M-1" in n["title"] for n in (await ins.get("/notifications"))["items"])
    i = await ins.get(f"/inspections/{iid}")
    assert {"CONDITION", "QUANTITY", "READING", "KEYS", "ACKNOWLEDGEMENT"} == {m["code"] for m in i["missing"]}
    assert code(await ins.post(f"/inspections/{iid}/complete", expect=422)) == "CHECKLIST_INCOMPLETE"

    wall = next(x for x in i["items"] if x["name_en"] == "Walls and paint")
    body = {"items": [{"id": x["id"], "condition": "DAMAGED" if x is wall else "GOOD", **({"quantity": 2} if x["section"] == "INVENTORY" else {})} for x in i["items"]],
            "readings": [{"utility": "ELECTRICITY", "meter_no": "E-1", "reading": "1250.5", "read_on": str(TODAY)}],
            "keys": [{"key_type": "KEY", "description": "Front door", "quantity_issued": 2, "issued_on": str(TODAY)}], "move_in_date": str(TODAY)}
    await ins.patch(f"/inspections/{iid}", body, i["row_version"], 200)
    i = await ins.get(f"/inspections/{iid}")
    assert [m["code"] for m in i["missing"]] == ["PHOTO", "ACKNOWLEDGEMENT"] and i["missing"][0]["item_id"] == wall["id"]
    photo = await upload(ins, "INSPECTION", iid, "PHOTO", "wall.png", PNG, "image/png")
    await ins.post(f"/inspections/{iid}/photos", {"attachment_id": photo, "item_id": wall["id"]}, 201)
    sign = await upload(ins, "INSPECTION", iid, "INSPECTION", "signature.png", PNG, "image/png")
    ack = {"name": "Sok Pheakdey", "method": "SIGNATURE", "attachment_id": sign, "acknowledged_on": str(TODAY)}
    await ins.post(f"/inspections/{iid}/acknowledge", ack, 200)
    # a later change of the record takes the acknowledgement back
    i = await ins.get(f"/inspections/{iid}")
    await ins.patch(f"/inspections/{iid}", {"items": [{"id": wall["id"], "condition": "DAMAGED", "notes": "Crack, 10 cm"}]}, i["row_version"], 200)
    assert [m["code"] for m in (await ins.get(f"/inspections/{iid}"))["missing"]] == ["ACKNOWLEDGEMENT"]
    await ins.post(f"/inspections/{iid}/acknowledge", ack, 200)
    done = (await ins.post(f"/inspections/{iid}/complete", expect=200)).json()["data"]
    assert (done["status"], done["unit_status"]) == ("COMPLETED", "OCCUPIED")

    # BR-INS-002: locked, except for notes
    i = await ins.get(f"/inspections/{iid}")
    assert code(await ins.patch(f"/inspections/{iid}", {"remarks": "x"}, i["row_version"], 409)) == "INSPECTION_LOCKED"
    assert code(await upload(ins, "INSPECTION", iid, "PHOTO", "late.png", PNG, "image/png", 409)) == "DOCUMENT_LOCKED"
    assert code(await (await As.user("gm")).post(f"/documents/{photo}/delete", {"reason": "Remove"}, 409)) == "DOCUMENT_LOCKED"
    await ins.post(f"/inspections/{iid}/notes", {"body": "The crack is in the kitchen"}, 201)
    assert (await ins.get(f"/inspections/{iid}"))["notes"][0]["author"] == "inspector"
    assert (await ins.req("GET", f"/inspections/{iid}/report", 200)).content.startswith(b"%PDF")

    # AT-PROP-02
    assert code(await mgr.post(f"/units/{uid}/status", {"to_status": "AVAILABLE", "reason": "Shortcut"}, 409)) == "MOVE_OUT_INCOMPLETE"
    assert code(await off.post(f"/agreements/{aid}/amend", {"changes": {"remove_units": [uid]}, "effective_from": str(TODAY), "reason": "Remove"}, 409)) == "MOVE_OUT_INCOMPLETE"
    aud = await As.user("auditor")
    assert {"movein.completed"} <= {e["action"] for e in await aud.get(f"/audit-logs?entity_id={iid}&page_size=100")}
    u = await mgr.get(f"/units/{uid}")
    assert u["status_history"][0]["to_status"] == "OCCUPIED" and u["inspections"][0]["id"] == iid
    # maintenance and back to the tenant
    await mgr.post(f"/units/{uid}/status", {"to_status": "UNDER_MAINTENANCE", "reason": "Leak, tenant relocated"}, 200)
    await mgr.post(f"/units/{uid}/status", {"to_status": "OCCUPIED", "reason": "Repaired"}, 200)


async def test_unpaid_agreement_blocks_handover_and_scope():
    off, ins, uid = await As.user("rentoff"), await As.user("inspector"), await make_unit("M-2")
    aid = await signed(await draft_body(off, {uid: "600"}, TODAY, YEAR))
    iid = (await off.post("/inspections", {"agreement_id": aid, "unit_id": uid, "scheduled_on": str(TODAY)}, 201)).json()["data"]["id"]
    assert "AGREEMENT_NOT_ACTIVE" in {m["code"] for m in (await ins.get(f"/inspections/{iid}"))["missing"]}
    await (await As.user("viewer")).get(f"/inspections/{iid}", 403)
    await ins.post(f"/inspections/{iid}/cancel", {"reason": "Tenant is late"}, 200)
    assert code(await ins.post(f"/inspections/{iid}/complete", expect=409)) == "INVALID_STATE_TRANSITION"
    await off.post("/inspections", {"agreement_id": aid, "unit_id": uid, "scheduled_on": str(TODAY)}, 201)


async def test_checklist_per_unit_type():
    admin, off = await As.user("sysadmin"), await As.user("rentoff")
    shop = next(t["id"] for t in await off.get("/unit-types") if t["code"] == "ROOM")
    assert (await admin.get("/inspections/checklists"))
    await admin.post("/inspections/checklists", {"unit_type_id": shop, "area_en": "Room", "name_en": "Window screen", "sort_order": 1}, 201)
    uid = await make_unit("M-3", kind="ROOM", attributes={"max_occupancy": 2})
    aid = await active(await draft_body(off, {uid: "600"}, TODAY, YEAR))
    iid = (await off.post("/inspections", {"agreement_id": aid, "unit_id": uid, "scheduled_on": str(TODAY)}, 201)).json()["data"]["id"]
    assert [x["name_en"] for x in (await off.get(f"/inspections/{iid}"))["items"]] == ["Window screen"]
