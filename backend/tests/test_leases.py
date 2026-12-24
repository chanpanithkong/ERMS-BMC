"""Renewal, termination, move-out, settlement, closure: AT-REN-01..03, AT-REN-101..107, AT-INS-01/02, AC-14."""
import uuid
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from tests.conftest import PNG, As, active, code, draft_body, make_unit, new_tenant_code, pay_requests, requests_of, upload
from tests.test_utilities import decide, tenancy

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()
DAY = timedelta(days=1)


@contextmanager
def on(module, day: date):
    """The service believes it is another day."""
    class Then(date):
        @classmethod
        def today(cls):
            return day
    module.date = Then
    try:
        yield
    finally:
        module.date = date


async def move_in(aid: str, unit: str, keys: int = 2, reading: str | None = None) -> str:
    ins, off = await As.user("inspector"), await As.user("rentoff")
    iid = (await off.post("/inspections", {"agreement_id": aid, "unit_id": unit, "scheduled_on": str(TODAY), "inspector_id": ins.me["id"]}, 201)).json()["data"]["id"]
    i = await ins.get(f"/inspections/{iid}")
    await ins.patch(f"/inspections/{iid}", {"items": [{"id": x["id"], "condition": "GOOD"} for x in i["items"]], "keys": [{"key_type": "KEY", "description": "Front door", "quantity_issued": keys, "issued_on": str(TODAY)}],
                                            "readings": [{"utility": "ELECTRICITY", "meter_no": "E-9", "reading": reading, "read_on": str(TODAY)}] if reading else [], "move_in_date": str(TODAY)}, i["row_version"], 200)
    sign = await upload(ins, "INSPECTION", iid, "INSPECTION", "signature.png", PNG, "image/png")
    await ins.post(f"/inspections/{iid}/acknowledge", {"name": "Sok Pheakdey", "method": "SIGNATURE", "attachment_id": sign, "acknowledged_on": str(TODAY)}, 200)
    await ins.post(f"/inspections/{iid}/complete", expect=200)
    return iid


async def terminate(aid: str, end: date, **extra) -> dict:
    mgr, gm = await As.user("propmgr"), await As.user("gm")
    body = {"initiated_by": "TENANT", "notice_received_on": str(TODAY), "requested_end_date": str(end), "reason": "Moving abroad", **extra}
    seen = (await mgr.post(f"/agreements/{aid}/terminate?dry_run=true", body, 201)).json()["data"]
    assert seen["id"] is None
    d = (await mgr.post(f"/agreements/{aid}/terminate", body, 201)).json()["data"]
    assert d["impact"] == seen["impact"] and (await mgr.get(f"/agreements/{aid}"))["status"] == "ACTIVE"
    await decide(gm, "Agreement", aid)
    return d["impact"]


async def move_out(aid: str, unit: str, readings: list | None = None) -> str:
    """Everything done, tenant absent."""
    ins, off = await As.user("inspector"), await As.user("rentoff")
    iid = (await off.post("/inspections", {"agreement_id": aid, "unit_id": unit, "scheduled_on": str(TODAY), "inspection_type": "MOVE_OUT"}, 201)).json()["data"]["id"]
    i = await ins.get(f"/inspections/{iid}")
    await ins.patch(f"/inspections/{iid}", {"items": [{"id": x["id"], "condition": "GOOD"} for x in i["items"]], "readings": readings or [], "key_returns": [{"id": k["id"], "quantity_returned": k["quantity_issued"]} for k in i["key_returns"]]}, i["row_version"], 200)
    await ins.post(f"/inspections/{iid}/acknowledge", {"name": "Witness Dara", "method": "ABSENT", "acknowledged_on": str(TODAY)}, 200)
    await ins.post(f"/inspections/{iid}/complete", expect=200)
    return iid


async def test_renewal_keeps_the_first_term():  # AT-REN-01, AT-REN-102, FR-REN-003
    off, gm, acct = await As.user("rentoff"), await As.user("gm"), await As.user("accountant")
    unit = await make_unit(f"RN-{uuid.uuid4().hex[:5].upper()}")
    aid = await active(await draft_body(off, {unit: "600"}, TODAY, TODAY + timedelta(days=60), tenant=(await new_tenant_code())[1]))
    await move_in(aid, unit)
    old = await gm.get(f"/agreements/{aid}")
    assert any(x["id"] == aid for x in await off.get("/renewals?days=90&page_size=200"))
    offer = {"end_date": str(TODAY + timedelta(days=425)), "rents": [{"unit_id": unit, "amount": "630"}], "deposit_required": "630"}
    x = (await off.post(f"/agreements/{aid}/renewal-offers", offer, 201)).json()["data"]
    assert x["start_date"] == str(TODAY + timedelta(days=61))
    assert code(await off.post(f"/agreements/{aid}/renewal-offers", offer, 409)) == "OFFER_EXISTS"
    assert code(await off.post(f"/agreements/{aid}/renew", expect=409)) == "INVALID_STATE_TRANSITION"
    await off.post(f"/renewal-offers/{x['id']}/respond", {"response": "ACCEPTED", "responded_on": str(TODAY)}, 200)
    n = (await off.post(f"/agreements/{aid}/renew", expect=201)).json()["data"]
    assert (n["term_no"], n["family_id"]) == (2, old["family_id"])
    assert code(await gm.post(f"/agreements/{aid}/terminate", {"initiated_by": "TENANT", "notice_received_on": str(TODAY), "requested_end_date": str(TODAY + 30 * DAY), "reason": "Leaving"}, 409)) == "RENEWAL_EXISTS"
    nid = n["id"]
    await off.post(f"/agreements/{nid}/submit", {}, 200)
    await gm.post(f"/agreements/{nid}/approve", {"decision": "APPROVE"}, 200)
    await off.post(f"/agreements/{nid}/document", {"language": "EN"}, 200)
    await off.post(f"/agreements/{nid}/sign", {"method": "ACKNOWLEDGEMENT", "signed_on": str(TODAY), "signatory": "Sok Pheakdey"}, 200)
    assert [r["outstanding"] for r in await requests_of(acct, nid)] == ["30.00"]  # only the difference
    await pay_requests(nid)
    assert (await gm.get(f"/agreements/{nid}"))["status"] == "SCHEDULED"
    # its first day comes
    from app.core.database import AsyncSessionLocal
    from app.services import agreement_service as ag
    with on(ag, TODAY + timedelta(days=61)):
        async with AsyncSessionLocal() as db:
            await ag.run_agreement_jobs(db)
    one, two = await gm.get(f"/agreements/{aid}"), await gm.get(f"/agreements/{nid}")
    assert (one["status"], two["status"], D(one["deposit_received"]), two["deposit_received"]) == ("RENEWED", "ACTIVE", D(0), "630.00")
    rent = lambda a: [c["amount"] for c in a["current"]["pricing"]["charges"] if c["charge_code"] == "RENT"]  # noqa: E731
    assert (rent(one), rent(two), one["current"]["id"]) == (["600.00"], ["630.00"], old["current"]["id"])
    assert two["unit_rows"][0]["moved_in_on"] and (await gm.get(f"/units/{unit}"))["status"] == "OCCUPIED"
    assert [t["term_no"] for t in (await gm.get(f"/agreements/{nid}/lease-end"))["terms"]] == [1, 2]
    # the keys of the first term come back at the end of the second
    from tests.test_payments import balanced
    await balanced()


async def test_termination_with_fee_and_credit():  # AT-REN-02, E16
    acct, mgr = await As.user("accountant"), await As.user("propmgr")
    unit = await make_unit(f"TM-{uuid.uuid4().hex[:5].upper()}")
    start = (TODAY.replace(day=1) + timedelta(days=62)).replace(day=1)  # a whole month in the future, so the test does not depend on the day
    aid = await active(await draft_body(await As.user("rentoff"), {unit: "600"}, TODAY.replace(day=1), start + timedelta(days=364), tenant=(await new_tenant_code())[1], proration_method="ACTUAL_DAYS",
                                        terms={"renewal_terms": "By written agreement", "early_termination": "One month of rent"}))
    from tests.test_invoices import run
    mine = (await run(acct, aid, 1))["created"]
    i = await acct.get(f"/invoices/{mine[0]['id']}")
    last = date.fromisoformat(i["lines"][0]["period_end"])
    days = last.day
    end = max(TODAY, last.replace(day=15))
    body = {"initiated_by": "TENANT", "notice_received_on": str(TODAY), "requested_end_date": str(end), "reason": "Moving abroad"}
    off = await As.user("rentoff")
    d = (await off.post(f"/agreements/{aid}/terminate?dry_run=true", body, 201)).json()["data"]["impact"]
    assert (d["proposed_credit_note"], d["notice"]["compliant"]) == ("0", (end - TODAY).days >= 30)  # D-08: no refund by default
    want = str((D(600) * (last - end).days / days).quantize(D("0.01")))
    if last > end:
        assert d["unused_rent_not_credited"] == want
    d = await terminate(aid, end, termination_fee={"apply": True, "basis": "Clause 9: one month", "amount": "600"}, credit_unused_rent=True)
    assert d["proposed_termination_fee"] == "600.00" and (last == end or d["proposed_credit_note"] == want)
    fee = [x for x in await acct.get(f"/invoices?agreement_id={aid}&page_size=100") if x["status"] == "DRAFT"]
    assert [x["total"] for x in fee] == ["600.00"]
    if last > end:
        assert [(c["total"], c["status"]) for c in await acct.get(f"/credit-notes?q={i['invoice_no']}")] == [(want, "ISSUED")]  # the manager approved the amount with the termination
    a = await mgr.get(f"/agreements/{aid}")
    assert (a["status"], a["end_date"], len(a["versions"])) == ("ACTIVE", str(end), 2)
    assert a["versions"][1]["end_date"] == str(start + timedelta(days=364))  # what was signed stays


async def test_fee_needs_a_clause_and_a_manager():
    aid, _ = await tenancy()
    off = await As.user("rentoff")
    body = {"initiated_by": "TENANT", "notice_received_on": str(TODAY), "requested_end_date": str(TODAY + 40 * DAY), "reason": "Leaving", "termination_fee": {"apply": True, "basis": "Clause", "amount": "600"}}
    assert code(await off.post(f"/agreements/{aid}/terminate", body, 422)) == "TERMINATION_FEE_NOT_DEFINED"
    await off.post(f"/agreements/{aid}/terminate", {**body, "termination_fee": {}}, 201)
    assert code(await off.post(f"/agreements/{aid}/terminate", {**body, "termination_fee": {}}, 409)) == "TERMINATION_EXISTS"
    assert code(await decide(await As.user("propmgr"), "Agreement", aid, expect=403)) == "APPROVAL_REQUIRED"
    n = (await off.get(f"/agreements/{aid}/lease-end"))["notices"][0]
    assert (n["days_given"], n["days_required"], n["compliant"]) == (40, 30, True)
    await decide(await As.user("gm"), "Agreement", aid, approve=False)
    assert (await off.get(f"/agreements/{aid}/lease-end"))["terminations"][0]["status"] == "REJECTED"


async def test_move_out_locks_the_unit_until_done():  # AT-INS-01, AC-14, TC-INS-001
    off, ins, mgr, gm, acct = [await As.user(u) for u in ("rentoff", "inspector", "propmgr", "gm", "accountant")]
    unit = await make_unit(f"MO-{uuid.uuid4().hex[:5].upper()}", electricity_meter="E-9")
    tid, tenant = await new_tenant_code()
    aid = await active(await draft_body(off, {unit: "600"}, TODAY, TODAY + timedelta(days=364), tenant=tenant))
    await move_in(aid, unit, reading="100")
    plan = {"agreement_id": aid, "unit_id": unit, "scheduled_on": str(TODAY), "inspection_type": "MOVE_OUT"}
    assert code(await off.post("/inspections", plan, 409)) == "TERMINATION_REQUIRED"
    await terminate(aid, TODAY)
    iid = (await off.post("/inspections", plan, 201)).json()["data"]["id"]
    i = await ins.get(f"/inspections/{iid}")
    assert i["items"][0]["before"]["condition"] == "GOOD" and i["key_returns"][0]["quantity_issued"] == 2 and i["previous_readings"][0]["reading"].startswith("100")
    assert {"CONDITION", "READING", "KEYS", "ACKNOWLEDGEMENT"} == {m["code"] for m in i["missing"]}
    key = i["key_returns"][0]["id"]
    assert code(await ins.patch(f"/inspections/{iid}", {"key_returns": [{"id": key, "quantity_returned": 3}]}, i["row_version"], 422)) == "INVALID_KEY"
    await ins.patch(f"/inspections/{iid}", {"items": [{"id": x["id"], "condition": "GOOD"} for x in i["items"]], "readings": [{"utility": "ELECTRICITY", "meter_no": "E-9", "reading": "130", "read_on": str(TODAY)}],
                                            "key_returns": [{"id": key, "quantity_returned": 1}]}, i["row_version"], 200)
    await ins.post(f"/inspections/{iid}/acknowledge", {"name": "Witness Dara", "method": "REFUSED", "acknowledged_on": str(TODAY)}, 200)
    r = await mgr.post(f"/units/{unit}/status", {"to_status": "AVAILABLE", "reason": "Next tenant"}, 409)
    assert code(r) == "MOVE_OUT_INCOMPLETE" and "key return" in r.json()["error"]["details"]["open_steps"]
    assert code(await ins.post(f"/inspections/{iid}/complete", expect=422)) == "CHECKLIST_INCOMPLETE"
    # one key is lost: a manager agrees to go on without it
    await ins.post(f"/inspections/{iid}/waive", {"steps": ["KEYS"], "reason": "One key was lost"}, 201)
    await decide(mgr, "Inspection", iid)
    done = (await ins.post(f"/inspections/{iid}/complete", expect=200)).json()["data"]
    assert done["unit_status"] == "AVAILABLE"
    assert (await ins.req("GET", f"/inspections/{iid}/report", 200)).content.startswith(b"%PDF")
    a = await gm.get(f"/agreements/{aid}")
    s = await acct.get(f"/agreements/{aid}/settlement")
    assert a["status"] == "ACTIVE" and s["deposit_held"] == "600.00"  # today is still its last day
    # tomorrow the job ends it
    from app.core.database import AsyncSessionLocal
    from app.services import lease_service as ls
    with on(ls, TODAY + DAY):
        async with AsyncSessionLocal() as db:
            await ls.run_lease_jobs(db)
    assert (await gm.get(f"/agreements/{aid}"))["status"] == "TERMINATED"

    # final bill: one day of rent and 30 kWh at 0.20
    s = await acct.get(f"/agreements/{aid}/settlement")
    days = ((TODAY.replace(day=1) + timedelta(days=32)).replace(day=1) - DAY).day
    rent = (D(600) / days).quantize(D("0.01"))
    assert {x["charge_code"]: x["amount"] for x in s["unbilled"] if x["charge_code"] in ("RENT", "ELECTRICITY")} == {"RENT": str(rent), "ELECTRICITY": "6.00"}
    assert code(await mgr.post(f"/agreements/{aid}/close", {}, 409)) == "CLOSURE_INCOMPLETE"
    bill = (await acct.post(f"/agreements/{aid}/final-bill", expect=201)).json()["data"]
    assert bill["total"] == s["unbilled_total"]
    assert code(await acct.post(f"/agreements/{aid}/final-bill", expect=409)) == "NOTHING_DUE"
    s = await acct.get(f"/agreements/{aid}/settlement")
    assert D(s["to_refund"]) == D(600) - D(bill["total"]) and s["to_pay"] == "0"
    assert (await acct.req("GET", f"/agreements/{aid}/settlement/pdf", 200)).content.startswith(b"%PDF")
    await acct.post(f"/agreements/{aid}/settlement", expect=201)

    # the deposit pays the bill, the rest goes back
    dep = s["deposit_id"]
    x = (await acct.post(f"/deposits/{dep}/deductions", {"category": "UNPAID_INVOICE", "amount": bill["total"], "reason": "Final bill", "invoice_id": bill["id"]}, 201)).json()["data"]
    await decide(gm, "DepositDeduction", x["id"])
    f = (await acct.post(f"/deposits/{dep}/refund", {"reason": "End of the tenancy"}, 201)).json()["data"]
    await decide(gm, "Refund", f["id"])
    steps = {s["code"] for s in (await mgr.post(f"/agreements/{aid}/close", {}, 409)).json()["error"]["details"]["open_steps"]}
    assert steps == {"DEPOSIT"}
    await (await As.user("owner")).post(f"/refunds/{f['id']}/pay", {"method": "BANK_TRANSFER", "paid_on": str(TODAY), "reference": "RF-1"}, 200)
    await mgr.post(f"/agreements/{aid}/close", {"remarks": "Done"}, 200)
    assert (await mgr.get(f"/tenants/{tid}"))["status"] == "FORMER"
    from tests.test_payments import balanced
    await balanced()


async def test_past_the_end_nothing_happens_by_itself():  # AT-REN-03
    from sqlalchemy import update
    from app.core.database import AsyncSessionLocal
    from app.models.agreement import RentalAgreement
    from app.services import agreement_service as ag, lease_service as ls
    gm = await As.user("gm")
    aid, unit = await tenancy()
    async with AsyncSessionLocal() as db:
        await db.execute(update(RentalAgreement).where(RentalAgreement.id == uuid.UUID(aid)).values(end_date=TODAY - DAY))
        await db.commit()
        await ag.run_agreement_jobs(db)
        await ls.run_lease_jobs(db)
    a = await gm.get(f"/agreements/{aid}")
    assert (a["status"], a["term_flag"]) == ("ACTIVE", "END_REACHED")
    assert code(await gm.post(f"/agreements/{aid}/expire", expect=409)) == "MOVE_OUT_INCOMPLETE"
    await move_out(aid, unit)
    await gm.post(f"/agreements/{aid}/expire", expect=200)
    assert (await gm.get(f"/agreements/{aid}"))["status"] == "EXPIRED" and (await gm.get(f"/units/{unit}"))["status"] == "AVAILABLE"


async def test_unused_rent_is_credited_only_if_allowed():  # AT-INS-02
    from app.services import billing_service as bs, lease_service as ls
    from app.core.database import AsyncSessionLocal
    from app.models.agreement import RentalAgreement
    aid, _ = await tenancy()
    async with AsyncSessionLocal() as db:
        a = await db.get(RentalAgreement, uuid.UUID(aid))
        inv = await bs.draft(db, company_id=a.company_id, property_id=a.property_id, tenant_id=a.primary_tenant_id, agreement_id=a.id, currency="USD", due_date=TODAY, grace_days=0,
                             lines=[{"charge_code": "RENT", "description": "June", "amount": D(600), "source": "SCHEDULE", "period_start": date(2028, 6, 1), "period_end": date(2028, 6, 30), "dedupe_key": uuid.uuid4().hex}])
        await bs.issue(db, None, inv)
        off, on = await ls.impact(db, a, date(2028, 6, 10), D(0), False), await ls.impact(db, a, date(2028, 6, 10), D(0), True)
        await db.rollback()
    assert (off["proposed_credit_note"], off["unused_rent_not_credited"], on["proposed_credit_note"]) == ("0", "400.00", "400.00")


async def test_move_to_another_unit():  # AT-REN-107, D-13
    aid, unit = await tenancy()
    off, other = await As.user("rentoff"), await make_unit(f"TR-{uuid.uuid4().hex[:5].upper()}")
    n = (await off.post(f"/agreements/{aid}/transfer-unit", {"from_unit_id": unit, "to_unit_id": other, "move_on": str(TODAY + 30 * DAY), "rent": "650", "reason": "Bigger flat"}, 201)).json()["data"]
    a = await off.get(f"/agreements/{n['id']}")
    assert (a["status"], [u["unit_id"] for u in a["unit_rows"]], a["start_date"]) == ("DRAFT", [other], str(TODAY + 30 * DAY))
    assert [c["amount"] for c in a["current"]["pricing"]["charges"]] == ["650.00"]
    assert (await off.get(f"/agreements/{aid}"))["status"] == "ACTIVE"


async def test_working_rules():
    admin, off = await As.user("sysadmin"), await As.user("rentoff")
    assert (await admin.get("/settings/options"))["cost_overrun_pct"] == "10"
    await off.put("/settings/options", {"credit_unused_rent": True}, 403)
    await admin.put("/settings/options", {"renewal_alert_days": [0]}, 422)
    new = (await admin.put("/settings/options", {"credit_unused_rent": True, "renewal_alert_days": [60, 30]}, 200)).json()["data"]
    assert new["credit_unused_rent"] is True and new["renewal_alert_days"] == [60, 30]
    await admin.put("/settings/options", {"credit_unused_rent": False, "renewal_alert_days": [90, 60, 30]}, 200)
