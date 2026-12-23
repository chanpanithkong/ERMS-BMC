"""Agreements: AC-03, AC-04, AT-AGR-01..04, 101-110, TC-AGR-001/002, TC-SEC-001, AT-PRC-01."""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.database import AsyncSessionLocal
from app.models.agreement import AgreementVersion, RentalAgreement
from app.services.agreement_service import content_hash, run_agreement_jobs
from tests.conftest import As, active, code, draft_body, make_unit, new_user, property_id, signed, tenant_ids, upload

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()
YEAR = TODAY + timedelta(days=364)


async def test_draft_to_active_and_numbering():
    off, mgr, gm, uid = await As.user("rentoff"), await As.user("propmgr"), await As.user("gm"), await make_unit("G-1")
    d = (await off.post("/agreements", await draft_body(off, {uid: "600"}, TODAY, YEAR), 201)).json()["data"]
    aid = d["id"]
    assert (d["status"], d["missing"], d["conflicts"], d["approver_roles"][0]) == ("DRAFT", [], [], "PROPMGR")
    # TC-AGR-002 / AT-AGR-02
    assert code(await mgr.post(f"/agreements/{aid}/activate", expect=409)) == "INVALID_STATE_TRANSITION"
    assert code(await off.patch(f"/agreements/{aid}", {"status": "ACTIVE"}, d["row_version"], 422)) == "READ_ONLY_FIELD"
    await off.post(f"/agreements/{aid}/submit", {}, 200)
    assert (await off.get(f"/agreements/{aid}"))["agreement_no"] is None
    await off.post(f"/agreements/{aid}/approve", {"decision": "APPROVE"}, 403)
    r = (await mgr.post(f"/agreements/{aid}/approve", {"decision": "APPROVE"}, 200)).json()["data"]
    assert r["agreement_status"] == "APPROVED" and r["agreement_no"].startswith("AG-")
    assert code(await off.post(f"/agreements/{aid}/sign", {"method": "ACKNOWLEDGEMENT", "signed_on": str(TODAY), "signatory": "Sok"}, 409)) == "INVALID_STATE_TRANSITION"
    await off.post(f"/agreements/{aid}/document", {"language": "BILINGUAL"}, 200)
    assert code(await off.post(f"/agreements/{aid}/sign", {"method": "SIGNED_COPY", "signed_on": str(TODAY), "signatory": "Sok"}, 422)) == "SIGNED_COPY_REQUIRED"
    copy = await upload(off, "AGREEMENT", aid, "AGREEMENT", "signed.pdf", b"%PDF-1.4 signed copy", "application/pdf")
    s = (await off.post(f"/agreements/{aid}/sign", {"method": "SIGNED_COPY", "signed_on": str(TODAY), "signatory": "Sok Pheakdey", "attachment_id": copy}, 200)).json()["data"]
    assert (s["status"], s["activation_block"]) == ("SCHEDULED", "ACTIVATION_BLOCKED_DEPOSIT")
    acct = await As.user("accountant")
    waiting = next(x for x in await acct.get("/agreements/funds?page_size=200") if x["id"] == aid)
    assert (waiting["deposit_required"], waiting["deposit_received"]) == ("600.00", "0")
    assert code(await acct.post(f"/agreements/{aid}/funds", {"kind": "DEPOSIT", "amount": "601", "received_on": str(TODAY), "reference": "R1"}, 422)) == "INVALID_AMOUNT"
    f = (await acct.post(f"/agreements/{aid}/funds", {"kind": "DEPOSIT", "amount": "600", "received_on": str(TODAY), "reference": "R1"}, 201)).json()["data"]
    assert f["status"] == "ACTIVE"
    a = await gm.get(f"/agreements/{aid}")
    assert a["current"]["version_status"] == "EXECUTED" and len(a["current"]["content_hash"]) == 64
    t = await gm.get(f"/tenants/{a['primary_tenant_id']}")
    assert t["status"] == "ACTIVE"
    blocked = await gm.post(f"/tenants/{t['id']}/status", {"to_status": "INACTIVE", "reason": "Test"}, 409)
    assert code(blocked) in ("INVALID_STATE_TRANSITION", "TENANT_HAS_OBLIGATIONS")
    assert aid in [x["id"] for x in (await gm.get(f"/tenants/{t['id']}/history"))["agreements"]]
    # files of an executed version stay
    assert code(await gm.post(f"/documents/{copy}/delete", {"reason": "Clean up"}, 409)) == "DOCUMENT_LOCKED"
    actions = {e["action"] for e in await gm.get(f"/audit-logs?entity_id={aid}&page_size=200")}
    assert {"agreement.created", "agreement.submitted", "agreement.approved", "agreement.signed", "agreement.activated"} <= actions


async def test_active_agreement_is_immutable():  # AT-AGR-01, TC-SEC-001 step 1
    off, uid = await As.user("rentoff"), await make_unit("G-2")
    body = await draft_body(off, {uid: "600"}, TODAY, YEAR)
    aid = await active(body)
    a = await off.get(f"/agreements/{aid}")
    changed = {**body, "charges": [{"unit_id": uid, "charge_code": "RENT", "amount": "500"}]}
    assert code(await off.patch(f"/agreements/{aid}", changed, a["row_version"], 422)) == "READ_ONLY_FIELD"
    async with AsyncSessionLocal() as db:  # the database refuses it too
        with pytest.raises(DBAPIError):
            await db.execute(text("UPDATE agreement_versions SET due_day = 9 WHERE version_status = 'EXECUTED'"))
        await db.rollback()
        with pytest.raises(DBAPIError):
            await db.execute(text("DELETE FROM agreement_versions WHERE version_status = 'EXECUTED'"))
        await db.rollback()
        for v in (await db.execute(select(AgreementVersion).where(AgreementVersion.content_hash.is_not(None)))).scalars():
            assert content_hash(v) == v.content_hash


async def test_rent_cut_goes_to_general_manager():  # TC-SEC-001 step 2, AT-AUD-01
    off, mgr, gm, uid = await As.user("rentoff"), await As.user("propmgr"), await As.user("gm"), await make_unit("G-3")
    aid = await active(await draft_body(off, {uid: "600"}, TODAY, YEAR))
    since = TODAY + timedelta(days=60)
    body = {"changes": {"charges": [{"unit_id": uid, "charge_code": "RENT", "amount": "540"}]}, "effective_from": str(since), "reason": "Long-standing tenant"}
    dry = (await off.post(f"/agreements/{aid}/amend?dry_run=true", body, 201)).json()["data"]
    assert dry["discount_pct"] == "10.00" and Decimal(dry["impact"]["after_total"]) < Decimal(dry["impact"]["before_total"])
    assert not (await off.get(f"/agreements/{aid}"))["amendments"]
    await off.post(f"/agreements/{aid}/amend", body, 201)
    assert code(await off.post(f"/agreements/{aid}/amend", body, 409)) == "REQUEST_PENDING"
    r = (await mgr.post(f"/agreements/{aid}/approve", {"decision": "APPROVE"}, 200)).json()["data"]
    assert (r["outcome"], r["approver_roles"]) == ("ROUTED", ["GM"])
    assert len((await off.get(f"/agreements/{aid}"))["versions"]) == 1
    await gm.post(f"/agreements/{aid}/approve", {"decision": "APPROVE"}, 200)
    a = await off.get(f"/agreements/{aid}")
    assert [(v["version_no"], v["version_status"]) for v in a["versions"]] == [(2, "EXECUTED"), (1, "SUPERSEDED")]
    s = await off.get(f"/agreements/{aid}/schedule")
    assert [[x["amount"] for x in v["lines"]] for v in s["versions"]] == [["600.00", "540.00"], ["600.00"]]
    assert s["versions"][0]["lines"][1]["start_date"] == str(since)
    e = next(x for x in await gm.get(f"/audit-logs?action=agreement.amended&entity_id={aid}"))
    assert (e["username"], e["reason"], e["old_values"]["version"], e["new_values"]["version"]) == ("gm", "Long-standing tenant", 1, 2)
    assert e["new_values"]["pricing"]["charges"][1]["amount"] == "540.00"


async def test_no_overlap():  # AC-03, AT-PROP-01, TC-AGR-001
    off, gm, uid = await As.user("rentoff"), await As.user("gm"), await make_unit("G-4")
    first = await active(await draft_body(off, {uid: "600"}, TODAY, YEAR))
    second = (await off.post("/agreements", await draft_body(off, {uid: "600"}, YEAR - timedelta(days=30), YEAR + timedelta(days=300), tenant="T-00002"), 201)).json()["data"]
    number = (await gm.get(f"/agreements/{first}"))["agreement_no"]
    assert second["conflicts"][0]["agreement_no"] == number  # a warning on the draft
    r = await off.post(f"/agreements/{second['id']}/submit", {}, 409)
    assert code(r) == "UNIT_NOT_AVAILABLE" and r.json()["error"]["details"]["conflicts"][0]["agreement_no"] == number
    after = (await off.post("/agreements", await draft_body(off, {uid: "600"}, YEAR + timedelta(days=1), YEAR + timedelta(days=300), tenant="T-00002"), 201)).json()["data"]
    await off.post(f"/agreements/{after['id']}/submit", {}, 200)


async def test_shared_rooms_count_beds():
    off, gm = await As.user("rentoff"), await As.user("gm")
    uid = await make_unit("G-DORM", kind="DORMITORY", price="80", deposit="80")
    for n in range(4):
        d = (await off.post("/agreements", await draft_body(off, {uid: "80"}, TODAY, YEAR), 201)).json()["data"]
        await off.post(f"/agreements/{d['id']}/submit", {}, 200)
    last = (await off.post("/agreements", await draft_body(off, {uid: "80"}, TODAY, YEAR), 201)).json()["data"]
    assert code(await off.post(f"/agreements/{last['id']}/submit", {}, 409)) == "UNIT_NOT_AVAILABLE"
    assert (await gm.get(f"/units/{uid}"))["status"] == "RESERVED"


async def test_deposit_blocks_activation_until_waived():  # AT-AGR-03
    off, mgr, gm, uid = await As.user("rentoff"), await As.user("propmgr"), await As.user("gm"), await make_unit("G-5")
    aid = await signed(await draft_body(off, {uid: "600"}, TODAY, YEAR, deposit_required="1200"))
    a = await mgr.get(f"/agreements/{aid}")
    assert (a["status"], a["activation_block"]) == ("SCHEDULED", "ACTIVATION_BLOCKED_DEPOSIT")
    notes = [n for n in (await mgr.get("/notifications"))["items"] if a["agreement_no"] in n["title"] and "cannot start" in n["title"]]
    assert len(notes) == 1
    assert code(await mgr.post(f"/agreements/{aid}/activate", expect=409)) == "ACTIVATION_BLOCKED_DEPOSIT"
    async with AsyncSessionLocal() as db:
        await run_agreement_jobs(db)
    assert len([n for n in (await mgr.get("/notifications"))["items"] if a["agreement_no"] in n["title"] and "cannot start" in n["title"]]) == 1  # told once
    await mgr.post(f"/agreements/{aid}/waiver", {"deposit": True, "reason": "Company guarantee"}, 200)
    await mgr.post(f"/agreements/{aid}/approve", {"decision": "APPROVE"}, 403)
    await gm.post(f"/agreements/{aid}/approve", {"decision": "APPROVE"}, 200)
    assert (await gm.get(f"/agreements/{aid}"))["status"] == "ACTIVE"


async def test_job_starts_agreement_on_its_day():
    off, gm, uid = await As.user("rentoff"), await As.user("gm"), await make_unit("G-6")
    start = TODAY + timedelta(days=5)
    aid = await signed(await draft_body(off, {uid: "600"}, start, YEAR))
    acct = await As.user("accountant")
    await acct.post(f"/agreements/{aid}/funds", {"kind": "DEPOSIT", "amount": "600", "received_on": str(TODAY), "reference": "R2"}, 201)
    assert (await gm.get(f"/agreements/{aid}"))["status"] == "SCHEDULED"
    assert code(await gm.post(f"/agreements/{aid}/activate", expect=409)) == "ACTIVATION_BLOCKED_START_DATE"
    real = date.today

    class Later(date):
        @classmethod
        def today(cls):
            return real() + timedelta(days=5)

    from app.services import agreement_service, unit_service
    agreement_service.date, unit_service.date = Later, Later
    try:
        async with AsyncSessionLocal() as db:
            await run_agreement_jobs(db)
    finally:
        agreement_service.date, unit_service.date = date, date
    assert (await gm.get(f"/agreements/{aid}"))["status"] == "ACTIVE"
    e = (await gm.get(f"/audit-logs?action=agreement.activated&entity_id={aid}"))[0]
    assert e["username"] == "system"


async def test_two_shops_one_agreement():  # AT-AGR-04
    gm = await As.user("gm")
    s1, s2 = await make_unit("G-S1", "P2", "900", "SHOP", "900"), await make_unit("G-S2", "P2", "1100", "SHOP", "1100")
    t = await tenant_ids(gm)
    body = await draft_body(gm, {s1: "900", s2: "1100"}, date(TODAY.year + 1, 1, 1), date(TODAY.year + 2, 12, 31), "P2", "COMMERCIAL", "T-00005", deposit_required="2000")
    d = (await gm.post("/agreements", body, 201)).json()["data"]
    r = await gm.post(f"/agreements/{d['id']}/submit", {}, 422)
    assert r.json()["error"]["details"]["missing"] == ["guarantor"]
    body["parties"].append({"tenant_id": t["T-00004"], "role": "GUARANTOR"})
    await gm.patch(f"/agreements/{d['id']}", body, d["row_version"], 200)
    p = (await gm.post("/agreements/preview", body, 200)).json()["data"]
    assert (p["bills"][0]["total"], len(p["bills"][0]["items"]), len(p["bills"])) == ("2000.00", 2, 12)
    await gm.post(f"/agreements/{d['id']}/submit", {}, 200)
    # the manager of another branch sees neither the agreement nor its schedule
    mgr = await As.user("propmgr")
    await mgr.get(f"/agreements/{d['id']}", 404)
    await mgr.get(f"/agreements/{d['id']}/schedule", 404)
    await mgr.post(f"/agreements/{d['id']}/approve", {"decision": "APPROVE"}, 404)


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
