"""Dashboards by role. Each figure names its definition and its kind: invoiced, collected, receivable and recognised are never mixed (BR-RPT-001)."""
import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Awaitable, Callable, Dict, List, Optional
from sqlalchemy import func, select

from app.models.auth import ApprovalRequest
from app.models.billing import CashierSession, Payment, Receipt, Refund, TenantCredit
from app.models.maintenance import MaintenanceRequest
from app.services import metrics as m
from app.services import reports as rp
from app.services.payment_service import session_totals
from app.services.report_base import INCOME, MANAGEMENT, PROPERTY, ZERO, Bi, Ctx, Report, allowed

logger = logging.getLogger("erms.dashboard")
OPEN_WORK = ("SUBMITTED", "REVIEWED", "APPROVED", "ASSIGNED", "IN_PROGRESS", "AWAITING_PARTS")
MANAGEMENT_BOARD, PROPERTY_BOARD, CASHIER_BOARD = "management", "property", "cashier"


def frame(access: Any) -> Report:
    async def nothing(_: Ctx) -> Any: ...
    return Report("DASHBOARD", ("Dashboard", "ផ្ទាំងគ្រប់គ្រង"), "", access, ("period", "property"), nothing, ())


def boards(cu: Any) -> List[str]:
    if not cu.has_permission("dashboard", "view"):
        return []
    out = [MANAGEMENT_BOARD] if allowed(cu, frame(MANAGEMENT)) and allowed(cu, frame(INCOME)) else []
    out += [PROPERTY_BOARD] if cu.has_permission("units", "view") and cu.has_permission("agreements", "view") else []
    out += [CASHIER_BOARD] if cu.has_permission("payments", "view") else []
    if "CASHIER" in cu.role_codes:
        out.sort(key=lambda x: x != CASHIER_BOARD)
    elif "PROPMGR" in cu.role_codes:
        out.sort(key=lambda x: x != PROPERTY_BOARD)
    return out


class Board:
    def __init__(self, c: Ctx):
        self.c, self.cards, self.tables = c, [], []

    def card(self, key: str, label: Bi, value: Any, kind: str, definition: Bi, href: str, unit: str = "money", warn: bool = False) -> None:
        self.cards.append({"key": key, "label": label, "value": value, "kind": kind, "definition": definition, "href": href, "unit": unit, "warn": warn})

    def table(self, key: str, title: Bi, columns: List[str], rows: List[Dict[str, Any]], href: str) -> None:
        self.tables.append({"key": key, "title": title, "columns": columns, "rows": rows[:8], "count": len(rows), "href": href})

    async def part(self, key: str, fn: Callable[["Board"], Awaitable[None]]) -> None:
        """One figure that fails must not take the page with it."""
        try:
            await fn(self)
        except Exception:
            logger.exception("Dashboard part %s", key)
            self.cards.append({"key": key, "label": ("Temporarily unavailable", "មិនអាចប្រើបានបណ្តោះអាសន្ន"), "value": None, "kind": "NONE", "definition": ("", ""), "href": "", "unit": "none", "warn": True})

    async def money(self, rows: Any, day: date) -> Decimal:
        return sum([await self.c.to_base(x, cur, day) for x, cur in rows], ZERO)


def _q(b: Board) -> str:
    return f"&property_id={b.c.f.property_id}" if b.c.f.property_id else ""


async def units(b: Board) -> None:
    c = b.c
    o = m.occupancy((await m.unit_states(c.db, c.ids, min(c.end, date.today()))).values())
    active = sum(p.status == "ACTIVE" for p in c.properties.values())
    b.card("properties", ("Properties", "អចលនទ្រព្យ"), active, "COUNT", ("Active properties in your scope.", "អចលនទ្រព្យសកម្មក្នុងវិសាលភាពរបស់អ្នក។"), "/properties", "int")
    b.card("units", ("Rentable units", "បន្ទប់សម្រាប់ជួល"), o["units"], "COUNT", ("Units that are not retired.", "បន្ទប់ដែលមិនទាន់ឈប់ប្រើ។"), "/units", "int")
    b.card("occupied", ("Occupied", "មានអ្នកជួល"), o["occupied"], "COUNT", ("Units with an active agreement where the tenant moved in.", "បន្ទប់មានកិច្ចសន្យាសកម្ម និងអ្នកជួលបានចូលនៅ។"), "/units?status=OCCUPIED", "int")
    b.card("vacant", ("Vacant", "ទំនេរ"), o["vacant"], "COUNT", ("Units that are free: not occupied, reserved, unavailable or under maintenance.", "បន្ទប់ទំនេរ មិនមានអ្នកជួល មិនបានកក់ មិនជួសជុល។"), "/units?status=AVAILABLE", "int")
    b.card("maintenance", ("Under maintenance", "កំពុងជួសជុល"), o["maintenance"], "COUNT", ("Units with the status Under maintenance.", "បន្ទប់មានស្ថានភាពកំពុងជួសជុល។"), "/units?status=UNDER_MAINTENANCE", "int")
    b.card("occupancy", ("Occupancy rate", "អត្រាជួល"), o["rate"], "COUNT", ("Occupied units divided by units that can be let (without unavailable and retired ones). Same as RPT-04.", "បន្ទប់មានអ្នកជួល ចែកនឹងបន្ទប់ដែលអាចជួលបាន។ ដូច RPT-04។"), "/reports?code=RPT-04" + _q(b), "pct")


def _span(b: Board) -> str:
    return f"&date_from={b.c.start}&date_to={b.c.end}" + _q(b)


async def income(b: Board) -> None:
    c, day = b.c, min(b.c.end, date.today())
    b.card("invoiced", ("Rent invoiced", "ថ្លៃជួលបានចេញវិក្កយបត្រ"), await b.money([(x, i.currency) for i, _, x in await m.billed(c.db, c.ids, c.start, c.end)], c.end), "INVOICED",
           ("Rent lines of issued invoices for the period, less credit notes, without tax. Same as RPT-17.", "ជួរថ្លៃជួលនៃវិក្កយបត្រសម្រាប់រយៈពេល ដកលិខិតឥណទាន មិនរាប់ពន្ធ។ ដូច RPT-17។"), "/reports?code=RPT-17" + _span(b))
    b.card("collected", ("Rent collected", "ថ្លៃជួលប្រមូលបាន"), await b.money([(x, i.currency) for _, i, _, _, x in await m.collected(c.db, c.ids, c.start, c.end)], c.end), "COLLECTED",
           ("Payments received in the period that settled rent, whichever month the rent was for. Same as RPT-18.", "ការទូទាត់ក្នុងរយៈពេលសម្រាប់ថ្លៃជួល ទោះសម្រាប់ខែណាក៏ដោយ។ ដូច RPT-18។"), "/reports?code=RPT-18" + _span(b))
    open_ = await m.receivable(c.db, c.ids, day)
    b.card("outstanding", ("Outstanding rent", "ថ្លៃជួលនៅជំពាក់"), await b.money([(x, i.currency) for i, _, x in await m.receivable_lines(c.db, open_, ("RENT",))], day), "RECEIVABLE",
           ("The rent part of unpaid invoices at the end of the period (today at the latest). Same as RPT-19.", "ផ្នែកថ្លៃជួលនៃវិក្កយបត្រមិនទាន់បង់ នៅចុងរយៈពេល។ ដូច RPT-19។"), f"/reports?code=RPT-19&as_of={day}" + _q(b))
    late = [(x, i.currency) for i, x in open_ if x > 0 and m.is_overdue(i, day)]
    b.card("overdue", (f"Overdue invoices ({len(late)})", f"វិក្កយបត្រហួសកំណត់ ({len(late)})"), await b.money(late, day), "RECEIVABLE", ("Open amounts of invoices past their due date and grace days. Same as RPT-20.", "ចំនួននៅជំពាក់នៃវិក្កយបត្រហួសថ្ងៃកំណត់ និងថ្ងៃអនុគ្រោះ។ ដូច RPT-20។"), f"/reports?code=RPT-20&as_of={day}" + _q(b), warn=bool(late))
    b.card("deposits", ("Deposits held", "ប្រាក់កក់កាន់កាប់"), await b.money([(x, d.currency) for d, x in await m.deposits(c.db, c.ids, day)], day), "LIABILITY", ("Security deposits that still belong to tenants. A liability, not income. Same as RPT-25.", "ប្រាក់កក់ជារបស់អ្នកជួល។ ជាបំណុល មិនមែនចំណូល។ ដូច RPT-25។"), f"/reports?code=RPT-25&as_of={day}" + _q(b))


async def costs(b: Board) -> None:
    c = b.c
    rows = await m.incurred(c.db, c.ids, c.start, c.end)
    b.card("operating", ("Operating expenses", "ចំណាយប្រតិបត្តិការ"), await b.money([(x.amount, e.currency) for e, x, k in rows if not k.is_capital], c.end), "EXPENSE", ("Approved expenses that arose in the period, paid or not, without capital spending. Same as RPT-35.", "ចំណាយអនុម័តកើតក្នុងរយៈពេល ទោះបង់ហើយ ឬនៅ។ ដូច RPT-35។"), "/reports?code=RPT-35" + _span(b))
    b.card("repairs", ("Maintenance expenses", "ចំណាយជួសជុល"), await b.money([(x.amount, e.currency) for e, x, k in rows if k.mapping_key == "EXPENSE:REPAIR"], c.end), "EXPENSE", ("The part of the operating expenses for repairs. Same as RPT-36.", "ផ្នែកជួសជុលនៃចំណាយប្រតិបត្តិការ។ ដូច RPT-36។"), "/reports?code=RPT-36" + _span(b))


async def result(b: Board) -> None:
    rows = await rp.performance(b.c)
    r, e = (sum((x[k] for x in rows), ZERO) for k in ("revenue", "expenses"))
    b.card("revenue", ("Revenue recognised", "ចំណូលទទួលស្គាល់"), r, "RECOGNISED", ("Revenue of posted journals in the period. Same as RPT-44.", "ចំណូលនៃទិន្នានុប្បវត្តិក្នុងរយៈពេល។ ដូច RPT-44។"), "/reports?code=RPT-44" + _span(b))
    b.card("result", ("Net result", "លទ្ធផលសុទ្ធ"), r - e, "RECOGNISED", ("Revenue recognised less expenses incurred. Deposits are not included.", "ចំណូលទទួលស្គាល់ ដកចំណាយ។ មិនរាប់ប្រាក់កក់។"), "/reports?code=RPT-44" + _span(b), warn=r < e)
    b.table("performance", ("By property", "តាមអចលនទ្រព្យ"), ["property", "property_name", "revenue", "expenses", "result", "collection", "receivable"], sorted(rows, key=lambda x: -x["revenue"]), "/reports?code=RPT-06" + _span(b))


async def endings(b: Board) -> None:
    rows = await rp.expiring(b.c, 60)
    b.card("expiring", ("Ending within 60 days", "ផុតកំណត់ក្នុង ៦០ ថ្ងៃ"), len(rows), "COUNT", ("Active agreements that end in the next 60 days. Same as RPT-14.", "កិច្ចសន្យាសកម្មដែលផុតកំណត់ក្នុង ៦០ ថ្ងៃ។ ដូច RPT-14។"), "/reports?code=RPT-14" + _q(b), "int")
    due = [r for r in rows if r["renewal"] in ("NONE", "WITHDRAWN")]
    b.card("renewals", ("Renewal to decide", "ការបន្តត្រូវសម្រេច"), len(due), "COUNT", ("Those without an offer to renew.", "កិច្ចសន្យាដែលមិនទាន់មានសំណើបន្ត។"), "/renewals", "int", bool(due))
    b.table("expiring", ("Agreements ending soon", "កិច្ចសន្យាជិតផុតកំណត់"), ["days", "property", "unit", "tenant", "renewal"], rows, "/reports?code=RPT-14" + _q(b))


async def work(b: Board) -> None:
    c = b.c
    if not c.cu.has_permission("maintenance", "view"):
        return
    rows = (await c.db.execute(select(MaintenanceRequest).where(MaintenanceRequest.property_id.in_(c.ids), MaintenanceRequest.status.in_(OPEN_WORK)).order_by(MaintenanceRequest.created_at))).scalars().all()
    urgent = sum(r.priority in ("URGENT", "EMERGENCY") for r in rows)
    b.card("requests", (f"Open maintenance requests ({urgent} urgent)", f"សំណើជួសជុលបើក ({urgent} បន្ទាន់)"), len(rows), "COUNT", ("Requests that are not completed, closed, rejected or cancelled.", "សំណើដែលមិនទាន់បញ្ចប់ ឬបិទ។"), "/maintenance", "int", urgent > 0)


async def approvals(b: Board) -> None:
    c = b.c
    if not c.cu.has_permission("approvals", "view"):
        return
    rows = (await c.db.execute(select(ApprovalRequest).where(ApprovalRequest.status == "PENDING"))).scalars().all()
    mine = [r for r in rows if set(r.approver_roles) & set(c.cu.role_codes) and (r.property_id is None or r.property_id in c.properties) and r.requested_by != c.cu.id]
    b.card("approvals", ("Waiting for your approval", "រង់ចាំការអនុម័តរបស់អ្នក"), len(mine), "COUNT", ("Requests that your role decides, except your own.", "សំណើដែលតួនាទីរបស់អ្នកសម្រេច លើកលែងសំណើផ្ទាល់ខ្លួន។"), "/approvals", "int", bool(mine))


async def moves(b: Board) -> None:
    c, start, end = b.c, b.c.start, b.c.end
    c.start, c.end = date.today(), date.today() + timedelta(days=30)
    try:
        ins, outs = (await rp.rpt12(c)).rows, (await rp.rpt13(c)).rows
    finally:
        c.start, c.end = start, end
    b.card("move_ins", ("Move-ins in 30 days", "ចូលនៅក្នុង ៣០ ថ្ងៃ"), len(ins), "COUNT", ("Scheduled and active agreements that start in the next 30 days. Same as RPT-12.", "កិច្ចសន្យាដែលចាប់ផ្តើមក្នុង ៣០ ថ្ងៃ។ ដូច RPT-12។"), "/reports?code=RPT-12" + _q(b), "int")
    b.card("move_outs", ("Move-outs in 30 days", "ចាកចេញក្នុង ៣០ ថ្ងៃ"), len(outs), "COUNT", ("Agreements that end or were given notice for the next 30 days. Same as RPT-13.", "កិច្ចសន្យាដែលបញ្ចប់ ឬមានការជូនដំណឹងក្នុង ៣០ ថ្ងៃ។ ដូច RPT-13។"), "/reports?code=RPT-13" + _q(b), "int")
    b.table("move_ins", ("Coming move-ins", "ការចូលនៅខាងមុខ"), ["date", "property", "unit", "tenant"], ins, "/reports?code=RPT-12" + _q(b))
    b.table("move_outs", ("Coming move-outs", "ការចាកចេញខាងមុខ"), ["date", "event", "property", "unit", "tenant"], outs, "/reports?code=RPT-13" + _q(b))


async def late_tenants(b: Board) -> None:
    c, day, out = b.c, date.today(), {}
    if not c.cu.has_permission("invoices", "view"):
        return
    for i, x in await m.receivable(c.db, c.ids, day):
        if x > 0 and m.is_overdue(i, day):
            r = out.setdefault((i.tenant_id, i.currency), {"outstanding": ZERO, "overdue_days": 0, "currency": i.currency})
            r["outstanding"] += x
            r["overdue_days"] = max(r["overdue_days"], m.days_overdue(i, day))
    await c.need_tenants(t for t, _ in out)
    b.table("late_tenants", ("Overdue tenants", "អ្នកជួលហួសកំណត់បង់"), ["tenant_code", "tenant", "overdue_days", "outstanding", "currency"], sorted(({**c.t(t), **r} for (t, _), r in out.items()), key=lambda r: -r["overdue_days"]), "/invoices?overdue=true")


async def desk(b: Board) -> None:
    c, day = b.c, date.today()
    got = (await c.db.execute(select(Payment.method, Payment.tendered_currency, func.count(Payment.id), func.sum(Payment.tendered_amount)).where(Payment.property_id.in_(c.ids), Payment.status == "COMPLETED", Payment.payment_date == day).group_by(Payment.method, Payment.tendered_currency))).all()
    b.card("today", (f"Received today ({sum(n for _, _, n, _ in got)})", f"បានទទួលថ្ងៃនេះ ({sum(n for _, _, n, _ in got)})"), await b.money([(Decimal(x), cur) for _, cur, _, x in got], day), "COLLECTED", ("Completed payments dated today, all methods.", "ការទូទាត់ថ្ងៃនេះ គ្រប់វិធី។"), "/payments")
    b.table("methods", ("Received today by method", "បានទទួលថ្ងៃនេះតាមវិធី"), ["method", "count", "amount", "currency"], [{"method": k, "count": n, "amount": Decimal(x), "currency": cur} for k, cur, n, x in got], "/payments")
    rows = await m.receivable(c.db, c.ids, day)
    b.card("open_invoices", (f"Outstanding invoices ({len(rows)})", f"វិក្កយបត្រមិនទាន់បង់ ({len(rows)})"), await b.money([(x, i.currency) for i, x in rows], day), "RECEIVABLE", ("Everything tenants still owe on issued invoices, all charges.", "ចំនួនទាំងអស់ដែលអ្នកជួលនៅជំពាក់។"), "/invoices")
    free = (await c.db.execute(select(TenantCredit.remaining, TenantCredit.currency).where(TenantCredit.property_id.in_(c.ids), TenantCredit.remaining > 0))).tuples().all()
    unknown = (await c.db.execute(select(Payment.amount, Payment.currency).where(Payment.property_id.in_(c.ids), Payment.unidentified.is_(True), Payment.tenant_id.is_(None), Payment.status == "COMPLETED"))).tuples().all()
    b.card("unallocated", (f"Unallocated ({len(free) + len(unknown)})", f"មិនទាន់បែងចែក ({len(free) + len(unknown)})"), await b.money([*free, *unknown], day), "LIABILITY", ("Credit of tenants and receipts of unknown payers.", "ឥណទានអ្នកជួល និងប្រាក់ពីអ្នកបង់មិនស្គាល់។"), "/payments")
    back = (await c.db.execute(select(Refund.amount, Refund.currency).where(Refund.property_id.in_(c.ids), Refund.status.in_(("PENDING", "APPROVED"))))).tuples().all()
    b.card("refunds", (f"Refund requests ({len(back)})", f"សំណើសងប្រាក់ ({len(back)})"), await b.money(back, day), "LIABILITY", ("Refunds that wait for approval or payment.", "ការសងប្រាក់រង់ចាំការអនុម័ត ឬការបង់។"), "/payments?tab=refunds")
    latest = (await c.db.execute(select(Payment, Receipt.receipt_no).join(Receipt, Receipt.payment_id == Payment.id).where(Payment.property_id.in_(c.ids)).order_by(Payment.created_at.desc()).limit(8))).all()
    await c.need_tenants(p.tenant_id for p, _ in latest)
    b.table("receipts", ("Latest receipts", "បង្កាន់ដៃចុងក្រោយ"), ["date", "number", "tenant", "method", "amount", "currency"], [{"date": p.payment_date, "number": no, **c.t(p.tenant_id), "method": p.method, "amount": p.amount, "currency": p.currency} for p, no in latest], "/payments")
    q = select(CashierSession).where(CashierSession.branch_id.in_({p.branch_id for p in c.properties.values()})).order_by(CashierSession.opened_at.desc()).limit(8)
    if "CASHIER" in c.cu.role_codes:
        q = q.where(CashierSession.cashier_id == c.cu.id)
    out = []
    for s in (await c.db.execute(q)).scalars().all():
        want = s.expected or await session_totals(c.db, s)
        out += [{"date": m.local_day(s.opened_at), "cashier": c.users.get(s.cashier_id, ""), "number": s.session_no, "status": s.status, "expected": Decimal(x), "variance": Decimal((s.variance or {}).get(cur) or 0) if s.variance is not None else None, "currency": cur} for cur, x in want.items()]
    b.table("sessions", ("Cash sessions", "វេនបេឡា"), ["date", "cashier", "number", "status", "expected", "variance", "currency"], out, "/payments?tab=sessions")


PARTS: Dict[str, List[Callable[[Board], Awaitable[None]]]] = {MANAGEMENT_BOARD: [units, income, costs, result, endings, work, approvals], PROPERTY_BOARD: [units, moves, endings, work, approvals, late_tenants], CASHIER_BOARD: [desk]}
ACCESS: Dict[str, Any] = {MANAGEMENT_BOARD: MANAGEMENT, PROPERTY_BOARD: PROPERTY, CASHIER_BOARD: PROPERTY}


async def build(c: Ctx, kind: str, currency: Optional[str]) -> Dict[str, Any]:
    from app.services.report_base import COLUMNS
    b = Board(c)
    for fn in PARTS[kind]:
        await b.part(fn.__name__, fn)
    day, note, factor = min(c.end, date.today()), None, Decimal(1)
    if currency and currency != c.base:
        factor = await c.factor(c.base, currency, day)
        note = (f"Converted at the rate of {day:%d/%m/%Y}: 1 {c.base} = {factor:,.2f} {currency}", f"បម្លែងតាមអត្រាថ្ងៃទី {day:%d/%m/%Y}៖ 1 {c.base} = {factor:,.2f} {currency}")
        for x in b.cards:
            if x["unit"] == "money":
                x["value"] = (x["value"] * factor).quantize(Decimal("0.01"))
        for t in b.tables:
            if "currency" not in t["columns"]:
                for r in t["rows"]:
                    r.update({k: (r[k] * factor).quantize(Decimal("0.01")) for k in t["columns"] if COLUMNS[k][2] == "m" and r.get(k) is not None})
    for t in b.tables:
        t["columns"] = [{"key": k, "en": COLUMNS[k][0], "km": COLUMNS[k][1], "type": COLUMNS[k][2]} for k in t["columns"]]
    return {"type": kind, "currency": currency or c.base, "date_from": c.start, "date_to": c.end, "note": note, "cards": b.cards, "tables": b.tables}
