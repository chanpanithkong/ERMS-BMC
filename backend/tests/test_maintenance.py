"""Maintenance: AT-MNT-01/02, AT-MNT-101..109, WF-11."""
import uuid
from datetime import date, timedelta

import pytest

from tests.conftest import As, code, make_unit, new_user, property_id
from tests.test_utilities import decide, tenancy

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()
SOON = str(TODAY + timedelta(days=5))


async def ask(user: As, unit: str | None = None, **extra) -> str:
    cat = (await user.get("/maintenance/options"))["categories"][0]["id"]
    r = await user.post("/maintenance/requests", {"property_id": await property_id(user, "P1"), "unit_id": unit, "category_id": cat, "title": "Leaking tap", "description": "Water under the sink", **extra}, 201)
    return r.json()["data"]["id"]


async def approved(unit: str | None, cost: str, **review) -> str:
    rid = await ask(await As.user("rentoff"), unit)
    mgr = await As.user("propmgr")
    await mgr.post(f"/maintenance/requests/{rid}/review", {"responsibility": "LANDLORD", "estimated_cost": cost, **review}, 200)
    assert (await mgr.post(f"/maintenance/requests/{rid}/approve", {}, 200)).json()["data"]["status"] == "APPROVED"
    return rid


async def repaired(rid: str, labour: str, materials: list | None = None) -> str:
    mgr, tech = await As.user("propmgr"), await As.user("maint")
    wid = (await mgr.post(f"/maintenance/requests/{rid}/work-orders", {"assignee_id": tech.me["id"], "due_date": SOON, "visit_on": SOON, "visit_time": "09:00"}, 201)).json()["data"]["id"]
    await tech.post(f"/maintenance/work-orders/{wid}/status", {"to_status": "IN_PROGRESS"}, 200)
    w = await tech.get(f"/maintenance/work-orders/{wid}")
    await tech.patch(f"/maintenance/work-orders/{wid}", {"labour_cost": labour, "materials": materials or []}, w["row_version"], 200)
    await tech.post(f"/maintenance/work-orders/{wid}/status", {"to_status": "COMPLETED", "note": "New washer"}, 200)
    return wid


async def test_above_the_limit_goes_to_the_gm():  # AT-MNT-01, TC-MNT-001
    off, mgr, gm = await As.user("rentoff"), await As.user("propmgr"), await As.user("gm")
    rid = await ask(off)
    assert code(await mgr.post(f"/maintenance/requests/{rid}/work-orders", {"assignee_id": mgr.me["id"], "due_date": SOON}, 409)) == "INVALID_STATE_TRANSITION"
    await mgr.post(f"/maintenance/requests/{rid}/review", {"responsibility": "LANDLORD", "estimated_cost": "450"}, 200)
    d = (await mgr.post(f"/maintenance/requests/{rid}/approve", {}, 200)).json()["data"]
    assert (d["outcome"], d["approver_roles"], d["status"]) == ("ROUTED", ["GM"], "UNDER_REVIEW")
    assert (await gm.post(f"/maintenance/requests/{rid}/approve", {}, 200)).json()["data"]["status"] == "APPROVED"
    r = await gm.get(f"/maintenance/requests/{rid}")
    assert (r["approved_cost"], [h["to_status"] for h in r["history"]]) == ("450.00", ["SUBMITTED", "UNDER_REVIEW", "APPROVED"])
    # whoever asked for the repair does not approve it
    own = await ask(mgr)
    await mgr.post(f"/maintenance/requests/{own}/review", {"responsibility": "LANDLORD", "estimated_cost": "10"}, 200)
    assert code(await mgr.post(f"/maintenance/requests/{own}/approve", {}, 403)) == "SOD_VIOLATION"
    assert (await gm.post(f"/maintenance/requests/{own}/approve", {"decision": "REJECT", "comment": "Not needed"}, 200)).json()["data"]["status"] == "REJECTED"


async def test_tenant_repair_is_charged_on():  # AT-MNT-02
    aid, unit = await tenancy()
    acct, mgr, ins, tech = await As.user("accountant"), await As.user("propmgr"), await As.user("inspector"), await As.user("maint")
    rid = await approved(unit, "80", responsibility="TENANT", responsibility_basis="Clause 7: damage by the tenant")
    wid = await repaired(rid, "50", [{"description": "Tap", "quantity": "2", "unit_cost": "15"}])
    assert code(await tech.post(f"/maintenance/work-orders/{wid}/verify", {"passed": True}, 403)) == "ERR_PERMISSION_DENIED"
    assert code(await ins.post(f"/maintenance/work-orders/{wid}/verify", {"passed": False}, 422)) == "REASON_REQUIRED"
    await ins.post(f"/maintenance/work-orders/{wid}/verify", {"passed": False, "note": "Still dripping"}, 200)
    assert (await mgr.get(f"/maintenance/requests/{rid}"))["status"] == "IN_PROGRESS"
    await tech.post(f"/maintenance/work-orders/{wid}/status", {"to_status": "COMPLETED", "note": "Replaced again"}, 200)
    assert (await ins.post(f"/maintenance/work-orders/{wid}/verify", {"passed": True}, 200)).json()["data"]["request_status"] == "VERIFIED"
    d = (await acct.post(f"/maintenance/requests/{rid}/finalize", {"expense_date": str(TODAY)}, 200)).json()["data"]
    assert (d["actual_cost"], d["tenant_charge"]) == ("80.00", "80.00")
    assert code(await acct.post(f"/maintenance/requests/{rid}/finalize", {"expense_date": str(TODAY)}, 409)) == "COSTS_FINAL"
    await decide(mgr, "MaintenanceRequest", rid)
    r = await acct.get(f"/maintenance/requests/{rid}")
    inv = await acct.get(f"/invoices/{r['tenant_invoice_id']}")
    assert (inv["total"], inv["status"], inv["agreement_id"], r["tenant_charge_status"]) == ("80.00", "DRAFT", aid, "APPROVED")
    from tests.test_payments import balanced
    await balanced()


async def test_cost_overrun_needs_a_new_approval():
    acct, gm, mgr = await As.user("accountant"), await As.user("gm"), await As.user("propmgr")
    fine = await approved(None, "100")
    await repaired(fine, "110")  # exactly 10 % more
    await acct.post(f"/maintenance/requests/{fine}/finalize", {"expense_date": str(TODAY)}, 200)
    rid = await approved(None, "100")
    await repaired(rid, "110.01")
    assert code(await acct.post(f"/maintenance/requests/{rid}/finalize", {"expense_date": str(TODAY)}, 409)) == "REQUEST_PENDING"
    await decide(gm, "MaintenanceRequest", rid, approve=False)
    assert code(await acct.post(f"/maintenance/requests/{rid}/finalize", {"expense_date": str(TODAY)}, 409)) == "COST_NOT_APPROVED"
    w = (await mgr.get(f"/maintenance/requests/{rid}"))["work_orders"][0]
    await mgr.patch(f"/maintenance/work-orders/{w['id']}", {"labour_cost": "105"}, w["row_version"], 200)
    await acct.post(f"/maintenance/requests/{rid}/finalize", {"expense_date": str(TODAY)}, 200)


async def test_emergency_starts_before_approval_and_is_chased():
    from datetime import datetime, timezone
    from sqlalchemy import update
    from app.core.database import AsyncSessionLocal
    from app.models.maintenance import MaintenanceRequest
    from app.services.maintenance_service import run_maintenance_jobs
    off, mgr, gm, tech = await As.user("rentoff"), await As.user("propmgr"), await As.user("gm"), await As.user("maint")
    rid = await ask(off, is_emergency=True, title="Burst pipe")
    wid = (await mgr.post(f"/maintenance/requests/{rid}/work-orders", {"assignee_id": tech.me["id"], "due_date": str(TODAY)}, 201)).json()["data"]["id"]
    await tech.post(f"/maintenance/work-orders/{wid}/status", {"to_status": "IN_PROGRESS"}, 200)
    assert code(await tech.post(f"/maintenance/work-orders/{wid}/status", {"to_status": "AWAITING_PARTS"}, 422)) == "DATE_REQUIRED"
    assert (await tech.post(f"/maintenance/work-orders/{wid}/status", {"to_status": "AWAITING_PARTS", "parts_expected_on": SOON}, 200)).json()["data"]["request_status"] == "AWAITING_PARTS"
    async with AsyncSessionLocal() as db:
        await db.execute(update(MaintenanceRequest).where(MaintenanceRequest.id == uuid.UUID(rid)).values(emergency_since=datetime.now(timezone.utc) - timedelta(hours=25)))
        await db.commit()
        assert (await run_maintenance_jobs(db))["emergencies"] == 1
        assert (await run_maintenance_jobs(db))["emergencies"] == 0
    assert any("Emergency" in n["title"] for n in (await gm.get("/notifications?page_size=100"))["items"])
    await mgr.post(f"/maintenance/requests/{rid}/review", {"responsibility": "LANDLORD", "estimated_cost": "200"}, 200)
    await mgr.post(f"/maintenance/requests/{rid}/approve", {}, 200)
    r = await mgr.get(f"/maintenance/requests/{rid}")
    assert (r["status"], r["approved_cost"]) == ("AWAITING_PARTS", "200.00")


async def test_schedule_contractor_history_scope():
    from sqlalchemy import update
    from app.core.database import AsyncSessionLocal
    from app.models.maintenance import MaintenanceSchedule
    from app.services.maintenance_service import add_months, run_maintenance_jobs
    assert add_months(date(2027, 1, 31), 1) == date(2027, 2, 28) and add_months(date(2026, 12, 15), 12) == date(2027, 12, 15)
    mgr, unit = await As.user("propmgr"), await make_unit("MN-1")
    cat = (await mgr.get("/maintenance/options"))["categories"][0]["id"]
    sid = (await mgr.post("/maintenance/schedules", {"property_id": await property_id(mgr, "P1"), "unit_id": unit, "category_id": cat, "title": "Air conditioner service", "every_months": 3, "next_due": str(TODAY), "estimated_cost": "40"}, 201)).json()["data"]["id"]
    async with AsyncSessionLocal() as db:
        assert (await run_maintenance_jobs(db))["scheduled"] == 1
        assert (await run_maintenance_jobs(db))["scheduled"] == 0
    history = await mgr.get(f"/maintenance/requests?unit_id={unit}")
    assert [(r["title"], r["source"], r["estimated_cost"]) for r in history] == [("Air conditioner service", "SCHEDULE", "40.00")]
    assert next(s for s in await mgr.get("/maintenance/schedules?page_size=200") if s["id"] == sid)["next_due"] == str(add_months(TODAY, 3))
    async with AsyncSessionLocal() as db:
        await db.execute(update(MaintenanceSchedule).where(MaintenanceSchedule.id == uuid.UUID(sid)).values(is_active=False))
        await db.commit()
    body = {"name": f"Cool Air {uuid.uuid4().hex[:5]}", "services": "Air conditioning", "phone": "012 345 678", "email": "service@example.com"}
    cid = (await mgr.post("/contractors", body, 201)).json()["data"]["id"]
    assert code(await mgr.post("/contractors", body, 409)) == "DUPLICATE_NAME"
    rid = history[0]["id"]
    await mgr.post(f"/maintenance/requests/{rid}/review", {"responsibility": "LANDLORD", "estimated_cost": "40"}, 200)
    await (await As.user("gm")).post(f"/maintenance/requests/{rid}/approve", {}, 200)
    await mgr.post(f"/maintenance/requests/{rid}/work-orders", {"due_date": SOON}, 422)
    wid = (await mgr.post(f"/maintenance/requests/{rid}/work-orders", {"contractor_id": cid, "due_date": SOON}, 201)).json()["data"]["id"]
    assert next(c for c in await mgr.get("/contractors?page_size=200") if c["id"] == cid)["open_orders"] == 1
    assert code(await (await As.user("maint")).post(f"/maintenance/work-orders/{wid}/status", {"to_status": "IN_PROGRESS"}, 403)) == "ERR_PERMISSION_DENIED"
    assert code(await mgr.post(f"/maintenance/work-orders/{wid}/cancel", {"reason": "No"}, 422)) and code(await mgr.post(f"/maintenance/work-orders/{wid}/cancel", {"reason": "Not needed"}, 409)) == "LAST_WORK_ORDER"
    await mgr.post(f"/maintenance/requests/{rid}/cancel", {"reason": "Postponed"}, 200)
    admin = await As.user("sysadmin")
    branch = next(b["id"] for b in await admin.get("/branches") if b["code"] == "SR1")
    other = await new_user(f"mgr{uuid.uuid4().hex[:6]}", ["PROPMGR"], [{"scope_type": "BRANCH", "scope_id": branch}])
    await other.get(f"/maintenance/requests/{rid}", 404)
    await other.get(f"/maintenance/work-orders/{wid}", 404)
