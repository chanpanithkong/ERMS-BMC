"""Test set-up. Runs on SQLite by default; set TEST_DATABASE_URL to an EMPTY PostgreSQL database to run there."""
import os
import re
import shutil
import tempfile
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

_tmp = Path(tempfile.mkdtemp(prefix="erms_test_"))
os.environ.update({
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_tmp.as_posix()}/test.db",
    "ENVIRONMENT": "test", "OUTBOX_DIR": str(_tmp / "outbox"), "UPLOAD_DIR": str(_tmp / "uploads"), "LOGIN_RATE_PER_MINUTE_IP": "100000",
    "SMTP_HOST": "", "MINIO_ENDPOINT": "", "CLAMAV_HOST": "", "SEED_DEMO_DATA": "true", "EXPORTS_PER_HOUR": "1000",
})

from app.api.v1 import auth  # noqa: E402
from app.core.database import AsyncSessionLocal, Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.seed import DEMO_PASSWORD, seed_initial_data  # noqa: E402

API = "/api/v1"


@pytest_asyncio.fixture(scope="session", autouse=True, loop_scope="session")
async def setup_database():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as db:
        await seed_initial_data(db)
    yield
    await engine.dispose()
    shutil.rmtree(_tmp, ignore_errors=True)


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    auth._hits.clear()


def new_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest_asyncio.fixture(loop_scope="session")
async def client():
    async with new_client() as ac:
        yield ac


class As:
    """A signed-in user: `await (await As.user("gm")).get("/tenants")`."""

    def __init__(self, http: AsyncClient, me: dict, token: str):
        self.http, self.me, self.token = http, me, token

    @classmethod
    async def user(cls, username: str, password: str = DEMO_PASSWORD) -> "As":
        http = new_client()
        r = await http.post(f"{API}/auth/login", json={"username": username, "password": password})
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        return cls(http, data["user"], data["access_token"])

    async def req(self, method: str, path: str, expect: int | None = None, version: int | None = None, **kw):
        headers = {"Authorization": f"Bearer {self.token}", **kw.pop("headers", {})}
        if version is not None:
            headers["If-Match"] = str(version)
        r = await self.http.request(method, f"{API}{path}", headers=headers, **kw)
        if expect is not None:
            assert r.status_code == expect, f"{method} {path}: {r.status_code} {r.text}"
        return r

    async def get(self, path: str, expect: int = 200, **kw):
        r = await self.req("GET", path, expect, **kw)
        return r.json()["data"] if expect < 300 and r.headers["content-type"].startswith("application/json") else r

    async def post(self, path: str, json=None, expect: int | None = None, **kw):
        r = await self.req("POST", path, expect, json=json, **kw) if json is not None else await self.req("POST", path, expect, **kw)
        return r

    async def patch(self, path: str, json, version: int | None = None, expect: int | None = None):
        return await self.req("PATCH", path, expect, version, json=json)

    async def put(self, path: str, json, expect: int | None = None):
        return await self.req("PUT", path, expect, json=json)

    async def delete(self, path: str, expect: int | None = None):
        return await self.req("DELETE", path, expect)


def code(r) -> str:
    return r.json()["error"]["code"]


def last_link_token(address: str) -> str:
    """The token of the newest message written to the outbox for this address."""
    for f in sorted((_tmp / "outbox").glob("*.txt"), reverse=True):
        text = f.read_text(encoding="utf-8")
        if f"To: {address}\n" in text:
            return re.search(r"token=([\w-]+)", text).group(1)
    raise AssertionError(f"No message for {address}")


def outbox_count() -> int:
    return len(list((_tmp / "outbox").glob("*.txt")))


async def new_user(username: str, roles: list[str], scopes: list[dict], password: str = "Another#Pass77x") -> As:
    """Create a user through the API as the Owner's administrator and activate it."""
    admin = await As.user("sysadmin")
    r = await admin.post("/users", {"username": username, "email": f"{username}@example.com", "full_name_en": username.title() + " Test", "scopes": scopes}, 201)
    uid = r.json()["data"]["id"]
    await admin.http.post(f"{API}/auth/activate", json={"token": last_link_token(f"{username}@example.com"), "new_password": password})
    async with AsyncSessionLocal() as db:
        from sqlalchemy import select
        import uuid
        from app.models.auth import Role, UserRole
        for c in roles:  # granted directly: the approval flow has its own tests
            role = (await db.execute(select(Role).where(Role.code == c))).scalar_one()
            db.add(UserRole(user_id=uuid.UUID(uid), role_id=role.id, status="ACTIVE"))
        await db.commit()
    return await As.user(username, password)


async def property_id(user: As, prop_code: str) -> str:
    return next(p["id"] for p in await user.get("/properties?page_size=200") if p["code"] == prop_code)


# ------------------------------------------------------------------ Phase 2 helpers
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 60


async def make_unit(code_: str, prop: str = "P1", price: str = "600", kind: str = "APARTMENT", deposit: str = "600", available: bool = True, **extra) -> str:
    """A new unit, so tests do not depend on each other's agreements."""
    gm = await As.user("gm")
    types = {t["code"]: t["id"] for t in await gm.get("/unit-types")}
    attributes = {"APARTMENT": {"bedrooms": 2, "bathrooms": 1}, "SHOP": {"frontage": 5}, "WAREHOUSE": {"ceiling_height": 8}}.get(kind, {})
    r = await gm.post("/units", {"property_id": await property_id(gm, prop), "unit_type_id": types[kind], "code": code_, "size": "50", "base_price": price, "default_deposit": deposit, "attributes": attributes, **extra}, 201)
    uid = r.json()["data"]["id"]
    if available:
        await gm.post(f"/units/{uid}/status", {"to_status": "AVAILABLE", "reason": "Ready to let"}, 200)
    return uid


async def tenant_ids(user: As) -> dict:
    return {t["tenant_code"]: t["id"] for t in await user.get("/tenants?page_size=200")}


async def draft_body(user: As, units: dict[str, str], start, end=None, prop: str = "P1", kind: str = "FIXED_TERM", tenant: str = "T-00001", **extra) -> dict:
    """units: {unit id: monthly rent}"""
    terms = {"FIXED_TERM": {"renewal_terms": "By written agreement"}, "COMMERCIAL": {"escalation_terms": "None", "service_charges": "Included", "tax_treatment": "To be verified"}}.get(kind, {})
    return {"property_id": await property_id(user, prop), "agreement_type": kind, "parties": [{"tenant_id": (await tenant_ids(user))[tenant], "role": "PRIMARY"}],
            "units": [{"unit_id": u} for u in units], "start_date": str(start), "end_date": str(end) if end else None, "deposit_required": "600", "terms": terms,
            "charges": [{"unit_id": u, "charge_code": "RENT", "amount": rent} for u, rent in units.items()], **extra}


async def signed(body: dict, officer: str = "rentoff", approver: str = "gm") -> str:
    """Draft, submit, approve, issue the document and record the signature. Returns the agreement id."""
    off, boss = await As.user(officer), await As.user(approver)
    aid = (await off.post("/agreements", body, 201)).json()["data"]["id"]
    await off.post(f"/agreements/{aid}/submit", {}, 200)
    r = await boss.post(f"/agreements/{aid}/approve", {"decision": "APPROVE"}, 200)
    assert r.json()["data"]["status"] == "APPROVED", r.text
    await off.post(f"/agreements/{aid}/document", {"language": "EN"}, 200)
    from datetime import date
    await off.post(f"/agreements/{aid}/sign", {"method": "ACKNOWLEDGEMENT", "signed_on": str(date.today()), "signatory": "Sok Pheakdey"}, 200)
    return aid


async def active(body: dict, officer: str = "rentoff", approver: str = "gm") -> str:
    from datetime import date
    aid = await signed(body, officer, approver)
    acct = await As.user("accountant")
    await acct.post(f"/agreements/{aid}/funds", {"kind": "DEPOSIT", "amount": body["deposit_required"], "received_on": str(date.today()), "reference": "TEST-1"}, 201)
    a = await (await As.user("gm")).get(f"/agreements/{aid}")
    assert a["status"] == "ACTIVE", (a["status"], a["activation_block"])
    return aid


async def upload(user: As, entity_type: str, entity_id: str, category: str, name: str, data: bytes, kind: str, expect: int = 201):
    cats = {c["code"]: c["id"] for c in await user.get("/documents/categories")}
    r = await user.req("POST", "/documents", expect, data={"entity_type": entity_type, "entity_id": entity_id, "category_id": cats[category], "title": name}, files={"file": (name, data, kind)})
    return r.json()["data"]["id"] if expect == 201 else r
