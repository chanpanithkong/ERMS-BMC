"""Expenses, vendors, budgets (AT-EXP-01, FR-EXP-001..007)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from tests.conftest import As, code, make_unit, property_id

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()


async def category(u: As, code_: str = "SECURITY") -> str:
    rows = await u.get("/expense-categories")
    return next((c["id"] for c in rows if c["code"] == code_), rows[0]["id"])


async def vendor(u: As, **extra) -> dict:
    return (await u.post("/vendors", {"name": f"Vendor {uuid.uuid4().hex[:6]}", **extra}, 201)).json()["data"]


async def body(u: As, amount: str = "100", prop: str = "P1", **extra) -> dict:
    return {"property_id": await property_id(u, prop), "category_id": await category(u), "description": "Monthly service", "expense_date": str(TODAY), "currency": "USD", "amount": amount, **extra}


async def approved(u: As, **kw) -> str:
    eid = (await u.post("/expenses", await body(u, **kw), 201)).json()["data"]["id"]
    r = await (await As.user("owner")).post(f"/expenses/{eid}/approve", {"decision": "APPROVE"}, 200)
    assert r.json()["data"]["status"] == "APPROVED"
    return eid


async def test_expense_from_entry_to_payment():
    acct = await As.user("accountant")
    v = await vendor(acct)
    b = await body(acct, "100", vendor_id=v["id"], vendor_invoice_no="INV 77", tax_amount="10")
    eid = (await acct.post("/expenses", b, 201)).json()["data"]["id"]
    # AT-EXP-01
    r = await acct.post("/expenses", {**b, "vendor_invoice_no": "inv77"}, 409)
    assert code(r) == "DUPLICATE_VENDOR_INVOICE"
    pay = {"amount": "60", "method": "BANK_TRANSFER", "paid_on": str(TODAY), "reference": "TT-1"}
    assert code(await acct.post(f"/expenses/{eid}/pay", pay, 409)) == "INVALID_STATE_TRANSITION"
    pm = await As.user("propmgr")
    assert (await pm.post(f"/expenses/{eid}/approve", {"decision": "APPROVE"}, 200)).json()["data"]["status"] == "APPROVED"
    assert (await acct.post(f"/expenses/{eid}/pay", pay, 201)).json()["data"]["status"] == "PARTIALLY_PAID"
    assert code(await acct.post(f"/expenses/{eid}/pay", {**pay, "amount": "50.01"}, 422)) == "AMOUNT_TOO_HIGH"
    assert code(await acct.post(f"/expenses/{eid}/cancel", {"reason": "Entered twice"}, 409)) == "INVALID_STATE_TRANSITION"
    d = await acct.get(f"/expenses/{eid}")
    assert (d["total"], d["paid"], d["open"], d["vendor_name"]) == ("110.00", "60.00", "50.00", v["name"])
    r = await acct.post(f"/expenses/{eid}/payments/{d['payments'][0]['id']}/reverse", {"reason": "Bank refused it"}, 200)
    assert r.json()["data"]["status"] == "APPROVED"
    assert (await acct.post(f"/expenses/{eid}/cancel", {"reason": "Entered twice"}, 200)).json()["data"]["status"] == "CANCELLED"
    assert all(Decimal(x["difference"]) == 0 for x in (await acct.get("/accounting/reconciliation"))["rows"])


async def test_limits_and_who_may_pay():
    acct = await As.user("accountant")
    eid = (await acct.post("/expenses", await body(acct, "1000"), 201)).json()["data"]["id"]
    r = await (await As.user("propmgr")).post(f"/expenses/{eid}/approve", {"decision": "APPROVE"}, 200)
    assert r.json()["data"]["status"] == "PENDING"  # above the property manager's limit: goes on to the General Manager
    r = await (await As.user("gm")).post(f"/expenses/{eid}/approve", {"decision": "APPROVE"}, 200)
    assert r.json()["data"]["status"] == "APPROVED"
    eid = await approved(acct, amount="1000")
    r = await (await As.user("owner")).post(f"/expenses/{eid}/pay", {"amount": "1000", "method": "BANK_TRANSFER", "paid_on": str(TODAY), "reference": "X1"}, 403)
    assert code(r) == "SOD_VIOLATION"
    await (await As.user("cashier")).get(f"/expenses/{eid}", 403)


async def test_shared_expense_is_divided_without_a_lost_cent():
    acct = await As.user("accountant")
    ids = [await property_id(acct, p) for p in ("P1", "P2", "P3")]
    r = await acct.post("/expenses", await body(acct, "100", shared={"method": "EQUAL", "property_ids": ids}), 201)
    d = await acct.get(f"/expenses/{r.json()['data']['id']}")
    assert sorted(x["amount"] for x in d["lines"]) == ["33.33", "33.33", "33.34"]
    units = [await make_unit(f"EXP-{i}{uuid.uuid4().hex[:4]}") for i in range(2)]
    r = await acct.post("/expenses", await body(acct, "90", shared={"method": "AREA", "unit_ids": units}), 201)
    d = await acct.get(f"/expenses/{r.json()['data']['id']}")
    assert [x["amount"] for x in d["lines"]] == ["45.00", "45.00"] and all(x["unit_code"] for x in d["lines"])
    bad = {"method": "MANUAL", "property_ids": ids[:2], "amounts": {ids[0]: "50", ids[1]: "40"}}
    assert code(await acct.post("/expenses", await body(acct, "100", shared=bad), 422)) == "ALLOCATION_MISMATCH"


async def test_bank_details_are_restricted():
    acct = await As.user("accountant")
    v = await vendor(acct, bank_details="ABA 000 123 456")
    assert "ABA" not in str(v) and v["has_bank_details"]
    assert (await acct.get(f"/vendors/{v['id']}/bank-details"))["bank_details"] == "ABA 000 123 456"
    await (await As.user("gm")).get(f"/vendors/{v['id']}/bank-details", 403)
    logs = await (await As.user("auditor")).get("/audit-logs?action=vendor.bank_details_revealed")
    assert any(x["entity_id"] == v["id"] for x in logs)


async def test_budget_warning_and_category():
    acct, owner = await As.user("accountant"), await As.user("owner")
    accounts = await owner.get("/accounting/accounts")
    acc = next(a for a in accounts if a["account_type"] == "EXPENSE" and not a["is_control"])
    ar = next(a for a in accounts if a["code"] == "1100")
    name = f"C{uuid.uuid4().hex[:5].upper()}"
    assert code(await owner.post("/expense-categories", {"code": name, "name_en": "Gardening", "account_id": ar["id"]}, 422)) == "INVALID_ACCOUNT"
    cat = (await owner.post("/expense-categories", {"code": name, "name_en": "Gardening", "account_id": acc["id"]}, 201)).json()["data"]
    pid = await property_id(acct, "P2")
    await acct.put("/budgets", {"property_id": pid, "category_id": cat["id"], "year": TODAY.year, "currency": "USD", "months": ["10"] * 12}, 200)
    assert next(b for b in await acct.get(f"/budgets?year={TODAY.year}&property_id={pid}") if b["category_id"] == cat["id"])["total"] == "120.00"
    first, second = [(await acct.post("/expenses", {**await body(acct, x, "P2"), "category_id": cat["id"]}, 201)).json()["data"] for x in ("100", "30")]
    assert (first["over_budget"], second["over_budget"]) == (False, True)
