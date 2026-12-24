"""ORG and PROP (basic) acceptance tests."""
from datetime import date, timedelta

import pytest

from app.core.database import AsyncSessionLocal
from app.models.org import Branch, Company
from app.services.numbering import next_number
from app.services.numbering import DOC_TYPES
from tests.conftest import As, code, new_user, property_id

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _company(u: As) -> dict:
    return next(c for c in await u.get("/companies") if c["code"] == "DEMO")


async def test_company_profile_and_version_conflict():
    owner = await As.user("owner")
    c = await _company(owner)
    body = {"tax_identifier": "K001-900000001", "address": {"en": {"house_no": "12", "commune": "BKK1"}, "km": {"commune": "បឹងកេងកង១"}}}
    assert code(await owner.patch(f"/companies/{c['id']}", body)) == "IF_MATCH_REQUIRED"
    r = await owner.patch(f"/companies/{c['id']}", body, c["row_version"], 200)
    assert r.json()["data"]["address"]["km"]["commune"] == "បឹងកេងកង១"
    assert code(await owner.patch(f"/companies/{c['id']}", body, c["row_version"], 409)) == "VERSION_CONFLICT"
    assert code(await owner.patch(f"/companies/{c['id']}", {"code": "X"}, c["row_version"] + 1, 422)) == "READ_ONLY_FIELD"
    await (await As.user("accountant")).patch(f"/companies/{c['id']}", body, 2, 403)


async def test_new_company_is_ready_to_use():
    owner = await As.user("owner")
    c = (await owner.post("/companies", {"code": "second", "legal_name_en": "Second Co"}, 201)).json()["data"]
    assert c["code"] == "SECOND"
    assert len(await owner.get(f"/settings/sequences?company_id={c['id']}")) == len(DOC_TYPES)
    assert "SECOND" not in {x["code"] for x in await (await As.user("gm")).get("/companies")}
    assert code(await owner.post("/companies", {"code": "SECOND", "legal_name_en": "Again"}, 409)) == "DUPLICATE_CODE"


async def test_branch_rules():
    owner = await As.user("owner")
    c = await _company(owner)
    b = (await owner.post("/branches", {"company_id": c["id"], "code": "BB1", "name_en": "Battambang"}, 201)).json()["data"]
    assert code(await owner.post("/branches", {"company_id": c["id"], "code": "bb1", "name_en": "Dup"}, 409)) == "DUPLICATE_CODE"
    await owner.patch(f"/branches/{b['id']}", {"is_active": False}, 1, 200)
    pp1 = next(x for x in await owner.get("/branches") if x["code"] == "PP1")
    assert pp1["property_count"] >= 2
    assert code(await owner.patch(f"/branches/{pp1['id']}", {"is_active": False}, pp1["row_version"], 409)) == "BRANCH_HAS_PROPERTIES"
    assert [x["code"] for x in await (await As.user("cashier")).get("/branches")] == ["PP1"]


async def test_currencies_and_append_only_rates():
    acct = await As.user("accountant")
    cur = {c["code"]: c for c in await acct.get("/settings/currencies")}
    assert (cur["USD"]["minor_units"], cur["KHR"]["minor_units"]) == (2, 0)
    c = await _company(acct)
    today, later = date.today(), date.today() + timedelta(days=3)
    for on, rate in ((later, "4120"), (later, "4125.5")):
        await acct.post("/exchange-rates", {"company_id": c["id"], "rate": rate, "effective_date": on.isoformat(), "source": "Test"}, 201)
    async def rate(on):
        return float((await acct.get(f"/exchange-rates/current?company_id={c['id']}&on={on}"))["rate"])
    assert await rate(today) == 4100 and await rate(later) == 4125.5  # AT-ORG-01: the earlier rate stays as it was
    rows = await acct.get("/exchange-rates")
    assert rows[0]["entered_by"] == "accountant" and len(rows) >= 3
    await acct.post("/exchange-rates", {"company_id": c["id"], "rate": "0", "effective_date": today.isoformat(), "source": "Test"}, 422)
    await (await As.user("cashier")).post("/exchange-rates", {"company_id": c["id"], "rate": "1", "effective_date": today.isoformat(), "source": "Test"}, 403)


async def test_numbering_versions_never_repeat():
    admin = await As.user("sysadmin")
    c = await _company(admin)
    seq = next(s for s in await admin.get(f"/settings/sequences?company_id={c['id']}") if s["doc_type"] == "INVOICE")
    assert code(await admin.put(f"/settings/sequences/{seq['id']}", {"pattern": "INV-{BRANCH}"}, 422)) == "INVALID_PATTERN"
    issued = []

    async def issue():
        async with AsyncSessionLocal() as db:
            from sqlalchemy import select
            company = (await db.execute(select(Company).where(Company.code == "DEMO"))).scalar_one()
            branch = (await db.execute(select(Branch).where(Branch.code == "PP1"))).scalar_one()
            issued.append(await next_number(db, "INVOICE", company, branch))
            await db.commit()

    await issue()
    v2 = (await admin.put(f"/settings/sequences/{seq['id']}", {"pattern": "I-{YY}-{SEQ:4}"}, 200)).json()["data"]
    assert v2["version"] == 2
    await issue()
    await admin.put(f"/settings/sequences/{v2['id']}", {"pattern": seq["pattern"]}, 200)
    await issue()
    year = date.today().year
    assert issued == [f"INV-PP1-{year}-00001", f"I-{year % 100}-0001", f"INV-PP1-{year}-00002"]


async def test_at_org_02_tax_code_needs_verification():
    acct = await As.user("accountant")
    c = await _company(acct)
    assert await acct.get("/settings/tax-codes") == []  # CN-6: no rate is preloaded
    body = {"company_id": c["id"], "code": "TX1", "name_en": "Test tax", "rate_pct": "1.5", "tax_base": "Net amount", "effective_from": "2026-01-01"}
    t = (await acct.post("/settings/tax-codes", body, 201)).json()["data"]
    assert t["status"] == "DRAFT"
    assert code(await acct.post(f"/settings/tax-codes/{t['id']}/activate", expect=422)) == "VERIFICATION_REQUIRED"
    await acct.put(f"/settings/tax-codes/{t['id']}", {**body, "verification_reference": "Letter 12/2026"}, 200)
    await acct.post(f"/settings/tax-codes/{t['id']}/activate", expect=200)
    assert code(await acct.put(f"/settings/tax-codes/{t['id']}", body, 409)) == "INVALID_STATE_TRANSITION"


async def test_settings_templates_and_rental_defaults():
    gm = await As.user("gm")
    c = await _company(gm)
    await gm.patch("/settings", {"date_format": "YYYY-MM-DD"}, expect=200)
    assert (await gm.get("/settings/public"))["date_format"] == "YYYY-MM-DD"
    await gm.patch("/settings", {"date_format": "DD/MM/YYYY"}, expect=200)
    await gm.patch("/settings", {"default_lang": "fr"}, expect=422)

    body = {"company_id": c["id"], "template_type": "INVOICE", "language": "EN", "name": "Invoice", "body": "Dear {{tenant_name}}, total {{total}}"}
    assert code(await gm.post("/settings/templates", {**body, "body": "{{password_hash}}"}, 422)) == "UNKNOWN_PLACEHOLDER"
    ids = [(await gm.post("/settings/templates", body, 201)).json()["data"]["id"] for _ in range(2)]
    for i in ids:
        await gm.post(f"/settings/templates/{i}/activate", expect=200)
    states = {t["version"]: t["status"] for t in (await gm.get("/settings/templates"))["items"]}
    assert states == {1: "ARCHIVED", 2: "ACTIVE"}

    p1 = await property_id(gm, "P1")
    terms = {"company_id": c["id"], "property_id": p1, "due_day": 1, "grace_days": 3, "notice_days": 60, "proration_method": "DAYS_30"}
    await gm.put("/settings/rental-defaults", terms, 200)
    await gm.put("/settings/rental-defaults", {**terms, "due_day": 2}, 200)
    rows = await gm.get("/settings/rental-defaults")
    assert {r["property_code"]: r["due_day"] for r in rows if r["company_id"] == c["id"]} == {None: 5, "P1": 2}
    await gm.put("/settings/fee-codes", {"company_id": c["id"], "code": "KEY", "name_en": "Key"}, 403)


async def test_property_register():
    gm, mgr = await As.user("gm"), await As.user("propmgr")
    branches = {b["code"]: b["id"] for b in await gm.get("/branches")}
    kind = (await gm.get("/property-types"))[0]["id"]
    body = {"code": "p-50", "name_en": "New Tower", "name_km": "អគារថ្មី", "branch_id": branches["PP1"], "property_type_id": kind, "floors": 5}
    p = (await mgr.post("/properties", body, 201)).json()["data"]
    assert p["code"] == "P-50" and p["status"] == "ACTIVE"
    assert code(await mgr.post("/properties", body, 409)) == "DUPLICATE_CODE"
    await mgr.post("/properties", {**body, "code": "P-51", "branch_id": branches["SR1"]}, 404)
    assert code(await mgr.patch(f"/properties/{p['id']}", {"status": "INACTIVE"}, 1, 422)) == "READ_ONLY_FIELD"
    await mgr.patch(f"/properties/{p['id']}", {"branch_id": branches["SR1"]}, 1, 404)
    await mgr.post(f"/properties/{p['id']}/status", {"to_status": "INACTIVE", "reason": "Closed"}, 403)
    await gm.post(f"/properties/{p['id']}/status", {"to_status": "INACTIVE", "reason": "Closed"}, 200)
    assert code(await gm.post(f"/properties/{p['id']}/status", {"to_status": "INACTIVE", "reason": "Closed"}, 409)) == "INVALID_STATE_TRANSITION"
    assert [x["code"] for x in await gm.get("/properties?q=អគារថ្មី")] == ["P-50"]
    assert await gm.get("/properties?q=%25") == []  # wildcards are plain text


async def test_buildings():
    mgr = await As.user("propmgr")
    p3 = await property_id(mgr, "P3")
    b = (await mgr.post(f"/properties/{p3}/buildings", {"code": "T1", "name_en": "Tower 1", "floor_labels": ["G", "1"]}, 201)).json()["data"]
    assert code(await mgr.post(f"/properties/{p3}/buildings", {"code": "T1", "name_en": "Again"}, 409)) == "DUPLICATE_CODE"
    await mgr.put(f"/properties/{p3}/buildings/{b['id']}", {"code": "T1", "name_en": "Tower One", "floor_labels": ["G", "1", "2"]}, 200)
    assert (await mgr.get(f"/properties/{p3}"))["buildings"][0]["floor_labels"] == ["G", "1", "2"]
    p1 = await property_id(mgr, "P1")
    await mgr.put(f"/properties/{p1}/buildings/{b['id']}", {"code": "T1", "name_en": "Wrong property"}, 404)


async def test_property_scope_cannot_add_to_branch():
    owner = await As.user("owner")
    p1 = await property_id(owner, "P1")
    u = await new_user("p1adder", ["PROPMGR"], [{"scope_type": "PROPERTY", "scope_id": p1}])
    b = next(x for x in await u.get("/branches") if x["code"] == "PP1")
    kind = (await u.get("/property-types"))[0]["id"]
    r = await u.post("/properties", {"code": "P-90", "name_en": "Sneaky", "branch_id": b["id"], "property_type_id": kind}, 422)
    assert code(r) == "BRANCH_ACCESS_REQUIRED"
