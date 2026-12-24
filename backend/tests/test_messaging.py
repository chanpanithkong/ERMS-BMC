"""Notifications: AT-NTF-01/02, FR-NTF-001..011."""
import hashlib
import hmac
import json
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.models.base import utc_now
from app.models.messaging import NotificationDelivery
from app.services import channels, messaging
from tests.conftest import As, code, invoice, new_tenant, outbox_count, pay

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()


async def reach(tenant: str, lang: str = "km") -> str:
    """Give the tenant an e-mail address and a language."""
    from app.models.tenant import Tenant
    address = f"t{uuid.uuid4().hex[:10]}@example.com"
    await (await As.user("rentoff")).post(f"/tenants/{tenant}/contacts", {"contact_type": "EMAIL", "value": address}, 201)
    async with AsyncSessionLocal() as db:
        await db.execute(update(Tenant).where(Tenant.id == uuid.UUID(tenant)).values(preferred_lang=lang))
        await db.commit()
    return address


async def sent(tenant: str, event: str) -> list:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(select(NotificationDelivery).where(NotificationDelivery.tenant_id == uuid.UUID(tenant), NotificationDelivery.event == event).order_by(NotificationDelivery.created_at))).scalars())


async def remind(day: date) -> None:
    async with AsyncSessionLocal() as db:
        await messaging.run_reminders(db, day)
    await messaging.deliver()


async def test_reminder_three_days_before_in_the_language_of_the_tenant():  # AT-NTF-01
    acct, t = await As.user("accountant"), await new_tenant()
    await reach(t)
    i = await invoice(acct, t, "600", due=TODAY + timedelta(days=10))
    await remind(TODAY + timedelta(days=6))
    assert await sent(t, "RENT_DUE") == []
    n = outbox_count()
    for _ in range(2):  # running the job again sends nothing more
        await remind(TODAY + timedelta(days=7))
    [d] = await sent(t, "RENT_DUE")
    assert (d.channel, d.status, d.language, d.attempts) == ("EMAIL", "SENT", "km", 1) and outbox_count() == n + 1
    assert i["invoice_no"] in d.subject and "600.00 USD" in d.body and "វិក្កយបត្រ" in d.subject and "{" not in d.subject + d.body
    # paid in time: no overdue message; unpaid: one per step
    await remind(TODAY + timedelta(days=11))
    assert len(await sent(t, "RENT_OVERDUE")) == 1
    await pay(acct, t, "600")
    await remind(TODAY + timedelta(days=17))
    assert len(await sent(t, "RENT_OVERDUE")) == 1 and len(await sent(t, "PAYMENT_RECEIVED")) == 1


async def test_a_provider_error_is_retried_three_times(monkeypatch):  # AT-NTF-02
    acct, admin, t = await As.user("accountant"), await As.user("sysadmin"), await new_tenant()
    address = await reach(t, "en")

    async def broken(*_):
        raise ConnectionError("no route")
    good = channels.SENDERS["EMAIL"]
    monkeypatch.setitem(channels.SENDERS, "EMAIL", broken)
    await pay(acct, t, "50")  # the payment itself succeeds
    for expected in (1, 2, 3, 3):
        await messaging.deliver()
        async with AsyncSessionLocal() as db:
            await db.execute(update(NotificationDelivery).where(NotificationDelivery.tenant_id == uuid.UUID(t), NotificationDelivery.status == "QUEUED").values(next_attempt_at=utc_now()))
            await db.commit()
        assert (await sent(t, "PAYMENT_RECEIVED"))[0].attempts == expected
    [d] = await sent(t, "PAYMENT_RECEIVED")
    assert d.status == "FAILED" and "no route" in d.last_error
    seen = next(x for x in await admin.get("/notification-rules/deliveries?status=FAILED&page_size=100") if x["id"] == str(d.id))
    assert address not in json.dumps(seen) and seen["address"].endswith("@example.com")
    monkeypatch.setitem(channels.SENDERS, "EMAIL", good)
    assert (await admin.post(f"/notification-rules/deliveries/{d.id}/retry", {}, 200)).json()["data"]["status"] == "SENT"
    assert code(await admin.post(f"/notification-rules/deliveries/{d.id}/retry", {}, 409)) == "INVALID_STATE_TRANSITION"


async def test_rules_texts_and_channels():
    admin = await As.user("sysadmin")
    await (await As.user("rentoff")).get("/notification-rules", 403)
    r = await admin.get("/notification-rules")
    assert {c["code"]: c["configured"] for c in r["channels"]} == {"INAPP": True, "EMAIL": True, "SMS": False, "TELEGRAM": False}
    rule = next(x for x in r["rules"] if x["event"] == "UTILITY_DUE")
    body = {"offsets": [-5, 2], "channels": ["EMAIL"], "to_tenant": True, "staff_roles": ["ACCT"], "is_active": True}
    assert code(await admin.req("PUT", "/notification-rules/UTILITY_DUE", 422, version=1, json={**body, "channels": ["SMS"]})) == "CHANNEL_NOT_CONFIGURED"
    assert code(await admin.req("PUT", "/notification-rules/UTILITY_DUE", 422, version=1, json={**body, "offsets": []})) == "INVALID_OFFSETS"
    assert code(await admin.req("PUT", "/notification-rules/PAYMENT_RECEIVED", 422, version=1, json={**body, "offsets": [1]})) == "INVALID_OFFSETS"
    assert (await admin.req("PUT", "/notification-rules/UTILITY_DUE", 200, version=1, json=body)).json()["data"]["offsets"] == [-5, 2]
    text = {k: rule["template"][k] for k in ("subject_en", "subject_km", "body_en", "body_km")}
    assert code(await admin.req("PUT", "/notification-rules/UTILITY_DUE/template", 422, version=1, json={**text, "body_en": "Pay {password}"})) == "UNKNOWN_FIELD"
    await admin.req("PUT", "/notification-rules/UTILITY_DUE/template", 200, version=1, json={**text, "body_en": "Hello {tenant}, please pay {amount}."})
    acct, t = await As.user("accountant"), await new_tenant()
    await reach(t, "en")
    from app.models.billing import Invoice
    i = await invoice(acct, t, "45", charge="WATER", due=TODAY + timedelta(days=5))
    async with AsyncSessionLocal() as db:
        await db.execute(update(Invoice).where(Invoice.id == uuid.UUID(i["id"])).values(invoice_type="UTILITY"))
        await db.commit()
    await remind(TODAY)
    [d] = await sent(t, "UTILITY_DUE")
    assert d.body.startswith("Hello Payer") and d.body.endswith("please pay 45.00.")


async def test_optional_messages_can_be_refused_and_delivery_is_reported(monkeypatch):
    from app.models.messaging import MessagePreference
    acct, t = await As.user("accountant"), await new_tenant()
    await reach(t, "en")
    async with AsyncSessionLocal() as db:
        db.add(MessagePreference(tenant_id=uuid.UUID(t), essential_only=True))
        await db.commit()
    await invoice(acct, t, "70", due=TODAY + timedelta(days=3))
    await remind(TODAY)
    assert await sent(t, "RENT_DUE") == []
    await remind(TODAY + timedelta(days=4))
    [d] = await sent(t, "RENT_OVERDUE")
    # the gateway confirms with a signed message
    monkeypatch.setattr(get_settings(), "DELIVERY_REPORT_SECRET", "report-secret")
    async with AsyncSessionLocal() as db:
        await db.execute(update(NotificationDelivery).where(NotificationDelivery.id == d.id).values(provider_ref="GW-1"))
        await db.commit()
    body = json.dumps({"id": "GW-1", "status": "delivered"}).encode()
    good = hmac.new(b"report-secret", body, hashlib.sha256).hexdigest()
    for signature, expect in (("bad", 404), (good, 200)):
        assert (await acct.http.post("/api/v1/notification-rules/delivery-report", content=body, headers={"X-Signature": signature})).status_code == expect
    assert (await sent(t, "RENT_OVERDUE"))[0].status == "DELIVERED"


async def test_staff_events_and_late_approvals():
    from app.models.auth import ApprovalRequest, Notification
    async with AsyncSessionLocal() as db:
        q = ApprovalRequest(id=uuid.uuid4(), request_type="REFUND", entity_type="TEST", entity_id="x", title="Discount of 90 USD", approver_roles=["GM"], status="PENDING", requested_by=uuid.UUID((await As.user("rentoff")).me["id"]))
        db.add(q)
        await db.flush()
        q.created_at = utc_now() - timedelta(hours=30)
        await db.commit()
    await remind(TODAY)
    await remind(TODAY)
    gm = await As.user("gm")
    async with AsyncSessionLocal() as db:
        found = list((await db.execute(select(Notification).where(Notification.user_id == uuid.UUID(gm.me["id"]), Notification.title.contains("Discount of 90 USD")))).scalars())
    assert len(found) == 1
