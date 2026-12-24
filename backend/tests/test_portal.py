"""Tenant portal and online payment: separation of tenants, signed messages, one payment per attempt."""
import json
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.core.database import AsyncSessionLocal
from app.models.billing import Payment
from app.models.portal import OnlinePayment, PortalToken
from app.services import online_payment as online
from tests.conftest import As, code, invoice, last_link_token, new_client, new_tenant, pay
from tests.test_messaging import reach
from tests.test_payments import balanced
from tests.test_utilities import tenancy

pytestmark = pytest.mark.asyncio(loop_scope="session")
P = "/api/v1/portal"
HEAD = {"X-Requested-With": "ERMS-PORTAL"}
SECRET = "Quiet#River-2026"


async def switch(**options) -> None:
    await (await As.user("sysadmin")).put("/settings/options", options, 200)


@pytest.fixture(autouse=True)
def sandbox(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "ONLINE_PAYMENT_PROVIDER", "SANDBOX")


async def signed_in(tenant: str):
    await switch(portal_enabled=True)
    address = await reach(tenant, "en")
    await (await As.user("rentoff")).post(f"/tenants/{tenant}/portal-accounts", {"email": address}, 201)
    http = new_client()
    r = await http.post(f"{P}/auth/password", json={"token": last_link_token(address), "new_password": SECRET})
    assert r.status_code == 200, r.text
    r = await http.post(f"{P}/auth/login", json={"email": address.upper(), "password": SECRET})
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower() and "samesite=strict" in r.headers["set-cookie"].lower()
    http.headers.update(HEAD)
    return http, address


async def test_access_is_by_invitation_and_ends():
    t, off = await new_tenant(), await As.user("rentoff")
    await switch(portal_enabled=False)
    address = await reach(t)
    assert code(await off.post(f"/tenants/{t}/portal-accounts", {}, 409)) == "PORTAL_OFF"
    assert (await new_client().post(f"{P}/auth/login", json={"email": address, "password": "x"})).status_code == 404
    await switch(portal_enabled=True)
    assert code(await off.post(f"/tenants/{t}/portal-accounts", {"email": "stranger@example.com"}, 422)) == "EMAIL_NOT_ON_FILE"
    await (await As.user("viewer")).post(f"/tenants/{t}/portal-accounts", {}, 403)
    http, address = await signed_in(await new_tenant())
    assert (await http.get(f"{P}/me")).json()["data"]["email"] == address
    # a link works once
    assert (await http.post(f"{P}/auth/password", json={"token": last_link_token(address), "new_password": SECRET + "x"})).status_code == 400
    # a write without the header is refused, a staff token opens nothing, the portal cookie opens no staff page
    assert (await http.post(f"{P}/messages/read", headers={"X-Requested-With": "other"})).status_code == 403
    gm = await As.user("gm")
    await gm.get("/portal/me", 401)
    assert (await http.get("/api/v1/tenants")).status_code == 401
    # idle for too long
    async with AsyncSessionLocal() as db:
        from datetime import timedelta
        from app.models.base import utc_now
        await db.execute(update(PortalToken).where(PortalToken.purpose == "SESSION", PortalToken.ended_at.is_(None)).values(last_seen_at=utc_now() - timedelta(hours=2)))
        await db.commit()
    assert (await http.get(f"{P}/me")).status_code == 401


async def test_wrong_passwords_lock_and_suspension_ends_sessions():
    t = await new_tenant()
    http, address = await signed_in(t)
    off = await As.user("rentoff")
    [a] = (await off.get(f"/tenants/{t}/portal-accounts"))["accounts"]
    other = new_client()
    for _ in range(5):
        assert (await other.post(f"{P}/auth/login", json={"email": address, "password": "wrong"})).status_code == 401
    assert (await other.post(f"{P}/auth/login", json={"email": address, "password": SECRET})).status_code == 401
    assert (await http.get(f"{P}/me")).status_code == 200  # guessing does not throw the tenant out
    await off.post(f"/tenants/{t}/portal-accounts/{a['id']}/suspend", {}, 200)
    assert (await http.get(f"{P}/me")).status_code == 401
    assert (await other.post(f"{P}/auth/forgot", json={"email": "nobody@example.com"})).json() == (await other.post(f"{P}/auth/forgot", json={"email": address})).json() | {}


async def test_a_tenant_sees_only_their_own_records():
    acct = await As.user("accountant")
    aid, unit = await tenancy()
    a = await (await As.user("rentoff")).get(f"/agreements/{aid}")
    mine = next(p["tenant_id"] for p in a["parties"] if p["role"] == "PRIMARY")
    http, _ = await signed_in(mine)
    foreign = await new_tenant()
    other, draft = await invoice(acct, foreign, "99"), await invoice(acct, mine, "77", issue=False)
    own = await invoice(acct, mine, "120")
    paid = await pay(acct, foreign, "99")
    rows = (await http.get(f"{P}/invoices?page_size=100")).json()["data"]
    assert own["id"] in {r["id"] for r in rows} and not {other["id"], draft["id"]} & {r["id"] for r in rows}
    assert (await http.get(f"{P}/invoices/{own['id']}/pdf")).content[:4] == b"%PDF"
    for path in (f"/invoices/{other['id']}/pdf", f"/invoices/{draft['id']}/pdf", f"/payments/{paid['id']}/receipt"):
        assert (await http.get(P + path)).status_code == 404
    assert (await http.post(f"{P}/online-payments", json={"invoice_ids": [other["id"]]})).status_code == 422
    me = (await http.get(f"{P}/me")).json()["data"]
    assert [x["agreement_no"] for x in me["agreements"]] == [a["agreement_no"]] and me["agreements"][0]["units"]
    # repairs: only for the own unit
    q = (await http.get(f"{P}/requests")).json()["data"]
    assert [u["id"] for u in q["units"]] == [unit]
    from tests.conftest import make_unit
    body = {"unit_id": unit, "category_id": q["categories"][0]["id"], "title": "No water", "description": "Since this morning"}
    assert (await http.post(f"{P}/requests", json={**body, "unit_id": await make_unit(f"X-{uuid.uuid4().hex[:6].upper()}")})).status_code == 422
    r = await http.post(f"{P}/requests", json=body)
    assert r.status_code == 201, r.text
    seen = await (await As.user("propmgr")).get(f"/maintenance/requests/{r.json()['data']['id']}")
    assert (seen["source"], seen["status"]) == ("TENANT", "SUBMITTED")
    # their inbox, and the choice of language
    box = (await http.get(f"{P}/messages")).json()["data"]
    assert any(r.json()["data"]["request_no"] in m["subject"] for m in box)
    await http.post(f"{P}/messages/read")
    await http.patch(f"{P}/me", json={"language": "km", "essential_only": True})
    me = (await http.get(f"{P}/me")).json()["data"]
    assert (me["language"], me["essential_only"], me["unread"]) == ("km", True, 0)


async def begin(http, *invoices) -> dict:
    r = await http.post(f"{P}/online-payments", json={"invoice_ids": [i["id"] for i in invoices]})
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def tell(o: dict, event: str | None = None, signature: str | None = None, **changes):
    body = json.dumps({"event_id": event or uuid.uuid4().hex, "reference": o["id"], "status": "PAID", "amount": o["amount"], "currency": o["currency"], "transaction": f"TX-{uuid.uuid4().hex[:8]}", **changes}).encode()
    return await new_client().post("/api/v1/payments/online/webhook", content=body, headers={"X-Signature": signature or online.sign(body)})


async def payments_of(tenant: str) -> list:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(select(Payment).where(Payment.tenant_id == uuid.UUID(tenant)))).scalars())


async def test_online_payment_counts_once_and_only_when_signed():
    acct, t = await As.user("accountant"), await new_tenant()
    http, _ = await signed_in(t)
    a, b = await invoice(acct, t, "100"), await invoice(acct, t, "50.50")
    o = await begin(http, a, b)
    assert (Decimal(o["amount"]), o["status"]) == (Decimal("150.50"), "PENDING") and (await begin(http, a, b))["id"] == o["id"]
    assert (await tell(o, signature="0" * 64)).status_code == 400 and await payments_of(t) == []
    assert (await tell(o, "EV-" + o["id"])).json()["data"]["outcome"] == "PAID"
    assert (await tell(o, "EV-" + o["id"])).json()["data"]["outcome"] == "REPEATED"
    [p] = await payments_of(t)
    assert (p.method, p.amount) == ("E_PAYMENT", Decimal("150.50"))
    assert {(await acct.get(f"/invoices/{i['id']}"))["status"] for i in (a, b)} == {"PAID"}
    assert (await http.get(f"{P}/payments/{p.id}/receipt")).content[:4] == b"%PDF"
    # a second transaction for the same attempt is not booked silently
    assert (await tell(o)).json()["data"]["outcome"] == "SECOND_PAYMENT" and len(await payments_of(t)) == 1
    await balanced()


async def test_doubtful_online_payments_wait_for_the_accountant():
    acct, t = await As.user("accountant"), await new_tenant()
    http, _ = await signed_in(t)
    a = await invoice(acct, t, "100")
    o = await begin(http, a)
    assert (await tell(o, amount="90")).json()["data"]["outcome"] == "REVIEW" and await payments_of(t) == []
    row = next(x for x in await acct.get("/online-payments?status=REVIEW&page_size=100") if x["id"] == o["id"])
    assert "90" in row["note"]
    await (await As.user("viewer")).post(f"/online-payments/{o['id']}/checked", {"reason": "Looked at it"}, 403)
    assert (await acct.post(f"/online-payments/{o['id']}/checked", {"reason": "Returned by the provider"}, 200)).json()["data"]["status"] == "CHECKED"
    # paid at the office in the meantime: the money becomes a credit
    o = await begin(http, a)
    await pay(acct, t, "60")
    assert (await tell(o)).json()["data"]["outcome"] == "PAID"
    [credit] = await acct.get(f"/tenant-credits?tenant_id={t}")
    assert credit["remaining"] == "60.00" and (await acct.get(f"/invoices/{a['id']}"))["status"] == "PAID"
    assert (await tell({**o, "id": str(uuid.uuid4())})).json()["data"]["outcome"] == "UNKNOWN"
    # the simulator plays the same message
    b = await invoice(acct, t, "10")
    o = await begin(http, b)
    assert (await http.post(f"{P}/online-payments/{o['id']}/simulate", json={"outcome": "FAILED"})).status_code == 200
    assert (await http.get(f"{P}/online-payments/{o['id']}")).json()["data"]["status"] == "FAILED"
    o = await begin(http, b)
    assert (await http.post(f"{P}/online-payments/{o['id']}/simulate", json={"outcome": "PAID"})).json()["data"]["outcome"] == "PAID"
    await balanced()


async def test_old_attempts_expire_but_late_money_is_kept():
    from datetime import timedelta
    from app.models.base import utc_now
    acct, t = await As.user("accountant"), await new_tenant()
    http, _ = await signed_in(t)
    o = await begin(http, await invoice(acct, t, "30"))
    async with AsyncSessionLocal() as db:
        await db.execute(update(OnlinePayment).where(OnlinePayment.id == uuid.UUID(o["id"])).values(created_at=utc_now() - timedelta(hours=25)))
        await db.commit()
        await online.expire(db)
    assert (await http.get(f"{P}/online-payments/{o['id']}")).json()["data"]["status"] == "EXPIRED"
    assert (await tell(o)).json()["data"]["outcome"] == "PAID" and len(await payments_of(t)) == 1
