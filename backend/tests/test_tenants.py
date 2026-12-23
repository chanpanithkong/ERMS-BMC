"""TEN acceptance tests (FR-TEN-001..013, AT-TEN-01/02, TC-SEC-004)."""
import io
import itertools

import pytest
from openpyxl import load_workbook
from sqlalchemy import select, text

from app.core.database import AsyncSessionLocal
from app.models.tenant import TenantIdentification
from app.services.tenant_service import name_key
from tests.conftest import As, code

pytestmark = pytest.mark.asyncio(loop_scope="session")
_n = itertools.count(1)


async def branch(u: As, c: str = "PP1") -> str:
    return next(b["id"] for b in await u.get("/branches") if b["code"] == c)


async def body(u: As, **over) -> dict:
    n = next(_n)
    return {"branch_id": await branch(u), "tenant_type": "INDIVIDUAL", "name_en": f"Unique Person {n}", "contacts": [{"contact_type": "PHONE", "value": f"0977{n:05d}"}], **over}


async def make(u: As, **over) -> dict:
    return (await u.post("/tenants", await body(u, **over), 201)).json()["data"]


async def test_individual_registration():
    u = await As.user("rentoff")
    t = await make(u, name_km="មនុស្ស តែមួយ", nationality="Cambodian", identification={"id_type": "NATIONAL_ID", "id_number": "098765432"},
                   relationships=[{"relation_type": "EMERGENCY_CONTACT", "name": "Sister", "phone": "012 999 888"}],
                   addresses=[{"address_type": "RESIDENTIAL", "address": {"km": {"commune": "បឹងកេងកង១"}}}])
    assert t["tenant_code"].startswith("T-") and t["status"] == "PROSPECT"
    t2 = await make(u)
    assert int(t2["tenant_code"][2:]) == int(t["tenant_code"][2:]) + 1
    p = await u.get(f"/tenants/{t['id']}")
    assert p["relationships"][0]["phone"] == "012999888" and p["identifications"][0]["number_masked"].endswith("432")
    assert code(await u.post("/tenants", await body(u, gender="MALE"), 422)) == "FIELD_NOT_ENABLED"
    assert code(await u.post("/tenants", await body(u, contacts=[{"contact_type": "EMAIL", "value": "a@example.com"}]), 422)) == "PHONE_REQUIRED"
    await u.post("/tenants", await body(u, contacts=[{"contact_type": "PHONE", "value": "12"}]), 422)


async def test_business_registration():
    u = await As.user("rentoff")
    assert code(await u.post("/tenants", await body(u, tenant_type="BUSINESS"), 422)) == "REGISTRATION_REQUIRED"
    t = await make(u, tenant_type="BUSINESS", registration_no="REG-77 88", trading_name_en="Shop",
                   relationships=[{"relation_type": "REPRESENTATIVE", "name": "Mr Agent"}])
    dup = await u.post("/tenants", await body(u, tenant_type="BUSINESS", registration_no="reg7788"), 409)
    assert dup.json()["error"]["details"]["matches"][0]["tenant_code"] == t["tenant_code"]


async def test_at_ten_01_duplicate_needs_confirmation_and_never_merges():
    off, mgr = await As.user("rentoff"), await As.user("propmgr")
    first = await make(off, contacts=[{"contact_type": "PHONE", "value": "012 345 678"}])
    before = await mgr.get(f"/tenants/{first['id']}")
    again = await body(off, contacts=[{"contact_type": "PHONE", "value": "+855 12 345 678"}])
    r = await off.post("/tenants", again, 409)
    m = r.json()["error"]["details"]["matches"]
    assert code(r) == "POSSIBLE_DUPLICATE" and m[0]["tenant_code"] == first["tenant_code"] and m[0]["reasons"] == ["PHONE"]
    confirm = {**again, "confirm_duplicate": True, "duplicate_reason": "Brothers sharing a phone"}
    assert code(await off.post("/tenants", confirm, 403)) == "APPROVAL_REQUIRED"
    assert code(await mgr.post("/tenants", {**confirm, "duplicate_reason": None}, 422)) == "REASON_REQUIRED"
    made = (await mgr.post("/tenants", confirm, 201)).json()["data"]
    assert made["id"] != first["id"]
    assert await mgr.get(f"/tenants/{first['id']}") == before
    log = await (await As.user("auditor")).get(f"/audit-logs?entity_id={made['id']}&action=duplicate_confirmed")
    assert log[0]["reason"] == "Brothers sharing a phone"


async def test_duplicate_rules_on_id_name_and_update():
    u = await As.user("rentoff")
    a = await make(u, name_en="Vong  Samnang", identification={"id_type": "PASSPORT", "id_number": "N 0123-456", "issuing_country": "Vietnam"})
    r = await u.post("/tenants", await body(u, identification={"id_type": "PASSPORT", "id_number": "n0123456", "issuing_country": "Vietnam"}), 409)
    assert r.json()["error"]["details"]["matches"][0]["reasons"] == ["IDENTIFICATION"]
    r = await u.post("/tenants", await body(u, name_en="SAMNANG VONG"), 409)
    assert r.json()["error"]["details"]["matches"][0]["tenant_code"] == a["tenant_code"]
    b = await make(u)
    assert code(await u.patch(f"/tenants/{b['id']}", {"name_en": "Vong Samnang"}, 1, 409)) == "POSSIBLE_DUPLICATE"
    phone = (await u.get(f"/tenants/{a['id']}"))["contacts"][0]["value"]
    assert code(await u.post(f"/tenants/{b['id']}/contacts", {"contact_type": "PHONE", "value": phone}, 409)) == "POSSIBLE_DUPLICATE"
    assert name_key("សុខ\u200bភក្តី") == name_key("សុខភក្តី")


async def test_duplicate_outside_scope_hides_identity():
    owner, off = await As.user("owner"), await As.user("rentoff")
    await make(owner, branch_id=await branch(owner, "SR1"), name_en="Hidden Northerner", contacts=[{"contact_type": "PHONE", "value": "0888777666"}])
    r = await off.post("/tenants", await body(off, contacts=[{"contact_type": "PHONE", "value": "0888777666"}]), 409)
    m = r.json()["error"]["details"]["matches"][0]
    assert m["in_scope"] is False and m["tenant_id"] is None and "Hidden" not in r.text


async def test_at_ten_02_and_tc_sec_004_identification_protected():
    off = await As.user("rentoff")
    number = "112233445"
    t = await make(off, identification={"id_type": "NATIONAL_ID", "id_number": number})
    for name in ("cashier", "auditor", "viewer"):
        r = await (await As.user(name)).req("GET", f"/tenants/{t['id']}", 200)
        assert number not in r.text and "identifications" not in r.json()["data"]
    assert "contacts" not in await (await As.user("cashier")).get(f"/tenants/{t['id']}")
    profile = await off.req("GET", f"/tenants/{t['id']}", 200)
    rec = profile.json()["data"]["identifications"][0]
    assert number not in profile.text and not {"number_enc", "number_hash"} & set(rec)
    r = await off.post(f"/tenants/{t['id']}/identifications/{rec['id']}/reveal", expect=200)
    assert r.json()["data"]["id_number"] == number
    await (await As.user("cashier")).post(f"/tenants/{t['id']}/identifications/{rec['id']}/reveal", expect=403)
    async with AsyncSessionLocal() as db:
        assert number not in (await db.execute(select(TenantIdentification.number_enc).where(TenantIdentification.number_masked == rec["number_masked"]))).scalars().first()
        dump = " ".join(str(x) for x in (await db.execute(text("SELECT old_values, new_values, reason FROM audit_logs"))).all())
    assert number not in dump  # FR-AUD-004
    logs = await (await As.user("auditor")).get(f"/audit-logs?entity_id={t['id']}")
    assert {"tenant.sensitive_viewed", "tenant.identification_revealed"} <= {x["action"] for x in logs}

    x = await off.req("GET", "/tenants/export", 200)
    cells = [str(c.value) for r in load_workbook(io.BytesIO(x.content)).active.iter_rows() for c in r if c.value]
    assert t["tenant_code"] in cells and not any(number in c for c in cells)
    await (await As.user("cashier")).get("/tenants/export", 403)


async def test_contacts_addresses_relationships():
    u = await As.user("rentoff")
    t = await make(u)
    base = f"/tenants/{t['id']}"
    only = (await u.get(base))["contacts"][0]
    assert code(await u.delete(f"{base}/contacts/{only['id']}", 409)) == "PHONE_REQUIRED"
    await u.post(f"{base}/contacts", {"contact_type": "PHONE", "value": "0966555444", "is_primary": True}, 201)
    await u.post(f"{base}/contacts", {"contact_type": "MESSAGING", "value": "@telegram_user", "label": "Telegram"}, 201)
    await u.post(f"{base}/contacts", {"contact_type": "EMAIL", "value": "not-an-email"}, 422)
    await u.delete(f"{base}/contacts/{only['id']}", 200)
    await u.post(f"{base}/addresses", {"address_type": "BILLING", "address": {"en": {"street": "St. 1"}}}, 201)
    assert code(await u.post(f"{base}/relationships", {"relation_type": "CO_TENANT", "related_tenant_id": t["id"], "name": "Self"}, 422)) == "SELF_RELATIONSHIP"
    p = await u.get(base)
    assert len(p["contacts"]) == 2 and p["addresses"][0]["address_type"] == "BILLING"
    assert [x["phone"] for x in await u.get(f"/tenants?q={t['tenant_code']}")] == ["0966555444"]
    assert [x["id"] for x in await u.get("/tenants?q=966 555 444")] == [t["id"]]
    assert await (await As.user("viewer")).get("/tenants?q=966555444") == []  # no searching by data the user cannot see


async def test_status_flags_with_reason():
    off, mgr = await As.user("rentoff"), await As.user("propmgr")
    t = await make(off)
    url = f"/tenants/{t['id']}/status"
    await off.post(url, {"to_status": "FLAGGED", "reason": "Late payer"}, 403)
    await mgr.post(url, {"to_status": "FLAGGED"}, 422)
    await mgr.post(url, {"to_status": "FLAGGED", "reason": "Late payer"}, 200)
    assert code(await mgr.post(url, {"to_status": "INACTIVE", "reason": "Gone"}, 409)) == "INVALID_STATE_TRANSITION"
    assert (await mgr.post(url, {"to_status": "UNFLAG", "reason": "Paid up"}, 200)).json()["data"]["status"] == "PROSPECT"
    await mgr.post(url, {"to_status": "INACTIVE", "reason": "Not interested"}, 200)
    await mgr.post(url, {"to_status": "ACTIVE", "reason": "By hand"}, 422)  # only an agreement makes a tenant active


async def test_notes_visible_to_authorised_staff_only():
    off = await As.user("rentoff")
    t = await make(off)
    n = (await off.post(f"/tenants/{t['id']}/notes", {"kind": "COMPLAINT", "category": "Noise", "note_date": "2026-12-01", "body": "Loud music at night"}, 201)).json()["data"]
    await off.post(f"/tenants/{t['id']}/notes/{n['id']}/status", {"status": "RESOLVED"}, 200)
    assert (await off.get(f"/tenants/{t['id']}"))["notes"][0]["status"] == "RESOLVED"
    for name in ("cashier", "auditor"):
        assert "Loud music" not in (await (await As.user(name)).req("GET", f"/tenants/{t['id']}", 200)).text
    assert not [x for x in await (await As.user("auditor")).get(f"/audit-logs?entity_id={t['id']}") if "Loud" in str(x)]
