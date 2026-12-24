"""Platform tests: health, envelopes, start-up data, permission coverage."""
import re
import pytest
from fastapi.routing import APIRoute

from app.core.exceptions import AppException
from app.core.rbac import DEFAULT_RBAC_MATRIX, MODULES
from app.main import api_routers
from app.services.common import assert_transition
from tests.conftest import API, As, code

ROUTES = [r for router in api_routers for r in router.routes if isinstance(r, APIRoute)]
pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_health(client):
    assert (await client.get("/health/live")).status_code == 200
    assert (await client.get("/health/ready")).status_code == 200


async def test_every_endpoint_needs_sign_in(client):
    """NFR-SEC-002: a new endpoint without a permission dependency fails here."""
    public = {"/auth/login", "/auth/refresh", "/auth/password-reset", "/auth/password-reset/confirm", "/auth/activate", "/documents/content/{token}",
              "/portal/auth/login", "/portal/auth/forgot", "/portal/auth/password",  # the portal has its own sign-in
              "/payments/online/webhook", "/notification-rules/delivery-report"}  # signed by the provider
    checked = 0
    for route in ROUTES:
        if route.path in public:
            continue
        path = API + re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", route.path)
        for method in route.methods:
            r = await client.request(method, path)
            assert r.status_code == 401, f"{method} {route.path} answered {r.status_code} without a token"
            checked += 1
    assert checked > 90


async def test_permission_keys_exist():
    """Every module named by an endpoint is in the catalogue (a typo would lock everyone out silently)."""
    used = set()
    for route in ROUTES:
        stack = [route.dependant]
        while stack:
            d = stack.pop()
            stack += d.dependencies
            if getattr(d.call, "__name__", "") == "_checker":
                cells = dict(zip(d.call.__code__.co_freevars, (c.cell_contents for c in d.call.__closure__)))
                used.add((cells["module"], f"can_{cells['action']}"))
    assert used and {m for m, _ in used} <= set(MODULES)
    flags = {"can_view": "V", "can_create": "C", "can_update": "U", "can_delete": "D", "can_approve": "A", "can_reject": "J", "can_export": "E", "can_process": "P", "can_reverse": "R", "can_cancel": "X", "can_manage": "M"}
    for module, flag in used:
        assert any(flags[flag] in m.get(module, "") for m in DEFAULT_RBAC_MATRIX.values()), f"No role holds {module}.{flag}"


async def test_error_envelope_never_echoes_input(client):
    r = await client.post(f"{API}/auth/login", json={"username": "x", "password": "my-secret-pw", "extra": 1})
    assert r.status_code == 422 and code(r) == "ERR_VALIDATION_FAILED"
    assert "my-secret-pw" not in r.text and r.json()["error"]["correlation_id"] == r.headers["X-Request-ID"]


async def test_roles_seeded_and_dashboard_per_role():
    admin = await As.user("sysadmin")
    assert {r["code"] for r in await admin.get("/roles")} >= set(DEFAULT_RBAC_MATRIX) and len(DEFAULT_RBAC_MATRIX) == 11
    for name in ("owner", "gm", "propmgr", "rentoff", "accountant", "cashier", "maint", "inspector", "auditor", "viewer", "sysadmin"):
        u = await As.user(name)
        assert (await u.get("/dashboard/summary"))["kpis"]
        assert "items" in await u.get("/notifications")
        assert (await u.get("/settings/public"))["exchange_rate_khr"].startswith("4100")
    assert not (await (await As.user("viewer")).get("/dashboard/summary"))["recent_activity"]


def test_assert_transition_rules():
    t = {"DRAFT": ["SUBMITTED"], "SUBMITTED": ["APPROVED", "REJECTED"]}
    assert_transition(t, "DRAFT", "SUBMITTED")
    with pytest.raises(AppException) as e:
        assert_transition(t, "DRAFT", "APPROVED")
    assert e.value.status_code == 409
