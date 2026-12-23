"""AUTH acceptance tests (FR-AUTH-001..013, AT-AUTH-01..03, TC-SEC-001/002)."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.core.database import AsyncSessionLocal
from app.core.security import generate_totp_code, hash_opaque_token
from app.models.auth import LoginHistory, RefreshToken, User, UserSession, UserToken
from app.models.base import utc_now
from app.services.approval_service import create_request
from app.core.deps import load_current_user
from app.services.seed import DEMO_PASSWORD
from tests.conftest import API, As, code, last_link_token, new_client, new_user, outbox_count, property_id

pytestmark = pytest.mark.asyncio(loop_scope="session")
CSRF = {"X-Requested-With": "ERMS"}
NEW = "Fresh#Horizon81x"


async def test_sign_in_refresh_rotation_and_sign_out():
    async with new_client() as c:
        r = await c.post(f"{API}/auth/login", json={"username": "viewer@example.com", "password": DEMO_PASSWORD})
        assert r.status_code == 200
        cookie = r.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie and "refresh" not in r.text
        first = c.cookies["refresh_token"]
        assert code(await c.post(f"{API}/auth/refresh")) == "CSRF_HEADER_MISSING"
        r = await c.post(f"{API}/auth/refresh", headers=CSRF)
        token = r.json()["data"]["access_token"]
        auth = {"Authorization": f"Bearer {token}"}
        assert c.cookies["refresh_token"] != first
        assert (await c.get(f"{API}/auth/me", headers=auth)).status_code == 200
        assert (await c.post(f"{API}/auth/logout", headers=auth)).status_code == 200
        assert (await c.get(f"{API}/auth/me", headers=auth)).status_code == 401


async def test_reused_refresh_token_ends_the_session():
    u = await As.user("viewer")
    stolen = u.http.cookies["refresh_token"]
    assert (await u.http.post(f"{API}/auth/refresh", headers=CSRF)).status_code == 200
    old = {**CSRF, "Cookie": f"refresh_token={stolen}"}
    async with new_client() as other:
        assert (await other.post(f"{API}/auth/refresh", headers=old)).status_code == 200  # within the grace period (reloaded page)
    async with AsyncSessionLocal() as db:
        await db.execute(update(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(stolen)).values(used_at=utc_now() - timedelta(seconds=11)))
        await db.commit()
    async with new_client() as thief:
        assert (await thief.post(f"{API}/auth/refresh", headers=old)).status_code == 401
    await u.get("/auth/me", 401)


async def test_passwords_hashed_policy_and_history():
    u = await new_user("pwtest", ["READONLY"], [])
    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(User.password_hash).where(User.username == "pwtest"))).scalar().startswith("$argon2id$")
    current = "Another#Pass77x"
    for weak in ("short1!A", "alllowercase1!", "Password12345!"):
        r = await u.post("/auth/change-password", {"current_password": current, "new_password": weak}, 422)
        assert code(r) == "PASSWORD_POLICY"
    r = await u.post("/auth/change-password", {"current_password": current, "new_password": current}, 422)
    assert code(r) == "PASSWORD_REUSED"
    await u.post("/auth/change-password", {"current_password": current, "new_password": NEW}, 200)
    await As.user("pwtest", NEW)


async def test_password_reset_single_use_and_silent(client):
    u = await new_user("resetme", ["READONLY"], [])
    before = outbox_count()
    unknown = await client.post(f"{API}/auth/password-reset", json={"email": "nobody@example.com"})
    assert outbox_count() == before
    known = await client.post(f"{API}/auth/password-reset", json={"email": "resetme@example.com"})
    assert (unknown.status_code, unknown.json()) == (known.status_code, known.json()) and known.status_code == 202
    body = {"token": last_link_token("resetme@example.com"), "new_password": NEW}
    assert (await client.post(f"{API}/auth/password-reset/confirm", json=body)).status_code == 200
    await u.get("/auth/me", 401)
    assert code(await client.post(f"{API}/auth/password-reset/confirm", json={**body, "new_password": NEW + "2"})) == "INVALID_LINK"


async def test_expired_reset_link(client):
    await new_user("lateuser", ["READONLY"], [])
    await client.post(f"{API}/auth/password-reset", json={"email": "lateuser@example.com"})
    async with AsyncSessionLocal() as db:
        await db.execute(update(UserToken).where(UserToken.purpose == "RESET", UserToken.used_at.is_(None)).values(expires_at=utc_now() - timedelta(seconds=1)))
        await db.commit()
    r = await client.post(f"{API}/auth/password-reset/confirm", json={"token": last_link_token("lateuser@example.com"), "new_password": NEW})
    assert code(r) == "INVALID_LINK"


async def test_deactivation_is_immediate():
    admin, u = await As.user("sysadmin"), await new_user("leaver", ["READONLY"], [])
    await admin.post(f"/users/{u.me['id']}/deactivate", {"reason": "Left the company"}, 200)
    await u.get("/auth/me", 401)
    async with new_client() as c:
        r = await c.post(f"{API}/auth/login", json={"username": "leaver", "password": "Another#Pass77x"})
        assert code(r) == "INVALID_CREDS"
    assert any(x["username"] == "leaver" and x["status"] == "INACTIVE" for x in await admin.get("/users"))


async def test_lockout_after_five_failures(client):
    await new_user("lockme", ["READONLY"], [])
    for name in ("lockme", "no-such-user"):  # a lock must not reveal whether the account exists
        for _ in range(5):
            assert (await client.post(f"{API}/auth/login", json={"username": name, "password": "wrong"})).status_code == 401
        r = await client.post(f"{API}/auth/login", json={"username": name, "password": "Another#Pass77x"})
        assert code(r) == "ACCOUNT_LOCKED" and int(r.headers["Retry-After"]) > 0
    async with AsyncSessionLocal() as db:
        await db.execute(update(LoginHistory).where(LoginHistory.username_attempted == "lockme").values(created_at=utc_now() - timedelta(minutes=16)))
        await db.commit()
    await As.user("lockme", "Another#Pass77x")


async def test_ip_rate_limit(client, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "LOGIN_RATE_PER_MINUTE_IP", 3)
    for i in range(3):
        await client.post(f"{API}/auth/login", json={"username": f"spray{i}", "password": "x"})
    assert code(await client.post(f"{API}/auth/login", json={"username": "spray9", "password": "x"})) == "RATE_LIMITED"


@pytest.mark.parametrize("values", [{"last_seen_at": timedelta(minutes=31)}, {"expires_at": timedelta(seconds=1)}])
async def test_idle_and_absolute_timeout(values):
    u = await As.user("viewer")
    async with AsyncSessionLocal() as db:
        sid = (await db.execute(select(UserSession.id).where(UserSession.user_id == uuid.UUID(u.me["id"])).order_by(UserSession.created_at.desc()).limit(1))).scalar()
        await db.execute(update(UserSession).where(UserSession.id == sid).values(**{k: utc_now() - v for k, v in values.items()}))
        await db.commit()
    await u.get("/auth/me", 401)
    assert (await u.http.post(f"{API}/auth/refresh", headers=CSRF)).status_code == 401


async def test_sessions_listed_and_revoked_by_user_and_admin():
    a, b = await As.user("inspector"), await As.user("inspector")
    other = next(s for s in await a.get("/auth/sessions") if s["current"] is False)
    assert (await (await As.user("viewer")).delete(f"/auth/sessions/{other['id']}")).status_code == 404
    current_b = next(s for s in await b.get("/auth/sessions") if s["current"])
    await a.delete(f"/auth/sessions/{current_b['id']}", 200)
    await b.get("/auth/me", 401)
    await (await As.user("sysadmin")).post(f"/users/{a.me['id']}/sessions/revoke", expect=200)
    await a.get("/auth/me", 401)


async def test_mfa_required_by_role():
    admin = await As.user("sysadmin")
    role = (await admin.post("/roles", {"code": "MFAROLE", "name_en": "Needs MFA"}, 201)).json()["data"]
    await admin.patch(f"/roles/{role['id']}", {"mfa_required": True}, expect=200)
    u = await new_user("mfauser", ["MFAROLE", "READONLY"], [])
    assert code(await u.get("/dashboard/summary", 403)) == "MFA_SETUP_REQUIRED"
    secret = (await u.post("/auth/mfa/setup", {"password": "Another#Pass77x"}, 200)).json()["data"]["secret"]
    await u.post("/auth/mfa/enable", {"code": generate_totp_code(secret)}, 200)
    await u.get("/dashboard/summary")
    async with new_client() as c:
        login = {"username": "mfauser", "password": "Another#Pass77x"}
        assert (await c.post(f"{API}/auth/login", json=login)).json()["data"] == {"mfa_required": True}
        assert code(await c.post(f"{API}/auth/login", json={**login, "totp_code": "000000"})) == "INVALID_MFA"
        assert "access_token" in (await c.post(f"{API}/auth/login", json={**login, "totp_code": generate_totp_code(secret)})).json()["data"]


async def test_at_auth_01_out_of_scope_is_404_and_logged():
    owner, mgr = await As.user("owner"), await As.user("propmgr")
    p2 = await property_id(owner, "P2")
    assert {p["code"] for p in await mgr.get("/properties")} == {"P1", "P3"}
    await mgr.get(f"/properties/{p2}", 404)
    await mgr.patch(f"/properties/{p2}", {"name_en": "Hijacked"}, 1, 404)
    foreign = next(t for t in await owner.get("/tenants") if t["branch_code"] == "SR1")
    await mgr.get(f"/tenants/{foreign['id']}", 404)
    logs = await (await As.user("auditor")).get(f"/audit-logs?entity_id={p2}&action=access.denied")
    assert logs and logs[0]["username"] == "propmgr"
    nobody = await new_user("noscope", ["GM"], [])
    assert await nobody.get("/properties") == [] and await nobody.get("/tenants") == []


async def test_property_scope_is_narrower_than_branch():
    owner = await As.user("owner")
    p1, p3 = await property_id(owner, "P1"), await property_id(owner, "P3")
    u = await new_user("onlyp1", ["PROPMGR"], [{"scope_type": "PROPERTY", "scope_id": p1}])
    assert [p["code"] for p in await u.get("/properties")] == ["P1"]
    await u.get(f"/properties/{p3}", 404)


async def test_at_auth_02_financial_role_needs_owner_or_gm():
    admin, target = await As.user("sysadmin"), await new_user("newcashier", [], [])
    cashier = next(r for r in await admin.get("/roles") if r["code"] == "CASHIER")
    r = await admin.post(f"/users/{target.me['id']}/roles", {"role_id": cashier["id"]}, 201)
    assert r.json()["data"]["status"] == "PENDING"
    assert not (await target.get("/auth/me"))["permissions"]
    r = await admin.post(f"/users/{admin.me['id']}/roles", {"role_id": cashier["id"]}, 403)
    assert code(r) == "SOD_VIOLATION"
    gm = await As.user("gm")
    req = next(a for a in await gm.get("/approvals") if "newcashier" in a["title"])
    assert (await admin.post(f"/approvals/{req['id']}/approve", {})).status_code == 403
    await gm.post(f"/approvals/{req['id']}/approve", {}, 200)
    assert (await target.get("/auth/me"))["permissions"]["payments"]["can_create"] is True
    assert code(await gm.post(f"/approvals/{req['id']}/approve", {}, 409)) == "INVALID_STATE_TRANSITION"


async def test_administrator_cannot_widen_a_role_alone():
    admin, owner = await As.user("sysadmin"), await As.user("owner")
    roles = {r["code"]: r for r in await admin.get("/roles")}
    r = await admin.put(f"/roles/{roles['SYSADMIN']['id']}/permissions", {"permissions": [{"module": "payments", "can_view": True, "can_create": True}]}, 403)
    assert code(r) == "SOD_VIOLATION"
    role = (await admin.post("/roles", {"code": "HELPER", "name_en": "Helper"}, 201)).json()["data"]
    r = await admin.put(f"/roles/{role['id']}/permissions", {"permissions": [
        {"module": "properties", "can_view": True}, {"module": "payments", "can_view": True, "can_create": True}]}, 200)
    assert r.json()["data"]["applied"] == 1 and set(r.json()["data"]["pending"]) == {"payments.view", "payments.create"}
    req = next(a for a in await owner.get("/approvals") if "Helper" in a["title"])
    await owner.post(f"/approvals/{req['id']}/reject", {"comment": "Not needed"}, 200)
    helper = next(r for r in await admin.get("/roles") if r["code"] == "HELPER")
    assert not next(p for p in helper["permissions"] if p["module"] == "payments")["can_create"]


async def _refund_request(amount: str) -> str:
    """Refund documents come in Phase 3; the approval engine they will use is tested directly."""
    async with AsyncSessionLocal() as db:
        uid = (await db.execute(select(User.id).where(User.username == "accountant"))).scalar()
        cu = await load_current_user(db, uid)
        r = await create_request(db, cu, request_type="REFUND_TEST", title=f"Refund {amount}", entity_type="Refund", entity_id=uuid.uuid4(),
                                 approver_roles=["PROPMGR"], limit_type="REFUND", amount=Decimal(amount))
        await db.commit()
        return str(r.id)


async def test_at_auth_03_above_limit_moves_to_next_approver():
    mgr, gm = await As.user("propmgr"), await As.user("gm")
    rid = await _refund_request("800")
    d = (await mgr.post(f"/approvals/{rid}/approve", {}, 200)).json()["data"]
    assert (d["status"], d["outcome"], d["approver_roles"]) == ("PENDING", "ROUTED", ["GM"])
    assert code(await mgr.post(f"/approvals/{rid}/approve", {}, 403)) == "APPROVAL_REQUIRED"
    assert (await gm.post(f"/approvals/{rid}/approve", {}, 200)).json()["data"]["status"] == "APPROVED"
    small = await _refund_request("500")
    assert (await mgr.post(f"/approvals/{small}/approve", {}, 200)).json()["data"]["status"] == "APPROVED"


async def test_limits_only_by_owner_and_user_limit_wins():
    owner, admin, mgr = await As.user("owner"), await As.user("sysadmin"), await As.user("propmgr")
    body = {"user_id": mgr.me["id"], "limit_type": "REFUND", "amount": "1000"}
    await admin.put("/approval-limits", body, 403)
    limit = (await owner.put("/approval-limits", body, 200)).json()["data"]
    rid = await _refund_request("800")
    assert (await mgr.post(f"/approvals/{rid}/approve", {}, 200)).json()["data"]["status"] == "APPROVED"
    await owner.delete(f"/approval-limits/{limit['id']}", 200)


async def test_requester_cannot_approve_own_request():
    owner = await As.user("owner")
    async with AsyncSessionLocal() as db:
        cu = await load_current_user(db, uuid.UUID(owner.me["id"]))
        r = await create_request(db, cu, request_type="REFUND_TEST", title="Own", entity_type="Refund", entity_id="x", approver_roles=["OWNER"])
        await db.commit()
        rid = r.id
    assert code(await owner.post(f"/approvals/{rid}/approve", {}, 403)) == "SOD_VIOLATION"
    assert (await (await As.user("sysadmin")).patch("/settings", {"reduced_sod_mode": True})).status_code == 403
    await owner.patch("/settings", {"reduced_sod_mode": True}, expect=200)
    try:
        await owner.post(f"/approvals/{rid}/approve", {}, 200)
    finally:
        await owner.patch("/settings", {"reduced_sod_mode": False}, expect=200)
    found = (await owner.get("/reports/control-exceptions"))["items"]
    assert any(f["type"] == "SELF_APPROVAL" for f in found)


async def test_access_review():
    owner = await As.user("owner")
    review = await owner.get("/access-review")
    cashier = next(r for r in review["rows"] if r["username"] == "cashier")
    assert "payments" in cashier["financial"] and cashier["scopes"] == ["BRANCH:PP1"]
    await owner.post("/access-review/confirm", {"comment": "Checked"}, 201)
    assert code(await owner.post("/access-review/confirm", {}, 409)) == "ALREADY_CONFIRMED"
    assert (await owner.req("GET", "/access-review/export", 200)).content[:2] == b"PK"
