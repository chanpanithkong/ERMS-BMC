"""Reports and dashboards (AT-RPT-01, 02, AT-DSH-01, 02, AT-EXP-02, AT-ACC-03)."""
import io
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from tests.conftest import As, active, code, draft_body, invoice, make_unit, new_tenant, new_tenant_code, pay, property_id

pytestmark = pytest.mark.asyncio(loop_scope="session")
TODAY = date.today()
D = Decimal
ALL = [f"RPT-{n:02d}" for n in range(1, 49)]


async def run(u: As, no: int, expect: int = 200, **f):
    r = await u.post(f"/reports/RPT-{no:02d}", f, expect)
    return r.json()["data"] if expect == 200 else r


def total(d: dict, key: str, currency: str = "USD") -> Decimal:
    return next((D(t["values"][key]) for t in d["totals"] if t["currency"] == currency), D(0))


@pytest.fixture(scope="module", autouse=True)
def data():
    return {}


async def seed(data: dict) -> dict:
    """An active agreement, invoices of different ages, partly paid, an expense. Made once."""
    if data:
        return data
    acct = await As.user("accountant")
    unit = await make_unit(f"RPT{uuid.uuid4().hex[:4]}")
    data["agreement"] = await active(await draft_body(acct, {unit: "600"}, TODAY - timedelta(days=5), TODAY + timedelta(days=45)))
    t, data["tenant_code"] = await new_tenant_code()
    data["tenant"] = t
    for price, late, paid in (("1000", 100, "400"), ("500", 45, None), ("300", 10, None), ("200", -10, "50")):
        inv = await invoice(acct, t, price, due=TODAY - timedelta(days=late))
        if paid:
            await pay(acct, t, paid, [(inv["id"], paid)])
    await invoice(acct, t, "80", charge="ELECTRICITY")
    cat = next(c["id"] for c in await acct.get("/expense-categories") if not c["is_capital"])
    for amount in ("120", "30"):
        r = await acct.post("/expenses", {"property_id": await property_id(acct, "P1"), "category_id": cat, "description": "Guard service", "expense_date": str(TODAY), "currency": "USD", "amount": amount}, 201)
        await (await As.user("owner")).post(f"/expenses/{r.json()['data']['id']}/approve", {"decision": "APPROVE"}, 200)
    return data


async def test_every_report_runs_in_every_format(data):
    s, owner = await seed(data), await As.user("owner")
    listed = {r["code"]: r for r in await owner.get("/reports")}
    assert sorted(listed) == ALL
    for no, r in enumerate(ALL, 1):
        f = {"tenant_id": s["tenant"]} if no == 15 else {}
        d = await run(owner, no, **f)
        assert d["columns"] and all(c["km"] or c["key"] == "line" for c in d["columns"]), r
        for kind in listed[r]["formats"]:
            res = await owner.post(f"/reports/{r}/export", {**f, "format": kind, "language": "KM" if no % 2 else "EN"}, 200)
            head = {"PDF": b"%PDF", "XLSX": b"PK", "CSV": b"\xef\xbb\xbf"}[kind]
            assert res.content.startswith(head), (r, kind)


async def test_aging_equals_the_control_account(data):
    s, acct = await seed(data), await As.user("accountant")
    for day in (TODAY, TODAY - timedelta(days=20)):
        ag, tb = await run(acct, 40, as_of=str(day), currency="USD"), await run(acct, 43, as_of=str(day))
        ar = next((D(r["debit"] or 0) - D(r["credit"] or 0) for r in tb["rows"] if r["account"] == "1100"), D(0))
        assert total(ag, "total") == ar, day  # AT-RPT-01
        assert total(tb, "debit") == total(tb, "credit")
    mine = next(r for r in (await run(acct, 40))["rows"] if r["tenant_code"] == s["tenant_code"])
    assert [mine[k] for k in ("not_due", "b30", "b60", "b90", "b91", "total")] == ["150.00", "380.00", "500.00", "0", "600.00", "1630.00"]
    overdue = {r["invoice"] for r in (await run(acct, 20, tenant_id=s["tenant"]))["rows"]}
    assert len(overdue) == 3


async def test_figures_agree_between_reports(data):
    s, acct = await seed(data), await As.user("accountant")
    span = {"date_from": str(TODAY - timedelta(days=200)), "date_to": str(TODAY)}
    billed, collected = await run(acct, 17, **span), await run(acct, 18, **span)
    assert total(await run(acct, 21, **span, currency="USD"), "invoiced") == total(await run(acct, 17, **span, currency="USD"), "net") == total(await run(acct, 22, **span, currency="USD"), "invoiced")
    by_tenant = next(r for r in (await run(acct, 23, **span))["rows"] if r["tenant_code"] == s["tenant_code"])
    assert (by_tenant["invoiced"], by_tenant["collected"], by_tenant["outstanding"]) == ("2000.00", "450.00", "1630.00")
    assert total(billed, "net") >= 2000 and total(collected, "amount") >= 450
    history = await run(acct, 15, tenant_id=s["tenant"], **span)
    assert history["rows"][-1]["balance"] == "1630.00"
    pl = await run(acct, 44, **span)
    lines = {(r.get("account_name") or {}).get("en"): r.get("amount") for r in pl["rows"]}
    perf = await run(acct, 6, **span)
    assert D(lines["Total revenue"]) == total(perf, "revenue") and D(lines["Net result"]) == total(perf, "result") == total(perf, "revenue") - total(perf, "expenses")
    assert total(await run(acct, 35, **span), "amount") == total(await run(acct, 38, **span), "operating") == total(await run(acct, 37, **span), "operating")
    sheet = {(r.get("account_name") or {}).get("en"): r.get("amount") for r in (await run(acct, 45))["rows"]}
    assert D(sheet["Total assets"]) == D(sheet["Liabilities and equity"])
    cash, flow = await run(acct, 41, **span), {(r.get("account_name") or {}).get("en"): r.get("amount") for r in (await run(acct, 46, **span))["rows"]}
    assert D(flow["Closing cash and bank"]) == total(cash, "closing")
    # AT-ACC-03: deposits are a liability and agree with the ledger.
    held = await run(acct, 25, currency="USD")
    tb = next(r for r in (await run(acct, 43))["rows"] if r["account"] == "2100")
    assert D(tb["credit"]) == total(held, "balance") > 0
    ledger = await run(acct, 42, **span)
    assert total(ledger, "debit") == total(ledger, "credit")


async def test_dashboard_equals_the_reports(data):
    s, gm = await seed(data), await As.user("gm")
    assert await gm.get("/dashboards") and "management" in await gm.get("/dashboards")
    pid = await property_id(gm, "P1")
    first = TODAY.replace(day=1)
    span = f"date_from={first}&date_to={TODAY}&property_id={pid}"
    cards = {c["key"]: c for c in (await gm.get(f"/dashboards/management?{span}"))["cards"]}
    f = {"date_from": str(first), "date_to": str(TODAY), "property_id": pid, "currency": "USD"}
    assert D(cards["invoiced"]["value"]) == total(await run(gm, 17, **f), "net")  # AT-DSH-01
    assert D(cards["collected"]["value"]) == total(await run(gm, 18, **f), "amount")
    assert D(cards["outstanding"]["value"]) == total(await run(gm, 19, property_id=pid, currency="USD"), "outstanding")
    assert D(cards["overdue"]["value"]) == total(await run(gm, 20, property_id=pid, currency="USD"), "outstanding")
    assert D(cards["deposits"]["value"]) == total(await run(gm, 25, property_id=pid, currency="USD"), "balance")
    assert D(cards["operating"]["value"]) == total(await run(gm, 35, **f), "amount") >= 150
    assert cards["occupancy"]["value"] == (await run(gm, 4, property_id=pid))["totals"][0]["values"]["rate"]
    assert cards["expiring"]["value"] == len((await run(gm, 14, property_id=pid))["rows"]) >= 1
    assert all(c["definition"]["en"] and c["definition"]["km"] for c in cards.values())
    khr = {c["key"]: c for c in (await gm.get(f"/dashboards/management?{span}&currency=KHR"))["cards"]}
    assert D(khr["invoiced"]["value"]) == D(cards["invoiced"]["value"]) * 4100
    # AT-DSH-02: money for an old month counts as collected now, not as invoiced now.
    acct = await As.user("accountant")
    old = await invoice(acct, s["tenant"], "1000", due=TODAY - timedelta(days=70))
    before = {c["key"]: D(c["value"] or 0) for c in (await gm.get(f"/dashboards/management?{span}"))["cards"]}
    await pay(acct, s["tenant"], "1000", [(old["id"], "1000")])
    after = {c["key"]: D(c["value"] or 0) for c in (await gm.get(f"/dashboards/management?{span}"))["cards"]}
    assert after["collected"] - before["collected"] == 1000 and after["invoiced"] == before["invoiced"]


async def test_property_and_cashier_dashboards(data):
    await seed(data)
    pm, cashier = await As.user("propmgr"), await As.user("cashier")
    assert (await pm.get("/dashboards"))[0] == "property" and await cashier.get("/dashboards") == ["cashier"]
    d = await pm.get("/dashboards/property")
    assert {"vacant", "move_ins", "move_outs", "expiring", "requests", "approvals"} <= {c["key"] for c in d["cards"]} and {t["key"] for t in d["tables"]} >= {"late_tenants"}
    assert not any(c["unit"] == "none" for c in d["cards"])
    d = await cashier.get("/dashboards/cashier")
    assert {c["key"] for c in d["cards"]} == {"today", "open_invoices", "unallocated", "refunds"}
    await cashier.get("/dashboards/management", 403)


async def test_rights_and_export_log(data):
    await seed(data)
    cashier, auditor, acct = await As.user("cashier"), await As.user("auditor"), await As.user("accountant")
    mine = {r["code"] for r in await cashier.get("/reports")}
    assert "RPT-47" in mine and not mine & {"RPT-42", "RPT-43", "RPT-44", "RPT-45", "RPT-48", "RPT-06"}
    await run(cashier, 43, 403)
    await cashier.post("/reports/RPT-47/export", {"format": "PDF"}, 403)
    await run(acct, 48, 403)
    d = await run(auditor, 48, date_from=str(TODAY - timedelta(days=5)), date_to=str(TODAY))
    assert d["notes"]
    assert code(await acct.post("/reports/RPT-42/export", {"format": "PDF"}, 409)) == "FORMAT_NOT_AVAILABLE"
    assert code(await run(acct, 15, 422)) == "TENANT_REQUIRED"
    # AT-RPT-02
    await acct.post("/reports/RPT-20/export", {"format": "CSV"}, 200)
    log = (await auditor.get("/audit-logs?action=export&page_size=5"))[0]
    assert log["entity_type"] == "RPT-20" and log["username"] == "accountant"


async def test_excel_has_numbers_and_the_header(data):
    s, acct = await seed(data), await As.user("accountant")
    r = await acct.post("/reports/RPT-20/export", {"format": "XLSX", "tenant_id": s["tenant"]}, 200)
    ws = load_workbook(io.BytesIO(r.content)).active
    cells = [c.value for row in ws.iter_rows() for c in row]
    assert "RPT-20" in cells and any(isinstance(c, (int, float)) and c == 500 for c in cells)
    pdf = await acct.post("/reports/RPT-44/export", {"format": "PDF", "language": "KM"}, 200)
    assert len(pdf.content) > 3000


async def test_large_file_is_made_in_the_background(data, monkeypatch):
    await seed(data)
    from app.api.v1 import reports as api
    monkeypatch.setattr(api, "DIRECT_ROWS", 0)
    acct = await As.user("accountant")
    f = (await acct.post("/reports/RPT-20/export", {"format": "CSV"}, 200)).json()["data"]
    assert (await acct.get("/reports/files"))[0]["status"] == "READY"  # the test client waits for background tasks
    assert (await acct.req("GET", f"/reports/files/{f['file_id']}", 200)).content.startswith(b"\xef\xbb\xbf")
    await (await As.user("owner")).get(f"/reports/files/{f['file_id']}", 404)
    assert any("RPT-20" in n["title"] for n in (await acct.get("/notifications"))["items"])


async def test_shared_figures_of_a_property(data):
    """AT-EXP-02: revenue and expenses count when they arise, whatever was paid."""
    acct, t, pid = await As.user("accountant"), await new_tenant(), None
    pid = await property_id(acct, "P4")
    span = {"date_from": str(TODAY.replace(day=1)), "date_to": str(TODAY), "property_id": pid}
    before = (await run(acct, 6, **span))["rows"][0]
    inv = await invoice(acct, t, "10000", prop="P4")
    await pay(acct, t, "8000", [(inv["id"], "8000")], prop="P4")
    cat = next(c["id"] for c in await acct.get("/expense-categories") if not c["is_capital"])
    for amount in ("2000", "1000"):
        r = (await acct.post("/expenses", {"property_id": pid, "category_id": cat, "description": "Guard service", "expense_date": str(TODAY), "currency": "USD", "amount": amount}, 201)).json()["data"]
        await (await As.user("owner")).post(f"/expenses/{r['id']}/approve", {"decision": "APPROVE"}, 200)
        if amount == "2000":
            await acct.post(f"/expenses/{r['id']}/pay", {"amount": amount, "method": "BANK_TRANSFER", "paid_on": str(TODAY), "reference": "TT-2"}, 201)
    after = (await run(acct, 6, **span))["rows"][0]
    assert {k: D(after[k]) - D(before[k]) for k in ("revenue", "expenses", "result", "collected", "receivable")} == {"revenue": 10000, "expenses": 3000, "result": 7000, "collected": 8000, "receivable": 2000}
