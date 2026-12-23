"""Requests that race each other. Those that need row locks run on PostgreSQL only."""
import asyncio
from datetime import date, timedelta

import pytest

from app.core.database import AsyncSessionLocal, engine
from app.services.common import verify_audit_chain
from tests.conftest import As, code, draft_body, make_unit

pytestmark = pytest.mark.asyncio(loop_scope="session")
postgres_only = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="needs PostgreSQL")


async def test_parallel_audited_reads_keep_one_chain():
    """Opening a tenant writes an audit entry; two pages opened together must not collide."""
    u = await As.user("rentoff")
    tenant = (await u.get("/tenants"))[0]["id"]
    rs = await asyncio.gather(*(u.req("GET", f"/tenants/{tenant}") for _ in range(12)))
    assert [r.status_code for r in rs] == [200] * 12
    async with AsyncSessionLocal() as db:
        assert (await verify_audit_chain(db))["valid"] is True


@postgres_only
async def test_parallel_registration_numbers_duplicates_and_audit_chain():
    u = await As.user("rentoff")
    branch = next(b["id"] for b in await u.get("/branches"))

    def body(i, phone):
        return {"branch_id": branch, "tenant_type": "INDIVIDUAL", "name_en": f"Parallel Number{i}", "contacts": [{"contact_type": "PHONE", "value": phone}]}

    made = await asyncio.gather(*(u.post("/tenants", body(i, f"0711{i:05d}")) for i in range(12)))
    assert [r.status_code for r in made] == [201] * 12
    numbers = sorted(int(r.json()["data"]["tenant_code"][2:]) for r in made)
    assert numbers == list(range(numbers[0], numbers[0] + 12))  # unique and without gaps

    same = await asyncio.gather(*(u.post("/tenants", body(f"Same{i}", "0722999999")) for i in range(6)))
    assert sorted(r.status_code for r in same) == [201] + [409] * 5
    async with AsyncSessionLocal() as db:
        assert (await verify_audit_chain(db))["valid"] is True


@postgres_only
async def test_parallel_updates_only_one_wins():
    gm = await As.user("gm")
    p = next(x for x in await gm.get("/properties") if x["code"] == "P4")
    rs = await asyncio.gather(*(gm.patch(f"/properties/{p['id']}", {"floors": 2 + i}, p["row_version"]) for i in range(5)))
    assert sorted(r.status_code for r in rs) == [200] + [409] * 4
    assert {code(r) for r in rs if r.status_code == 409} == {"VERSION_CONFLICT"}


async def test_parallel_submissions_let_a_unit_once():
    """TC-AGR-001: five agreements for the same days submitted together; exactly one gets the unit."""
    off, uid = await As.user("rentoff"), await make_unit("C-1")
    body = await draft_body(off, {uid: "600"}, date.today(), date.today() + timedelta(days=300))
    ids = [(await off.post("/agreements", body, 201)).json()["data"]["id"] for _ in range(5)]
    rs = await asyncio.gather(*(off.post(f"/agreements/{i}/submit", {}) for i in ids))
    assert sorted(r.status_code for r in rs) == [200] + [409] * 4
    assert {code(r) for r in rs if r.status_code == 409} == {"UNIT_NOT_AVAILABLE"}


@postgres_only
async def test_database_refuses_an_overlap():
    """The exclusion constraint holds even for code that forgets to check."""
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    async with AsyncSessionLocal() as db:
        with pytest.raises(IntegrityError, match="ex_unit_overlap"):
            await db.execute(text("UPDATE agreement_units SET blocking = true WHERE unit_id = (SELECT id FROM rentable_units WHERE code = 'C-1')"))
        await db.rollback()
