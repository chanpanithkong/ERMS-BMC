"""Agreements, second half: AC-03, AC-04, AT-AGR-01..04, 101-110, TC-AGR-001/002, TC-SEC-001, AT-PRC-01."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.database import AsyncSessionLocal
from app.models.agreement import RentalAgreement
from app.services.agreement_service import run_agreement_jobs
from tests.conftest import As, active, code, draft_body, make_unit, new_user, property_id, tenant_ids

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()
YEAR = TODAY + timedelta(days=364)


async def test_validation_of_terms():
    off, uid = await As.user("rentoff"), await make_unit("G-7")
    ok = await draft_body(off, {uid: "600"}, TODAY, YEAR)

    async def refused(**change):
        return code(await off.post("/agreements", {**ok, **change}, 422))

    assert await refused(end_date=str(TODAY - timedelta(days=1))) == "INVALID_DATES"
    assert await refused(agreement_type="MONTH_TO_MONTH") == "END_DATE_NOT_ALLOWED"
    assert await refused(charges=[{"unit_id": uid, "charge_code": "RENT", "amount": "0"}]) == "RENT_REQUIRED"
    assert await refused(charges=[*ok["charges"], *ok["charges"]]) == "OVERLAPPING_CHARGES"
    assert await refused(charges=[{"charge_code": "GOLF", "amount": "5"}]) == "UNKNOWN_CHARGE"
    assert await refused(proration_method="DAILY_RATE") == "DAILY_RATE_REQUIRED"
    assert await refused(due_day=32) == "ERR_VALIDATION_FAILED"
    assert await refused(parties=[{**ok["parties"][0]}, {"tenant_id": (await tenant_ids(off))["T-00002"], "role": "PRIMARY"}]) == "ERR_VALIDATION_FAILED"
    d = (await off.post("/agreements", {**ok, "parties": [], "charges": [], "terms": {}}, 201)).json()["data"]
    assert d["missing"] == ["primary_tenant", "renewal_terms", "rent"]
    assert code(await off.post(f"/agreements/{d['id']}/submit", {}, 422)) == "REQUIRED_FIELDS"
    await off.post(f"/agreements/{d['id']}/cancel", {"reason": "Not needed"}, 200)
    assert code(await off.post(f"/agreements/{d['id']}/submit", {}, 409)) == "INVALID_STATE_TRANSITION"


async def test_special_terms_need_general_manager():  # AT-AGR-105
    off, mgr, uid = await As.user("rentoff"), await As.user("propmgr"), await make_unit("G-8")
    base = await draft_body(off, {uid: "600"}, TODAY, YEAR)

    async def why(**change):
        d = (await off.post("/agreements/preview", {**base, **change}, 200)).json()["data"]
        return d["reasons"], d["discount_pct"], d["approver_roles"][0]

    assert await why() == ([], "0", "PROPMGR")
    assert await why(deposit_required="100") == (["DEPOSIT_BELOW_DEFAULT"], "0", "GM")
    assert await why(rent_free=[{"start": str(TODAY), "end": str(TODAY + timedelta(days=14))}]) == (["RENT_FREE_PERIOD"], "0", "GM")
    assert (await why(end_date=str(TODAY + timedelta(days=1500))))[0] == ["LONG_TERM"]
    custom = {**base["charges"][0], "amount": "3600", "frequency": "MONTHS_6"}
    assert await why(charges=[custom]) == (["CUSTOM_BILLING_PERIOD"], "0", "GM")
    await off.post("/agreements/preview", {**base, "charges": [{**custom, "frequency": "MONTHS_61"}]}, 422)
    assert (await why(promotions=[{"start": str(TODAY), "end": str(TODAY + timedelta(days=30)), "method": "PERCENT", "value": "20"}]))[1] == "20.00"
    d = (await off.post("/agreements", {**base, "deposit_required": "100"}, 201)).json()["data"]
    await off.post(f"/agreements/{d['id']}/submit", {}, 200)
    await mgr.post(f"/agreements/{d['id']}/approve", {"decision": "APPROVE"}, 403)


async def test_return_and_cancel_release_the_unit():  # AT-AGR-108
    off, mgr, uid = await As.user("rentoff"), await As.user("propmgr"), await make_unit("G-9")
    body = await draft_body(off, {uid: "600"}, TODAY + timedelta(days=10), YEAR)
    aid = (await off.post("/agreements", body, 201)).json()["data"]["id"]
    await off.post(f"/agreements/{aid}/submit", {}, 200)
    assert (await off.get(f"/units/{uid}"))["status"] == "RESERVED"
    assert code(await mgr.post(f"/agreements/{aid}/approve", {"decision": "RETURN"}, 422)) == "REASON_REQUIRED"
    await mgr.post(f"/agreements/{aid}/approve", {"decision": "RETURN", "comment": "Wrong tenant"}, 200)
    a = await off.get(f"/agreements/{aid}")
    assert a["status"] == "DRAFT" and (await off.get(f"/units/{uid}"))["status"] == "AVAILABLE"
    await off.patch(f"/agreements/{aid}", body, a["row_version"], 200)
    await off.post(f"/agreements/{aid}/submit", {}, 200)
    await mgr.post(f"/agreements/{aid}/approve", {"decision": "APPROVE"}, 200)
    r = (await off.post(f"/agreements/{aid}/cancel", {"reason": "Tenant withdrew"}, 200)).json()["data"]
    assert r["status"] == "APPROVED" and r["approval_request_id"]
    await mgr.post(f"/approvals/{r['approval_request_id']}/approve", {}, 200)
    assert (await off.get(f"/agreements/{aid}"))["status"] == "CANCELLED" and (await off.get(f"/units/{uid}"))["status"] == "AVAILABLE"


async def test_amend_units_term_and_conversion():
    off, gm = await As.user("rentoff"), await As.user("gm")
    u1, u2 = await make_unit("G-10"), await make_unit("G-11")
    aid = await active(await draft_body(off, {u1: "600"}, TODAY, YEAR))

    async def amend(changes, since, expect=201, **kw):
        r = await off.post(f"/agreements/{aid}/amend", {"changes": changes, "effective_from": str(since), "reason": "Agreed with tenant", **kw}, expect)
        if expect == 201:
            await gm.post(f"/agreements/{aid}/approve", {"decision": "APPROVE"}, 200)
        return r

    soon = TODAY + timedelta(days=30)
    assert code(await amend({"add_units": [{"unit_id": u2}]}, soon, 422)) == "RENT_REQUIRED"
    assert code(await amend({"grace_days": 5}, soon, 422)) == "NO_CHANGES"
    assert code(await amend({"due_day": 9}, TODAY - timedelta(days=1), 422)) == "RETROACTIVE"
    await amend({"add_units": [{"unit_id": u2}], "charges": [{"unit_id": u2, "amount": "600"}], "grace_days": 0}, soon)
    a = await gm.get(f"/agreements/{aid}")
    assert a["units"] == ["G-10", "G-11"] and a["current"]["grace_days"] == 0 and (await gm.get(f"/units/{u2}"))["status"] == "RESERVED"
    longer = YEAR + timedelta(days=100)
    await amend({"end_date": str(longer)}, soon)
    a = await gm.get(f"/agreements/{aid}")
    assert a["end_date"] == str(longer) and {x["occupancy_end"] for x in a["unit_rows"]} == {str(longer)}
    await amend({"month_to_month": True}, soon)
    a = await gm.get(f"/agreements/{aid}")
    assert (a["agreement_type"], a["end_date"], len(a["versions"])) == ("MONTH_TO_MONTH", None, 4)
    await amend({"remove_units": [u2]}, soon)
    assert (await gm.get(f"/units/{u2}"))["status"] == "AVAILABLE"
    # an extension into another agreement is refused
    b = (await off.post("/agreements", await draft_body(off, {u1: "600"}, YEAR + timedelta(days=1), YEAR + timedelta(days=90)), 201)).json()["data"]
    assert code(await off.post(f"/agreements/{b['id']}/submit", {}, 409)) == "UNIT_NOT_AVAILABLE"


async def test_end_of_term_is_only_flagged():  # AT-AGR-110, BR-AGR-006
    off, gm, uid = await As.user("rentoff"), await As.user("gm"), await make_unit("G-12")
    aid = await active(await draft_body(off, {uid: "600"}, TODAY - timedelta(days=300), TODAY - timedelta(days=1)))
    async with AsyncSessionLocal() as db:
        await run_agreement_jobs(db)
        await run_agreement_jobs(db)
        a = await db.get(RentalAgreement, __import__("uuid").UUID(aid))
        assert (a.status, a.term_alert) == ("ACTIVE", "END_REACHED")
    assert aid in [x["id"] for x in await gm.get("/agreements?flag=END_REACHED")]
    assert len([n for n in (await off.get("/notifications"))["items"] if (a.agreement_no or "?") in n["title"] and "ends on" in n["title"]]) == 1


async def test_short_term_counts_nights():
    off, uid = await As.user("rentoff"), await make_unit("G-13", price="35", deposit="0", price_period="DAILY")
    s = TODAY + timedelta(days=40)
    body = await draft_body(off, {uid: "35"}, s, s + timedelta(days=3), kind="SHORT_TERM", deposit_required="0", charges=[{"unit_id": uid, "charge_code": "RENT", "amount": "35", "frequency": "DAILY"}])
    p = (await off.post("/agreements/preview", body, 200)).json()["data"]
    assert sum(Decimal(b["total"]) for b in p["bills"]) == Decimal("105.00") and p["bills"][0]["due_date"] >= str(s)
    first = (await off.post("/agreements", body, 201)).json()["data"]["id"]
    await off.post(f"/agreements/{first}/submit", {}, 200)
    # the next guest may arrive on the day the first one leaves
    nxt = {**body, "start_date": str(s + timedelta(days=3)), "end_date": str(s + timedelta(days=5))}
    second = (await off.post("/agreements", nxt, 201)).json()["data"]["id"]
    await off.post(f"/agreements/{second}/submit", {}, 200)


async def test_documents_in_both_languages():  # AT-AGR-106
    off, uid = await As.user("rentoff"), await make_unit("G-14")
    aid = (await off.post("/agreements", await draft_body(off, {uid: "600"}, TODAY, YEAR), 201)).json()["data"]["id"]
    for lang in ("EN", "KM", "BILINGUAL"):
        r = await off.req("GET", f"/agreements/{aid}/document?language={lang}", 200)
        assert r.content.startswith(b"%PDF") and len(r.content) > 3000
    await (await As.user("cashier")).req("GET", f"/agreements/{aid}/document", 403)


async def test_tenant_scope_through_properties():
    owner = await As.user("owner")
    p3 = await property_id(owner, "P3")
    u = await new_user("onlyp3", ["PROPMGR"], [{"scope_type": "PROPERTY", "scope_id": p3}])
    codes = {t["tenant_code"] for t in await u.get("/tenants?page_size=200")}
    assert "T-00001" not in codes  # has agreements in P1 only
    assert "T-00003" in codes  # the branch's tenant without any agreement
