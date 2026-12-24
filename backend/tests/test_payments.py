"""Payments: E10-E13, TC-PAY-001..005, AT-PAY, TC-BILL-005, TC-DB-001."""
import asyncio
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal
from app.models.billing import Payment, PaymentAllocation
from tests.conftest import As, code, invoice, new_tenant, pay, property_id

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()


async def balanced() -> None:
    r = await (await As.user("accountant")).get("/accounting/reconciliation")
    assert r["balanced"], [x for x in r["rows"] if Decimal(x["difference"])]


async def state(user: As, invoice_id: str) -> tuple:
    i = await user.get(f"/invoices/{invoice_id}")
    return i["status"], i["outstanding"]


async def test_e10_allocation_order_and_statement():
    acct, t = await As.user("accountant"), await new_tenant()
    a = await invoice(acct, t, "600", due=TODAY - timedelta(days=36))
    b = await invoice(acct, t, "45.50", charge="ELECTRICITY", due=TODAY - timedelta(days=36))
    c = await invoice(acct, t, "600", due=TODAY - timedelta(days=5))
    p = await pay(acct, t, "900")
    assert [(x["invoice_no"], x["amount"], x["outstanding"]) for x in p["allocations"]] == [(b["invoice_no"], "45.50", "0.00"), (a["invoice_no"], "600.00", "0.00"), (c["invoice_no"], "254.50", "345.50")]
    assert await state(acct, c["id"]) == ("PARTIALLY_PAID", "345.50") and (await state(acct, a["id"]))[0] == "PAID"
    s = await acct.get(f"/tenants/{t}/statement")
    assert s["closing"] == "345.50" and len(s["rows"]) == 6
    for kind in ("pdf", "xlsx"):
        assert len((await acct.get(f"/tenants/{t}/statement?format={kind}")).content) > 1000
    await balanced()


async def test_e11_overpayment_credit_and_use():
    acct, t = await As.user("accountant"), await new_tenant()
    a = await invoice(acct, t, "600")
    p = await pay(acct, t, "700")
    assert p["credit"] == "100.00" and await state(acct, a["id"]) == ("PAID", "0.00")
    [credit] = await acct.get(f"/tenant-credits?tenant_id={t}")
    b = await invoice(acct, t, "80")
    assert code(await acct.post(f"/tenant-credits/{credit['id']}/apply", {"allocations": [{"invoice_id": b["id"], "amount": "81"}]}, 422)) == "OVER_ALLOCATION"
    r = (await acct.post(f"/tenant-credits/{credit['id']}/apply", {"allocations": [{"invoice_id": b["id"], "amount": "80"}]}, 200)).json()["data"]
    assert r["remaining"] == "20.00" and (await state(acct, b["id"]))[0] == "PAID"
    await balanced()


async def test_e12_e13_riel_payments():
    acct, t = await As.user("accountant"), await new_tenant()
    a = await invoice(acct, t, "600")
    p = await pay(acct, t, "1230000", currency="KHR", settlement_currency="USD")
    assert (p["amount"], Decimal(p["exchange_rate"])) == ("300.00", Decimal("4100")) and await state(acct, a["id"]) == ("PARTIALLY_PAID", "300.00")
    q = await pay(acct, t, "1000000", currency="KHR", settlement_currency="USD")
    assert q["amount"] == "243.90" and Decimal(q["rounding_difference"]).quantize(Decimal("0.000001")) == Decimal("0.002439")
    d = await acct.get(f"/payments/{q['id']}")
    assert (Decimal(d["tendered_amount"]), d["tendered_currency"], d["rate_source"]) == (Decimal("1000000"), "KHR", d["rate_source"]) and d["rate_source"]
    pdf = await acct.get(f"/receipts/{q['receipt_id']}/pdf?format=80MM&language=KM")
    assert pdf.content[:4] == b"%PDF"
    await balanced()


async def test_same_key_pays_once():  # TC-PAY-001, AC-07
    acct, t = await As.user("accountant"), await new_tenant()
    a = await invoice(acct, t, "600")
    body = {"property_id": await property_id(acct, "P1"), "tenant_id": t, "payment_date": str(TODAY), "method": "BANK_TRANSFER", "amount": "600", "currency": "USD", "reference": "ONCE-1"}
    first = await acct.post("/payments", body, 201, headers={"Idempotency-Key": "pay-once-0001"})
    again = await acct.post("/payments", body, headers={"Idempotency-Key": "pay-once-0001"})
    assert again.status_code in (200, 201) and again.json()["data"] == first.json()["data"]
    assert code(await acct.post("/payments", {**body, "amount": "500"}, 409, headers={"Idempotency-Key": "pay-once-0001"})) == "IDEMPOTENCY_KEY_REUSED"
    assert (await acct.req("POST", "/payments", json=body, headers={"Idempotency-Key": ""})).status_code in (400, 422)
    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(func.count(Payment.id)).where(Payment.reference == "ONCE-1"))).scalar() == 1
    assert await state(acct, a["id"]) == ("PAID", "0.00")
    # the same bank reference again is a warning, not a block (BR-PAY-005)
    assert code(await acct.post("/payments", {**body, "amount": "5"}, 409)) == "DUPLICATE_REFERENCE"
    await acct.post("/payments", {**body, "amount": "5", "confirm_duplicate": True}, 201)


async def test_two_payments_at_once_never_overpay():  # TC-PAY-002
    acct, t = await As.user("accountant"), await new_tenant()
    a = await invoice(acct, t, "600")
    rs = await asyncio.gather(*(pay(acct, t, "600", [(a["id"], "600")], expect=0) for _ in range(2)), return_exceptions=True)
    codes = sorted(r.status_code for r in rs if not isinstance(r, Exception))
    assert codes[0] == 201 and codes[-1] in (409, 422), codes
    async with AsyncSessionLocal() as db:
        import uuid
        assert (await db.execute(select(func.sum(PaymentAllocation.amount)).where(PaymentAllocation.invoice_id == uuid.UUID(a["id"])))).scalar() == Decimal("600.00")


async def test_reversal_needs_someone_else_and_reopens():  # TC-PAY-003, AC-09
    acct, gm, t = await As.user("accountant"), await As.user("gm"), await new_tenant()
    a = await invoice(acct, t, "600")
    p = await pay(acct, t, "650")
    await acct.post(f"/payments/{p['id']}/reverse", {"reason": "Bank returned it"}, 200)
    assert code(await acct.post(f"/payments/{p['id']}/reverse", {"reason": "Bank returned it"}, 409)) == "REQUEST_PENDING"
    [req] = [r for r in await gm.get("/approvals?status=PENDING&page_size=200") if r["entity_id"] == p["id"]]
    assert (await acct.post(f"/approvals/{req['id']}/approve", {})).status_code in (403, 409)
    await gm.post(f"/approvals/{req['id']}/approve", {}, 200)
    d = await acct.get(f"/payments/{p['id']}")
    assert d["status"] == "REVERSED" and d["receipt"]["receipt_no"] == p["receipt_no"] and len(d["journals"]) >= 2
    assert await state(acct, a["id"]) == ("ISSUED", "600.00") or (await state(acct, a["id"]))[1] == "600.00"
    assert await acct.get(f"/tenant-credits?tenant_id={t}") == []
    await balanced()


async def test_cashier_session_blind_count_and_review():  # TC-PAY-004
    cash, acct, t = await As.user("cashier"), await As.user("accountant"), await new_tenant()
    a = await invoice(acct, t, "100")
    body = {"property_id": await property_id(cash, "P1"), "tenant_id": t, "payment_date": str(TODAY), "method": "CASH", "amount": "100", "currency": "USD"}
    assert code(await cash.post("/payments", body, 409)) in ("NO_OPEN_SESSION", "SESSION_REQUIRED")
    branch = next(b["id"] for b in await acct.get("/branches") if b["code"] == "PP1")
    s = (await cash.post("/cashier-sessions", {"branch_id": branch, "opening_float": {"USD": "50"}}, 201)).json()["data"]
    assert code(await cash.post("/cashier-sessions", {"branch_id": branch, "opening_float": {}}, 409)) == "SESSION_ALREADY_OPEN"
    assert (await cash.get("/payments/outstanding?tenant_id=" + t))["invoices"][0]["id"] == a["id"]
    await cash.get("/invoices", 403)
    await cash.post("/payments", body, 201)
    c = (await cash.post(f"/cashier-sessions/{s['id']}/close", {"counted": {"USD": "149"}, "note": "One dollar short"}, 200)).json()["data"]
    assert (Decimal(c["expected"]["USD"]), Decimal(c["variance"]["USD"])) == (Decimal("150"), Decimal("-1"))
    await cash.post(f"/cashier-sessions/{s['id']}/review", {}, 403)
    assert (await acct.post(f"/cashier-sessions/{s['id']}/review", {"note": "Checked"}, 200)).json()["data"]["status"] == "REVIEWED"
    assert code(await cash.post("/payments", body, 409)) in ("NO_OPEN_SESSION", "SESSION_REQUIRED")


async def test_unidentified_then_assigned():
    acct, t = await As.user("accountant"), await new_tenant()
    body = {"property_id": await property_id(acct, "P1"), "payment_date": str(TODAY), "method": "BANK_TRANSFER", "amount": "250", "currency": "USD", "reference": "UNKNOWN-77"}
    p = (await acct.post("/payments", body, 201)).json()["data"]
    assert p["id"] in [x["id"] for x in await acct.get("/payments?unidentified=true")]
    await balanced()
    await acct.post(f"/payments/{p['id']}/identify", {"tenant_id": t}, 200)
    assert (await acct.get(f"/tenant-credits?tenant_id={t}"))[0]["remaining"] == "250.00"
    await balanced()


async def test_move_money_between_invoices():
    acct, t = await As.user("accountant"), await new_tenant()
    a, b = await invoice(acct, t, "300"), await invoice(acct, t, "300")
    p = await pay(acct, t, "300", [(a["id"], "300")])
    await acct.post(f"/payments/{p['id']}/allocate", {"remove": [{"invoice_id": a["id"], "amount": "100"}], "allocations": [{"invoice_id": b["id"], "amount": "100"}]}, 200)
    assert (await state(acct, a["id"]))[1] == "100.00" and (await state(acct, b["id"]))[1] == "200.00"
    d = await acct.get(f"/payments/{p['id']}")
    assert sorted(x["amount"] for x in d["allocations"]) == ["-100.00", "100.00", "300.00"]
    await balanced()


async def test_refund_of_credit():  # BR-PAY-007
    acct, gm, owner, t = await As.user("accountant"), await As.user("gm"), await As.user("owner"), await new_tenant()
    p = await pay(acct, t, "200")
    [c] = await acct.get(f"/tenant-credits?tenant_id={t}")
    ask = {"source": "CREDIT", "source_id": c["id"], "reason": "Tenant left"}
    assert code(await acct.post("/refunds", {**ask, "amount": "201"}, 422)) == "INSUFFICIENT_CREDIT"
    r = (await acct.post("/refunds", {**ask, "amount": "150"}, 201)).json()["data"]
    assert code(await acct.post("/refunds", {**ask, "amount": "51"}, 422)) == "INSUFFICIENT_CREDIT"  # reserved
    payout = {"method": "BANK_TRANSFER", "paid_on": str(TODAY), "reference": "OUT-1"}
    assert (await acct.post(f"/refunds/{r['id']}/pay", payout)).status_code == 409
    await acct.post(f"/refunds/{r['id']}/approve", {"decision": "APPROVE"}, 403)
    await gm.post(f"/refunds/{r['id']}/approve", {"decision": "APPROVE"}, 200)
    await acct.post(f"/refunds/{r['id']}/pay", payout, 200)
    assert (await acct.get(f"/tenant-credits?tenant_id={t}"))[0]["remaining"] == "50.00"
    assert (await owner.post(f"/payments/{p['id']}/reverse", {"reason": "Bank returned it"})).status_code == 409  # 10.9
    await balanced()


async def test_other_property_is_out_of_scope():
    acct, off = await As.user("accountant"), await As.user("viewer")
    t = await new_tenant()
    p = await pay(acct, t, "10")
    await off.post("/payments", {}, 403)
    from tests.conftest import new_user
    far = await new_user("payscope", ["ACCT"], [{"scope_type": "PROPERTY", "scope_id": await property_id(acct, "P4")}])
    await far.get(f"/payments/{p['id']}", 404)
