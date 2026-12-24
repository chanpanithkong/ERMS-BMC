"""Manual journals, bank reconciliation, closing, export (AT-ACC-01..05)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.finance import AccountingPeriod
from app.models.org import Company
from app.services import posting, statements
from tests.conftest import As, code, invoice, new_tenant, pay

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()


async def accounts(u: As) -> dict:
    return {a["code"]: a["id"] for a in await u.get("/accounting/accounts")}


async def journal(u: As, lines: list, day: date = TODAY, expect: int = 201, **extra):
    acc = await accounts(u)
    rows = [{"account_id": acc[c], "debit": d, "credit": k} for c, d, k in lines]
    return await u.post("/accounting/journals", {"entry_date": str(day), "description": "Bank fee of the month", "currency": "USD", "lines": rows, **extra}, expect)


async def approve(entity_id: str, who: str = "owner", expect: int = 200):
    u = await As.user(who)
    e = await u.get(f"/accounting/journals/{entity_id}")
    return await u.post(f"/approvals/{e['pending_request']['id']}/approve", {"comment": "ok"}, expect)


async def the_company() -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(Company.id).where(Company.code == "DEMO"))).scalar_one()


async def test_manual_journal_needs_a_second_person():
    acct, owner = await As.user("accountant"), await As.user("owner")
    r = await journal(acct, [("5900", "100", "0"), ("1010", "0", "90")], expect=422)
    assert code(r) == "UNBALANCED_JOURNAL"  # AT-ACC-02
    assert code(await journal(acct, [("1100", "10", "0"), ("1010", "0", "10")], expect=422)) == "CONTROL_ACCOUNT"
    jid = (await journal(acct, [("5900", "12.50", "0"), ("1010", "0", "12.50")])).json()["data"]["id"]
    cid = await the_company()
    async with AsyncSessionLocal() as db:
        before = {b.account.code: b.net for b in await statements.balances(db, cid, None, TODAY)}
    await approve(jid)
    async with AsyncSessionLocal() as db:
        after = {b.account.code: b.net for b in await statements.balances(db, cid, None, TODAY)}
    assert after["5900"] - before.get("5900", Decimal(0)) == Decimal("12.50")
    e = await acct.get(f"/accounting/journals/{jid}")
    assert e["status"] == "POSTED" and e["entry_no"]
    # The owner cannot approve an own journal; reversal is a new journal that needs approval as well.
    own = (await journal(owner, [("5900", "1", "0"), ("1010", "0", "1")])).json()["data"]["id"]
    async with AsyncSessionLocal() as db:
        from app.services.common import get_system_settings
        assert not (await get_system_settings(db)).reduced_sod_mode
    r = (await owner.get(f"/accounting/journals/{own}"))["pending_request"]
    assert not r["can_decide"] and code(await owner.post(f"/approvals/{r['id']}/approve", {}, 403)) == "SOD_VIOLATION"
    await (await As.user("gm")).post(f"/approvals/{r['id']}/reject", {"comment": "Not needed"}, 200)
    back = (await acct.post(f"/accounting/journals/{jid}/reverse", {"entry_date": str(TODAY), "reason": "Wrong account used"}, 201)).json()["data"]["id"]
    assert code(await acct.post(f"/accounting/journals/{jid}/reverse", {"entry_date": str(TODAY), "reason": "Wrong account used"}, 409)) == "ALREADY_REVERSED"
    await approve(back)
    async with AsyncSessionLocal() as db:
        assert {b.account.code: b.net for b in await statements.balances(db, cid, None, TODAY)}["5900"] == before.get("5900", Decimal(0))


async def test_statements_agree_with_each_other():
    acct = await As.user("accountant")
    t = await new_tenant()
    inv = await invoice(acct, t, "500")
    await pay(acct, t, "200", [(inv["id"], "200")])
    async with AsyncSessionLocal() as db:
        cid = await the_company()
        start = TODAY.replace(day=1)
        tb = await statements.balances(db, cid, None, TODAY)
        assert sum(b.net for b in tb) == 0
        bs = await statements.balance_sheet(db, cid, TODAY)
        assert bs["assets"] == bs["liabilities"] + bs["equity"]
        cf = await statements.cash_flow(db, cid, start, TODAY)
        pl = await statements.profit_and_loss(db, cid, start, TODAY)
        assert cf["change"] == cf["moved"] and cf["net"] == pl["net"]


async def bank(owner: As) -> str:
    acc = f"10{uuid.uuid4().int % 90 + 10}"
    a = (await owner.post("/accounting/accounts", {"code": acc, "name_en": "Second bank", "account_type": "ASSET"}, 201)).json()["data"]
    return (await owner.post("/bank-accounts", {"name": f"Bank {acc}", "bank_name": "Test Bank", "account_holder": "Demo", "account_number": "000 001", "company_id": str(await the_company()), "currency": "USD", "account_id": a["id"]}, 201)).json()["data"]["id"]


async def upload_csv(u: As, bank_id: str, text: str, expect: int = 201):
    return await u.req("POST", f"/accounting/bank-accounts/{bank_id}/statement", expect, files={"file": ("s.csv", text.encode(), "text/csv")})


async def test_bank_reconciliation():
    acct, owner = await As.user("accountant"), await As.user("owner")
    b = await bank(owner)
    t = await new_tenant()
    inv = await invoice(acct, t, "300")
    await pay(acct, t, "100", [(inv["id"], "100")], bank_account_id=b, reference="REF-1001")
    await pay(acct, t, "70", [(inv["id"], "70")], bank_account_id=b, reference="REF-1002")
    await pay(acct, t, "30", [(inv["id"], "30")], bank_account_id=b, reference="REF-1003")
    csv = f"Date,Description,Reference,Amount\n{TODAY},Transfer,REF-1001,100.00\n{TODAY},Transfer REF 1002,,70.00\n{TODAY},Transfer,REF-1001,100.00\n"
    assert code(await upload_csv(acct, b, "Date,Amount\nx,1\n", 400)) == "INVALID_FILE"
    assert code(await upload_csv(acct, b, csv + f"{TODAY},Bad,,abc\n", 400)) == "INVALID_FILE"
    assert (await upload_csv(acct, b, csv)).json()["data"] == {"imported": 3, "repeated": 0}
    assert (await upload_csv(acct, b, csv)).json()["data"] == {"imported": 0, "repeated": 3}
    assert (await acct.post(f"/accounting/bank-accounts/{b}/auto-match", expect=200)).json()["data"]["matched"] == 2
    w = await acct.get(f"/accounting/bank-accounts/{b}/reconciliation")
    assert (w["ledger_balance"], w["unmatched"], w["outstanding"], w["expected_statement"]) == ("200.00", 1, 1, "170.00")
    finish = {"statement_date": str(TODAY), "statement_balance": "270.00"}
    assert code(await acct.post(f"/accounting/bank-accounts/{b}/reconciliations", finish, 409)) == "UNMATCHED_LINES"
    # The third line is a second real transfer: record it, then match by hand.
    line = next(x for x in w["lines"] if not x["is_matched"])
    assert code(await acct.post(f"/accounting/bank-transactions/{line['id']}/match", {"journal_line_ids": [w["items"][0]["id"]]}, 422)) == "AMOUNT_DIFFERS"
    await pay(acct, t, "100", [(inv["id"], "100")], bank_account_id=b, reference="REF-1001-B")
    w = await acct.get(f"/accounting/bank-accounts/{b}/reconciliation")
    item = next(x for x in w["items"] if x["amount"] == "100.00")
    await acct.post(f"/accounting/bank-transactions/{line['id']}/match", {"journal_line_ids": [item["id"]]}, 200)
    assert code(await acct.post(f"/accounting/bank-accounts/{b}/reconciliations", {**finish, "statement_balance": "271"}, 422)) == "RECONCILIATION_DIFFERENCE"
    r = (await acct.post(f"/accounting/bank-accounts/{b}/reconciliations", finish, 201)).json()["data"]
    assert len(r["outstanding"]) == 1
    assert code(await acct.post(f"/accounting/bank-reconciliations/{r['id']}/review", expect=403)) == "SOD_VIOLATION"
    assert (await owner.post(f"/accounting/bank-reconciliations/{r['id']}/review", expect=200)).json()["data"]["status"] == "REVIEWED"
    assert code(await acct.post(f"/accounting/bank-transactions/{line['id']}/unmatch", expect=409)) == "INVALID_STATE_TRANSITION"


async def test_close_and_reopen_a_period():
    acct, owner, gm = await As.user("accountant"), await As.user("owner"), await As.user("gm")
    day = date(TODAY.year - 1, 3, 10)
    async with AsyncSessionLocal() as db:
        pid = (await posting.period_for(db, await the_company(), day)).id
        await db.commit()
    jid = (await journal(acct, [("5900", "5", "0"), ("3000", "0", "5")], day)).json()["data"]["id"]
    ck = await acct.get(f"/accounting/periods/{pid}/checks")
    assert not ck["ready"] and not next(c for c in ck["checks"] if c["code"] == "PENDING_JOURNALS")["ok"]
    assert code(await acct.post(f"/accounting/periods/{pid}/close", expect=409)) == "PERIOD_NOT_READY"
    await approve(jid)
    late = (await journal(acct, [("5900", "6", "0"), ("3000", "0", "6")], day)).json()["data"]["id"]
    await (await As.user("gm")).post(f"/approvals/{(await gm.get(f'/accounting/journals/{late}'))['pending_request']['id']}/reject", {"comment": "Not needed"}, 200)
    rid = (await acct.post(f"/accounting/periods/{pid}/close", expect=200)).json()["data"]["request_id"]
    assert code(await acct.post(f"/accounting/periods/{pid}/close", expect=409)) == "REQUEST_PENDING"
    await gm.post(f"/approvals/{rid}/approve", {"comment": "ok"}, 200)
    assert code(await journal(acct, [("5900", "5", "0"), ("3000", "0", "5")], day, expect=409)) == "PERIOD_CLOSED"  # AT-ACC-04
    await gm.post(f"/accounting/periods/{pid}/reopen", {"reason": "Forgot an invoice"}, 403)
    await owner.post(f"/accounting/periods/{pid}/reopen", {"reason": "Forgot an invoice"}, 200)
    async with AsyncSessionLocal() as db:
        assert (await db.get(AccountingPeriod, pid)).status == "OPEN"
    logs = await owner.get("/audit-logs?action=period.reopened")
    assert logs[0]["reason"] == "Forgot an invoice"


async def test_export_leaves_once():
    acct = await As.user("accountant")
    jid = (await journal(acct, [("5900", "7", "0"), ("3000", "0", "7")])).json()["data"]["id"]
    await approve(jid)
    span = {"date_from": str(TODAY - timedelta(days=4000)), "date_to": str(TODAY)}
    b = (await acct.post("/accounting/exports", span, 201)).json()["data"]
    assert code(await acct.post("/accounting/exports", span, 409)) == "NOTHING_TO_EXPORT"
    r = await acct.req("GET", f"/accounting/exports/{b['id']}/file", 200)
    last = r.content.decode("utf-8-sig").strip().splitlines()[-1].split(",")
    assert last[0] == "CONTROL" and Decimal(last[-3]) == Decimal(last[-2]) == Decimal(b["control_total"])
    assert code(await acct.req("GET", f"/accounting/exports/{b['id']}/file", 409)) == "ALREADY_EXPORTED"
    again = (await acct.post(f"/accounting/exports/{b['id']}/repeat", {"reason": "File was lost"}, 201)).json()["data"]
    assert again["repeats_no"] == b["batch_no"] and again["control_total"] == b["control_total"]
    r2 = await acct.req("GET", f"/accounting/exports/{again['id']}/file", 200)
    assert len(r2.content.splitlines()) == len(r.content.splitlines())
    await (await As.user("gm")).get("/accounting/exports", 403)
