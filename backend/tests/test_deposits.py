"""Deposits and advance rent: AC-08, AC-11, TC-DEP-001..003, 11.3-11.5."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.agreement import RentalAgreement
from app.services import posting
from tests.conftest import As, code
from tests.test_invoices import run, running
from tests.test_payments import balanced

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()


async def deposit_id(user: As, aid: str) -> str:
    no = (await (await As.user("gm")).get(f"/agreements/{aid}"))["agreement_no"]
    return (await user.get(f"/deposits?q={no}"))[0]["id"]


async def ended(aid: str) -> None:
    """The move-out follows in Phase 4; the deposit only needs an agreement that is over."""
    import uuid
    async with AsyncSessionLocal() as db:
        a = (await db.execute(select(RentalAgreement).where(RentalAgreement.id == uuid.UUID(aid)))).scalar_one()
        a.status = "TERMINATED"
        await db.commit()


async def test_deposit_is_a_liability():  # AC-08, BR-DEP-001
    acct = await As.user("accountant")
    aid, _ = await running("DP-1")
    d = await acct.get(f"/deposits/{await deposit_id(acct, aid)}")
    assert (d["status"], d["balance"], [t["txn_type"] for t in d["transactions"]]) == ("HELD", "600.00", ["RECEIPT"])
    accounts = {a["code"]: a for a in await acct.get("/accounting/accounts")}
    async with AsyncSessionLocal() as db:
        import uuid
        company = uuid.UUID((await (await As.user("gm")).get(f"/agreements/{aid}"))["company_id"])
        dep, _x = await posting.account_for(db, company, None, "DEPOSIT"), None
    assert next(a for a in accounts.values() if a["id"] == str(dep))["account_type"] == "LIABILITY"
    income = next(a for a in accounts.values() if a["account_type"] == "REVENUE" and a["is_postable"])
    r = await (await As.user("owner")).put("/accounting/mappings", {"mapping_key": "DEPOSIT", "account_id": income["id"]})
    assert r.status_code == 422
    await balanced()


async def test_settlement_1200_less_386():  # 11.4: 1,200 - 386 = 814
    acct, gm, mgr = await As.user("accountant"), await As.user("gm"), await As.user("propmgr")
    aid, _ = await running("DP-2", deposit_required="1200")
    did = await deposit_id(acct, aid)
    inv = (await run(acct, aid, 1))["created"][0]
    body = {"category": "DAMAGE", "amount": "150", "reason": "Broken door"}
    assert code(await acct.post(f"/deposits/{did}/deductions", body, 422)) == "EVIDENCE_REQUIRED"
    one = (await acct.post(f"/deposits/{did}/deductions", {**body, "evidence": "Photo 4"}, 201)).json()["data"]["id"]
    two = (await acct.post(f"/deposits/{did}/deductions", {"category": "UNPAID_INVOICE", "amount": "236", "reason": "Rent not paid", "invoice_id": inv["id"]}, 201)).json()["data"]["id"]
    await acct.post(f"/deposits/{did}/deductions/{one}/approve", {"decision": "APPROVE"}, 403)
    assert code(await acct.post(f"/deposits/{did}/settlement", expect=409)) == "AGREEMENT_NOT_ENDED"
    await ended(aid)
    assert code(await acct.post(f"/deposits/{did}/refund", {"reason": "Move-out"}, 409)) == "PENDING_DEDUCTIONS"  # AC-11
    await mgr.post(f"/deposits/{did}/deductions/{one}/approve", {"decision": "APPROVE"}, 200)
    await mgr.post(f"/deposits/{did}/deductions/{two}/approve", {"decision": "APPROVE"}, 200)
    await acct.post(f"/deposits/{did}/settlement", expect=200)
    r = (await acct.post(f"/deposits/{did}/refund", {"reason": "Move-out"}, 201)).json()["data"]
    assert r["amount"] == "814.00"
    assert (await acct.get(f"/invoices/{inv['id']}"))["outstanding"] == "364.00"
    await gm.post(f"/refunds/{r['id']}/approve", {"decision": "APPROVE"}, 200)
    await acct.post(f"/refunds/{r['id']}/pay", {"method": "BANK_TRANSFER", "paid_on": str(TODAY), "reference": "DEP-814"}, 200)
    d = await acct.get(f"/deposits/{did}")
    assert d["balance"] == "0.00" and d["status"] in ("SETTLED", "CLOSED", "REFUNDED"), d["status"]
    assert (await acct.get(f"/deposits/{did}/settlement/pdf")).content[:4] == b"%PDF"
    await balanced()


async def test_partial_approval_and_dispute():
    acct, mgr = await As.user("accountant"), await As.user("propmgr")
    aid, _ = await running("DP-3")
    did = await deposit_id(acct, aid)
    x = (await acct.post(f"/deposits/{did}/deductions", {"category": "CLEANING", "amount": "100", "reason": "Deep cleaning", "evidence": "Report"}, 201)).json()["data"]["id"]
    r = (await mgr.post(f"/deposits/{did}/deductions/{x}/approve", {"decision": "APPROVE", "approved_amount": "60"}, 200)).json()["data"]
    assert (r["deduction_status"], r["applied_amount"]) == ("APPLIED", "60.00")
    y = (await acct.post(f"/deposits/{did}/deductions", {"category": "DAMAGE", "amount": "200", "reason": "Scratched floor", "evidence": "Photo"}, 201)).json()["data"]["id"]
    await acct.post(f"/deposits/{did}/deductions/{y}/dispute", {"reason": "Tenant says it was old"}, 200)
    await ended(aid)
    refund = (await acct.post(f"/deposits/{did}/refund", {"reason": "Undisputed part"}, 201)).json()["data"]
    assert refund["amount"] == "340.00"  # 600 - 60 - 200 held back
    await balanced()


async def test_advance_rent_pays_the_next_invoice():  # 11.5
    acct = await As.user("accountant")
    aid, _ = await running("DP-4", advance_rent="1800")
    inv = (await run(acct, aid, 1))["created"][0]
    i = await acct.get(f"/invoices/{inv['id']}")
    assert (i["status"], i["outstanding"], [a["source"] for a in i["allocations"]]) == ("PAID", "0.00", ["ADVANCE"])
    d = await acct.get(f"/deposits/{await deposit_id(acct, aid)}")
    assert (d["advance"]["balance"], Decimal(d["advance"]["received"])) == ("1200.00", Decimal("1800"))
    await balanced()


async def test_journals_are_immutable_and_balanced():  # TC-ACC-001..003
    acct = await As.user("accountant")
    [e, *_] = await acct.get("/accounting/journals?page_size=5")
    j = await acct.get(f"/accounting/journals/{e['id']}")
    assert sum(Decimal(x["debit"]) for x in j["lines"]) == sum(Decimal(x["credit"]) for x in j["lines"]) > 0
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    async with AsyncSessionLocal() as db:
        with pytest.raises(DBAPIError):
            await db.execute(text("UPDATE journal_lines SET debit = 1"))
            await db.commit()


