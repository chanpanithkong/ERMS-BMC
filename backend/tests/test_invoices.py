"""Invoices, billing runs, credit notes, late fees: E14, E15, TC-BILL-001..009, AC-05, AC-06, AC-10."""
import asyncio
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.core.database import AsyncSessionLocal
from app.models.billing import Invoice, InvoiceLine
from app.services.billing_service import propose_late_fees
from tests.conftest import As, active, code, draft_body, invoice, make_unit, new_tenant, new_tenant_code, pay
from tests.test_payments import balanced, state

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()
MONTH = TODAY.replace(day=1)
YEAR = MONTH + timedelta(days=400)


async def running(unit: str, rent: str = "600", **extra) -> tuple[str, str]:
    """An active agreement since the first of this month."""
    off, uid, (tid, tcode) = await As.user("rentoff"), await make_unit(unit), await new_tenant_code()
    return await active(await draft_body(off, {uid: rent}, MONTH, YEAR, tenant=tcode, **extra)), tid


async def run(user: As, aid: str, expect_created: int | None = None) -> dict:
    company = (await (await As.user("gm")).get(f"/agreements/{aid}"))["company_id"]
    r = (await user.post("/billing-runs", {"period": str(MONTH), "company_id": company}, 201)).json()["data"]
    others = [c["agreement_id"] for c in r["candidates"] if c["agreement_id"] != aid]
    done = (await user.post(f"/billing-runs/{r['id']}/commit", {"exclude_agreements": others}, 200)).json()["data"]
    if expect_created is not None:
        assert len(done["created"]) == expect_created and done["failed"] == [], done
    return {**r, **done}


async def test_run_creates_each_invoice_once():  # AC-05, TC-BILL-001
    acct = await As.user("accountant")
    aid, _ = await running("BR-1")
    first = await run(acct, aid, 1)
    assert next(c for c in first["candidates"] if c["agreement_id"] == aid)["total"] == "600.00"
    second = await run(acct, aid, 0)
    assert aid not in [c["agreement_id"] for c in second["candidates"]]
    inv = await acct.get(f"/invoices/{first['created'][0]['id']}")
    assert (inv["status"], inv["total"], inv["invoice_type"]) == ("ISSUED", "600.00", inv["invoice_type"]) and inv["journals"]
    async with AsyncSessionLocal() as db:  # BR-BILL-001 holds in the database too
        ln = (await db.execute(select(InvoiceLine).where(InvoiceLine.dedupe_key.is_not(None)).limit(1))).scalar_one()
        db.add(InvoiceLine(invoice_id=ln.invoice_id, line_no=99, charge_code="RENT", description="Twice", quantity=1, unit_price=1, amount=1, source="SCHEDULE", dedupe_key=ln.dedupe_key))
        with pytest.raises(DBAPIError):
            await db.commit()
    await balanced()


async def test_two_runs_at_once():  # TC-BILL-003
    acct = await As.user("accountant")
    aid, _ = await running("BR-2")
    await asyncio.gather(run(acct, aid), run(acct, aid), return_exceptions=True)
    n = [i for i in await acct.get(f"/invoices?agreement_id={aid}") if i["invoice_type"] == "RENT"]
    assert len(n) <= 1
    await run(acct, aid, 1 - len(n))


async def test_issued_invoice_cannot_change():  # AC-06, TC-BILL-006
    acct, t = await As.user("accountant"), await new_tenant()
    i = await invoice(acct, t, "600")
    body = {"due_date": str(TODAY), "lines": [{"charge_code": "RENT", "unit_price": "1"}]}
    assert code(await acct.put(f"/invoices/{i['id']}", body, 409)) == "INVOICE_ISSUED"
    async with AsyncSessionLocal() as db:
        with pytest.raises(DBAPIError):
            await db.execute(text("UPDATE invoice_lines SET amount = 1 WHERE invoice_id = :i"), {"i": i["id"].replace("-", "") if db.bind.dialect.name == "sqlite" else i["id"]})
            await db.commit()
    for lang in ("EN", "KM", "BILINGUAL"):
        assert (await acct.get(f"/invoices/{i['id']}/pdf?language={lang}")).content[:4] == b"%PDF"


async def test_draft_edit_and_discard():
    acct, t = await As.user("accountant"), await new_tenant()
    i = await invoice(acct, t, "50", issue=False)
    d = await acct.get(f"/invoices/{i['id']}")
    await acct.req("PUT", f"/invoices/{i['id']}", 200, d["row_version"], json={"due_date": str(TODAY), "lines": [{"charge_code": "RENT", "quantity": "2", "unit_price": "33.335"}]})
    assert (await acct.get(f"/invoices/{i['id']}"))["total"] == "66.67"
    await acct.post(f"/invoices/{i['id']}/cancel", {"reason": "Not needed"}, 200)
    assert (await acct.get(f"/invoices/{i['id']}"))["invoice_no"] is None


async def test_cancel_issued_needs_approval_and_no_payment():  # AC-10, TC-BILL-007
    acct, mgr, t = await As.user("accountant"), await As.user("gm"), await new_tenant()
    i = await invoice(acct, t, "100")
    await acct.post(f"/invoices/{i['id']}/cancel", {"reason": "Wrong tenant"}, 200)
    [req] = [r for r in await mgr.get("/approvals?status=PENDING&page_size=200") if r["entity_id"] == i["id"]]
    await mgr.post(f"/approvals/{req['id']}/approve", {}, 200)
    d = await acct.get(f"/invoices/{i['id']}")
    assert (d["status"], d["outstanding"], d["invoice_no"]) == ("CANCELLED", "0.00", i["invoice_no"])
    j = await invoice(acct, t, "100")
    await pay(acct, t, "40")
    assert code(await acct.post(f"/invoices/{j['id']}/cancel", {"reason": "Wrong tenant"}, 409)) == "INVOICE_HAS_PAYMENTS"
    await balanced()


async def test_e15_credit_note_after_payment():
    acct, gm, t = await As.user("accountant"), await As.user("gm"), await new_tenant()
    i = await invoice(acct, t, "600")
    await pay(acct, t, "600")
    line = (await acct.get(f"/invoices/{i['id']}"))["lines"][0]["id"]
    body = {"invoice_id": i["id"], "reason": "Billed too much", "lines": [{"invoice_line_id": line, "amount": "601"}]}
    assert code(await acct.post("/credit-notes", body, 422)) == "CREDIT_TOO_HIGH"
    body["lines"][0]["amount"] = "50"
    n = (await acct.post("/credit-notes", body, 201)).json()["data"]
    if n["status"] == "PENDING":
        [req] = [r for r in await gm.get("/approvals?status=PENDING&page_size=200") if r["entity_id"] == n["id"]]
        await gm.post(f"/approvals/{req['id']}/approve", {}, 200)
    assert await state(acct, i["id"]) == ("PAID", "0.00")
    assert (await acct.get(f"/tenant-credits?tenant_id={t}"))[0]["remaining"] == "50.00"
    assert (await acct.get(f"/credit-notes/{n['id']}/pdf")).content[:4] == b"%PDF"
    await balanced()


async def test_e14_late_fee_once():
    acct = await As.user("accountant")
    aid, _ = await running("BR-3", grace_days=5, late_fee_rule={"method": "PERCENT", "value": "2"})
    created = (await run(acct, aid, 1))["created"][0]
    due = date.fromisoformat((await acct.get(f"/invoices/{created['id']}"))["due_date"])
    async with AsyncSessionLocal() as db:
        await propose_late_fees(db, due + timedelta(days=5))
        assert not [i for i in await acct.get(f"/invoices?agreement_id={aid}") if i["invoice_type"] == "LATE_FEE"]  # still in grace
        await propose_late_fees(db, due + timedelta(days=6))
        await propose_late_fees(db, due + timedelta(days=7))
    fees = [i for i in await acct.get(f"/invoices?agreement_id={aid}") if i["invoice_type"] == "LATE_FEE"]
    assert [(f["status"], f["total"]) for f in fees] == [("DRAFT", "12.00")]


async def test_write_off():
    acct, owner, t = await As.user("accountant"), await As.user("owner"), await new_tenant()
    i = await invoice(acct, t, "80", due=TODAY - timedelta(days=90))
    w = (await acct.post(f"/invoices/{i['id']}/write-off", {"amount": "80", "reason": "Tenant cannot be found"}, 201)).json()["data"]
    [req] = [r for r in await owner.get("/approvals?status=PENDING&page_size=200") if r["entity_id"] == w["id"]]
    await owner.post(f"/approvals/{req['id']}/approve", {}, 200)
    assert (await state(acct, i["id"]))[1] == "0.00"
    await balanced()


async def test_numbers_have_no_gaps():  # TC-BILL-009
    async with AsyncSessionLocal() as db:
        numbers = [n for n in (await db.execute(select(Invoice.invoice_no).where(Invoice.invoice_no.is_not(None)))).scalars()]
        lines = (await db.execute(select(func.count(InvoiceLine.id)))).scalar()
    assert len(numbers) == len(set(numbers)) and lines
    groups: dict = {}
    for n in numbers:
        head, seq = n.rsplit("-", 1)
        groups.setdefault(head, []).append(int(seq))
    assert all(sorted(v) == list(range(min(v), min(v) + len(v))) for v in groups.values()), groups
