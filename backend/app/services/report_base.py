"""The frame of all reports: registry, filters, columns, conversion, files (SRS 20.4, FR-RPT-008/009)."""
import csv
import io
import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import unprocessable
from app.models.auth import User
from app.models.finance import AccountingPeriod
from app.models.org import Branch, Company
from app.models.property import Property
from app.models.tenant import Tenant
from app.models.unit import RentableUnit, UnitType
from app.services import posting
from app.services.export_service import render_blocks_pdf
from app.services.ledger_service import plain_cell

ZERO = Decimal("0")
Bi = Tuple[Optional[str], Optional[str]]  # (English, Khmer)

# key: (English, Khmer, type). t text, b both languages, c code, d date, m money, n number, i whole number, p percent
COLUMNS: Dict[str, Tuple[str, str, str]] = {
    "branch": ("Branch", "សាខា", "t"), "property": ("Property", "អចលនទ្រព្យ", "t"), "property_name": ("Property name", "ឈ្មោះអចលនទ្រព្យ", "b"), "kind": ("Type", "ប្រភេទ", "b"), "manager": ("Manager", "អ្នកគ្រប់គ្រង", "t"),
    "status": ("Status", "ស្ថានភាព", "c"), "units": ("Units", "ចំនួនបន្ទប់", "i"), "unit": ("Unit", "បន្ទប់", "t"), "floor": ("Floor", "ជាន់", "t"), "size": ("Size (m²)", "ទំហំ (ម²)", "n"), "price": ("Base price", "តម្លៃគោល", "m"),
    "currency": ("Currency", "រូបិយប័ណ្ណ", "t"), "details": ("Details", "ព័ត៌មានលម្អិត", "t"), "occupied": ("Occupied", "មានអ្នកជួល", "i"), "vacant": ("Vacant", "ទំនេរ", "i"), "reserved": ("Reserved", "បានកក់", "i"),
    "maintenance": ("Maintenance", "កំពុងជួសជុល", "i"), "unavailable": ("Unavailable", "មិនអាចជួល", "i"), "rate": ("Occupancy %", "អត្រាជួល %", "p"), "area_rate": ("Occupancy by area %", "អត្រាជួលតាមផ្ទៃ %", "p"),
    "since": ("Since", "ចាប់ពី", "d"), "days": ("Days", "ចំនួនថ្ងៃ", "i"), "revenue": ("Revenue recognised", "ចំណូលទទួលស្គាល់", "m"), "expenses": ("Expenses", "ចំណាយ", "m"), "result": ("Net result", "លទ្ធផលសុទ្ធ", "m"),
    "invoiced": ("Invoiced", "បានចេញវិក្កយបត្រ", "m"), "collected": ("Collected", "ប្រមូលបាន", "m"), "collection": ("Collection %", "អត្រាប្រមូល %", "p"), "receivable": ("Receivable", "នៅជំពាក់", "m"), "deposits": ("Deposits held", "ប្រាក់កក់កាន់កាប់", "m"),
    "date": ("Date", "កាលបរិច្ឆេទ", "d"), "number": ("Number", "លេខ", "t"), "title": ("Title", "ចំណងជើង", "t"), "category": ("Category", "ប្រភេទ", "b"), "priority": ("Priority", "អាទិភាព", "c"), "cost": ("Cost", "ថ្លៃដើម", "m"),
    "event": ("Type", "ប្រភេទ", "c"), "inspector": ("Inspector", "អ្នកត្រួតពិនិត្យ", "t"), "findings": ("Findings", "ការរកឃើញ", "t"), "tenant_code": ("Tenant code", "លេខកូដអ្នកជួល", "t"), "tenant": ("Tenant", "អ្នកជួល", "b"),
    "phone": ("Phone", "ទូរសព្ទ", "t"), "email": ("Email", "អ៊ីមែល", "t"), "agreement": ("Agreement", "កិច្ចសន្យា", "t"), "start": ("Start", "ចាប់ផ្តើម", "d"), "end": ("End", "បញ្ចប់", "d"), "moved_in": ("Moved in", "ចូលនៅ", "d"),
    "rent": ("Rent", "ថ្លៃជួល", "m"), "role": ("Role", "តួនាទី", "c"), "reason": ("Reason", "មូលហេតុ", "t"), "renewal": ("Renewal", "ការបន្ត", "c"), "debit": ("Debit", "ឥណពន្ធ", "m"), "credit": ("Credit", "ឥណទាន", "m"),
    "charge": ("Charge", "បន្ទុក", "m"), "payment": ("Payment", "ការទូទាត់", "m"), "balance": ("Balance", "សមតុល្យ", "m"), "month": ("Month", "ខែ", "t"), "amount": ("Amount", "ចំនួន", "m"), "credited": ("Credited", "ឥណទាន", "m"), "net": ("Net", "សុទ្ធ", "m"),
    "invoice": ("Invoice", "វិក្កយបត្រ", "t"), "method": ("Method", "វិធីបង់", "c"), "due": ("Due date", "ថ្ងៃកំណត់បង់", "d"), "outstanding": ("Outstanding", "នៅជំពាក់", "m"), "overdue_days": ("Days overdue", "ចំនួនថ្ងៃហួស", "i"),
    "recognised": ("Recognised", "ទទួលស្គាល់", "m"), "old": ("Old rent", "ថ្លៃជួលចាស់", "m"), "new": ("New rent", "ថ្លៃជួលថ្មី", "m"), "change": ("Change %", "ប្រែប្រួល %", "p"), "approver": ("Approved by", "អនុម័តដោយ", "t"),
    "required": ("Required", "ត្រូវការ", "m"), "reference": ("Reference", "លេខយោង", "t"), "proposed": ("Proposed", "បានស្នើ", "m"), "approved": ("Approved", "បានអនុម័ត", "m"), "applied": ("Applied", "បានអនុវត្ត", "m"), "evidence": ("Evidence", "ភស្តុតាង", "t"),
    "meter": ("Meter", "កុងទ័រ", "t"), "utility": ("Utility", "សេវាប្រើប្រាស់", "b"), "previous": ("Previous", "លេខមុន", "n"), "current": ("Current", "លេខបច្ចុប្បន្ន", "n"), "consumption": ("Consumption", "បរិមាណប្រើ", "n"), "measure": ("Measured in", "ឯកតា", "t"),
    "flags": ("Flags", "សញ្ញា", "t"), "count": ("Count", "ចំនួន", "i"), "pool": ("Cost", "ចំណាយ", "t"), "basis": ("Divided by", "បែងចែកតាម", "c"), "weight": ("Weight", "ទម្ងន់", "n"), "share": ("Share", "ចំណែក", "m"),
    "vendor": ("Vendor", "អ្នកផ្គត់ផ្គង់", "t"), "contractor": ("Contractor", "អ្នកម៉ៅការ", "t"), "description": ("Description", "បរិយាយ", "t"), "operating": ("Operating", "ប្រតិបត្តិការ", "m"), "capital": ("Capital", "មូលធន", "m"), "total": ("Total", "សរុប", "m"),
    "budget": ("Budget", "ថវិកា", "m"), "actual": ("Actual", "ជាក់ស្តែង", "m"), "variance": ("Variance", "គម្លាត", "m"), "variance_pct": ("Variance %", "គម្លាត %", "p"), "not_due": ("Not due", "មិនទាន់ដល់កំណត់", "m"), "b30": ("0-30 days", "០-៣០ ថ្ងៃ", "m"),
    "b60": ("31-60 days", "៣១-៦០ ថ្ងៃ", "m"), "b90": ("61-90 days", "៦១-៩០ ថ្ងៃ", "m"), "b91": ("Over 90 days", "លើស ៩០ ថ្ងៃ", "m"), "credits": ("Tenant credit", "ឥណទានអ្នកជួល", "m"), "account": ("Account", "គណនី", "t"), "account_name": ("Account name", "ឈ្មោះគណនី", "b"),
    "opening": ("Opening", "ដើមគ្រា", "m"), "closing": ("Closing", "ចុងគ្រា", "m"), "receipts": ("Receipts", "ទទួល", "m"), "payments": ("Payments", "បង់ចេញ", "m"), "journal": ("Journal", "ទិន្នានុប្បវត្តិ", "t"), "cashier": ("Cashier", "បេឡាករ", "t"),
    "float": ("Float", "ប្រាក់ដើម", "m"), "refunds": ("Paid out", "បង់ចេញ", "m"), "expected": ("Expected", "រំពឹងទុក", "m"), "counted": ("Counted", "រាប់បាន", "m"), "reviewer": ("Reviewed by", "ពិនិត្យដោយ", "t"), "control": ("Control", "ការត្រួតពិនិត្យ", "b"),
    "user": ("User", "អ្នកប្រើ", "t"), "record": ("Record", "កំណត់ត្រា", "t"), "line": ("", "", "b"), "language": ("Language", "ភាសា", "c"),
}
FILTERS = ("period", "as_of", "year", "property", "tenant", "unit_type", "category", "account", "utility", "days", "status", "method", "price", "size")
MANAGEMENT, INCOME, PROPERTY = "financial", "income", "property"


@dataclass
class Out:
    columns: List[str]
    rows: List[Dict[str, Any]]
    sums: Tuple[str, ...] = ()  # columns with a total, for each currency
    extra: Dict[str, Any] = field(default_factory=dict)  # totals that are not sums, such as a percentage
    notes: List[Bi] = field(default_factory=list)


@dataclass
class Report:
    code: str
    name: Bi
    group: str
    access: Any  # ("module", "action") or MANAGEMENT / INCOME / PROPERTY or "control"
    filters: Tuple[str, ...]
    fn: Callable[["Ctx"], Awaitable[Out]]
    formats: Tuple[str, ...]
    financial: bool = False  # prints the framework note and the period status
    whole: bool = False  # concerns the company as a whole: not for users who are limited to some properties
    period: str = "month"  # default period


REPORTS: Dict[str, Report] = {}


def report(no: int, en: str, km: str, group: str, access: Any, filters: str = "", formats: str = "PDF XLSX CSV", **kw: Any) -> Callable[..., Any]:
    def keep(fn: Any) -> Any:
        code = f"RPT-{no:02d}"
        REPORTS[code] = Report(code, (en, km), group, access, tuple(filters.split()), fn, tuple(formats.split()), **kw)
        return fn
    return keep


def allowed(cu: Any, r: Report) -> bool:
    """Every report needs the reports module and the right on its subject; financial figures are for management, accounting and audit."""
    if not cu.has_permission("reports", "view") or (r.whole and not cu.scopes["COMPANY"]):
        return False
    if r.access == "control":
        return bool({"OWNER", "AUDITOR"} & set(cu.role_codes))
    if r.access == MANAGEMENT:
        return cu.has_permission("journals", "view") or cu.has_permission("reports", "export")
    if r.access == INCOME:
        return cu.has_permission("invoices", "view")
    if r.access == PROPERTY:
        return cu.has_permission("units", "view")
    return cu.has_permission(*r.access)


class Ctx:
    """One run: who asks, for which company and properties, with which filters."""

    def __init__(self, db: AsyncSession, cu: Any, company: Company, f: Any, r: Report):
        self.db, self.cu, self.company, self.f, self.report, self.base = db, cu, company, f, r, company.accounting_currency
        today = date.today()
        first = today.replace(day=1)
        if r.period == "day":
            start = end = today
        elif r.period == "ahead":
            start, end = today, today + timedelta(days=30)
        else:
            start, end = first, (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        self.start: date = f.date_from or (min(start, f.date_to) if f.date_to else start)
        self.end: date = f.date_to or max(end, self.start)
        if self.end < self.start:
            raise unprocessable("INVALID_DATE", "The end is before the start", "ថ្ងៃបញ្ចប់មុនថ្ងៃចាប់ផ្តើម")
        self.day: date = f.as_of or today
        self.year: int = f.year or today.year
        self._rates: Dict[Tuple[str, date], Decimal] = {}
        self.converted: Dict[str, Tuple[Decimal, date]] = {}

    async def load(self) -> "Ctx":
        cond = and_(self.cu.property_filter(), Property.company_id == self.company.id)
        if self.f.branch_id:
            cond = and_(cond, Property.branch_id == self.f.branch_id)
        if self.f.property_id:
            cond = and_(cond, Property.id == self.f.property_id)
        self.properties: Dict[uuid.UUID, Property] = {p.id: p for p in (await self.db.execute(select(Property).where(cond).order_by(Property.code))).scalars()}
        self.ids = list(self.properties)
        whole = self.company.id in self.cu.scopes["COMPANY"] and not self.f.branch_id and not self.f.property_id
        self.ledger = None if whole else self.ids  # journals without a property belong to the company as a whole
        self.units: Dict[uuid.UUID, RentableUnit] = {u.id: u for u in (await self.db.execute(select(RentableUnit).where(RentableUnit.property_id.in_(self.ids)).order_by(RentableUnit.code))).scalars()}
        self.types = {t.id: t for t in (await self.db.execute(select(UnitType))).scalars()}
        self.users = dict((await self.db.execute(select(User.id, User.username))).tuples().all())
        self.branches = {b.id: b for b in (await self.db.execute(select(Branch))).scalars()}
        self.tenants: Dict[Any, Tenant] = {}
        return self

    async def need_tenants(self, ids: Any) -> None:
        ids = [i for i in set(ids) if i and i not in self.tenants]
        for at in range(0, len(ids), 500):
            self.tenants.update({t.id: t for t in (await self.db.execute(select(Tenant).where(Tenant.id.in_(ids[at:at + 500])))).scalars()})

    async def rate(self, currency: str, day: date) -> Decimal:
        day = min(day, date.today())
        if (currency, day) not in self._rates:
            self._rates[currency, day] = await posting.to_base(self.db, self.company, currency, day)
        return self._rates[currency, day]

    async def factor(self, source: str, target: str, day: date) -> Decimal:
        """Multiplier between two currencies from the stored rate itself: the inverse of a rounded rate would be off by cents."""
        if source == target:
            return Decimal(1)
        r = await posting.rate_on(self.db, self.company.id, source, target, min(day, date.today()))
        if r is None:
            return await self.rate(source, day) / await self.rate(target, day)
        return r.rate if r.from_currency == source else 1 / r.rate

    async def to_base(self, amount: Decimal, currency: str, day: date) -> Decimal:
        return amount if currency == self.base else (amount * await self.rate(currency, day)).quantize(Decimal("0.01"))

    # ---- names for the rows
    def p(self, property_id: Any) -> Dict[str, Any]:
        p = self.properties.get(property_id)
        return {"property": p.code, "property_name": (p.name_en, p.name_km or p.name_en)} if p else {"property": "-", "property_name": ("Company", "ក្រុមហ៊ុន")}

    def u(self, unit_id: Any) -> Dict[str, Any]:
        u = self.units.get(unit_id)
        return {"unit": u.code if u else ""}

    def t(self, tenant_id: Any) -> Dict[str, Any]:
        t = self.tenants.get(tenant_id)
        return {"tenant_code": t.tenant_code if t else "", "tenant": (t.name_en or t.name_km, t.name_km or t.name_en) if t else ("", "")}

    def unit_kind(self, u: RentableUnit) -> Bi:
        return both(self.types[u.unit_type_id])


def both(x: Any) -> Bi:
    return (x.name_en, x.name_km or x.name_en)


# ------------------------------------------------------------------------------- running
FRAMEWORK: Bi = ("Accrual basis, straight-line rent; classification to be confirmed by a qualified accountant (CIAS / CIFRS for SMEs).", "គណនេយ្យបង្គរ។ ការចាត់ថ្នាក់ត្រូវបញ្ជាក់ដោយគណនេយ្យករជំនាញ (CIAS / CIFRS for SMEs)។")


async def run(db: AsyncSession, cu: Any, company: Company, r: Report, f: Any) -> Dict[str, Any]:
    """The report as plain data: the screen and every file are made from this."""
    c = await Ctx(db, cu, company, f, r).load()
    o = await r.fn(c)
    notes, cols = list(o.notes), [(k, *COLUMNS[k]) for k in o.columns]
    money = [k for k, _, _, kind in cols if kind == "m"]
    day = min(c.end if "period" in r.filters else c.day if "as_of" in r.filters else date.today(), date.today())
    if "year" in r.filters:
        day = min(date(c.year, 12, 31), date.today())
    if f.currency:  # shown in another currency: converted at the last rate of the period, said so on the report
        used = {}
        factors: Dict[str, Decimal] = {}
        for x in {*(row.get("currency") or c.base for row in o.rows), c.base}:
            factors[x] = await c.factor(x, f.currency, day)
            if x != f.currency and any((row.get("currency") or c.base) == x for row in o.rows):
                used[x] = factors[x]
        for row in o.rows:
            k = factors[row.get("currency") or c.base]
            for m in money:
                if row.get(m) is not None:
                    row[m] = (row[m] * k).quantize(Decimal("0.01"), "ROUND_HALF_UP")
            if "currency" in row:
                row["currency"] = f.currency
        for m in money:
            if o.extra.get(m) is not None:
                o.extra[m] = (o.extra[m] * factors[c.base]).quantize(Decimal("0.01"), "ROUND_HALF_UP")
        for x, k in used.items():
            r_ = f"1 {x} = {k:,.4f} {f.currency}" if k >= 1 else f"1 {f.currency} = {1 / k:,.4f} {x}"
            notes.append((f"Converted at the rate of {day:%d/%m/%Y}: {r_}", f"បម្លែងតាមអត្រាថ្ងៃទី {day:%d/%m/%Y}៖ {r_}"))
    main = f.currency or c.base
    totals: Dict[str, Dict[str, Any]] = {}
    for row in o.rows:
        if row.get("_") == "sum":
            continue
        t = totals.setdefault(row.get("currency") or main, {k: ZERO for k in o.sums})
        for k in o.sums:
            t[k] += row.get(k) or 0
    if o.extra:
        totals.setdefault(main, {}).update(o.extra)
    status = None
    if r.financial:
        notes.append(FRAMEWORK)
        months = (await db.execute(select(AccountingPeriod.status).where(AccountingPeriod.company_id == company.id, AccountingPeriod.end_date >= (c.start if "period" in r.filters else day.replace(day=1)), AccountingPeriod.start_date <= day))).scalars().all()
        status = "CLOSED" if months and all(x == "CLOSED" for x in months) else "OPEN"
    asked = {"property": c.properties[f.property_id].code if f.property_id in c.properties else None, "branch": c.branches[f.branch_id].code if f.branch_id in c.branches else None}
    return {"code": r.code, "name": r.name, "company": (company.legal_name_en, company.legal_name_km or company.legal_name_en), "currency": f.currency or ("" if "currency" in o.columns else c.base),
            "period": [c.start, c.end] if "period" in r.filters else None, "as_of": day if "as_of" in r.filters or "days" in r.filters and "period" not in r.filters else None, "year": c.year if "year" in r.filters else None,
            "filters": {k: v for k, v in asked.items() if v}, "period_status": status, "generated_at": datetime.now().astimezone(), "generated_by": cu.username, "columns": cols, "rows": o.rows,
            "totals": [{"currency": k, "values": v} for k, v in sorted(totals.items())] if o.rows and (o.sums or o.extra) else [], "notes": notes}


def as_json(d: Dict[str, Any]) -> Dict[str, Any]:
    def plain(v: Any) -> Any:
        if isinstance(v, tuple):
            return {"en": v[0], "km": v[1]}
        if isinstance(v, (Decimal, uuid.UUID)):
            return str(v)
        return v.isoformat() if isinstance(v, (date, datetime)) else v
    flat = {k: plain(v) for k, v in d.items() if k not in ("columns", "rows", "totals", "notes", "period")}
    return {**flat, "period": [x.isoformat() for x in d["period"]] if d["period"] else None, "columns": [{"key": k, "en": en, "km": km, "type": kind} for k, en, km, kind in d["columns"]],
            "rows": [{k: plain(v) for k, v in r.items()} for r in d["rows"]], "totals": [{"currency": t["currency"], "values": {k: plain(v) for k, v in t["values"].items()}} for t in d["totals"]], "notes": [plain(n) for n in d["notes"]]}


# ------------------------------------------------------------------------------- files
CODES_KM: Dict[str, str] = json.loads((Path(__file__).parent.parent / "data" / "codes_km.json").read_text(encoding="utf-8"))
LABELS: Dict[str, Bi] = {"report": ("Report", "របាយការណ៍"), "period": ("Period", "រយៈពេល"), "as_of": ("As at", "គិតត្រឹម"), "year": ("Year", "ឆ្នាំ"), "currency": ("Currency", "រូបិយប័ណ្ណ"), "property": ("Property", "អចលនទ្រព្យ"), "branch": ("Branch", "សាខា"), "filters": ("Filters", "តម្រង"),
                         "made": ("Generated", "បង្កើត"), "state": ("Accounting period", "រយៈពេលគណនេយ្យ"), "total": ("Total", "សរុប"), "all": ("All", "ទាំងអស់"), "none": ("No data for these filters", "គ្មានទិន្នន័យ")}


class Text:
    def __init__(self, language: str):
        self.km = language == "KM"

    def __call__(self, v: Any) -> str:
        return (v[1] if self.km else v[0]) or ""

    def code(self, v: Any) -> str:
        v = str(v or "")
        return CODES_KM.get(v, v.replace("_", " ").capitalize()) if self.km else v.replace("_", " ").capitalize()

    def cell(self, v: Any, kind: str, currency: str) -> str:
        if v is None or v == "":
            return ""
        if isinstance(v, tuple):
            return self(v)
        if kind == "d":
            return f"{v:%d/%m/%Y}"
        if kind == "m":
            return f"{v:,.0f}" if currency == "KHR" else f"{v:,.2f}"
        if kind in "np":
            return f"{v:,.4f}".rstrip("0").rstrip(".")
        return self.code(v) if kind == "c" else str(v)

    def head(self, d: Dict[str, Any]) -> List[Tuple[str, str]]:
        out = [(self(LABELS["report"]), d["code"])]
        if d["period"]:
            out.append((self(LABELS["period"]), f"{d['period'][0]:%d/%m/%Y} - {d['period'][1]:%d/%m/%Y}"))
        if d["as_of"]:
            out.append((self(LABELS["as_of"]), f"{d['as_of']:%d/%m/%Y}"))
        if d["year"]:
            out.append((self(LABELS["year"]), str(d["year"])))
        out.append((self(LABELS["filters"]), ", ".join(f"{self(LABELS[k])}: {v}" for k, v in d["filters"].items()) or self(LABELS["all"])))
        if d["currency"]:
            out.append((self(LABELS["currency"]), d["currency"]))
        if d["period_status"]:
            out.append((self(LABELS["state"]), self.code(d["period_status"])))
        out.append((self(LABELS["made"]), f"{d['generated_at']:%d/%m/%Y %H:%M}, {d['generated_by']}"))
        return out


def _total_row(d: Dict[str, Any], t: Dict[str, Any], w: Text) -> List[Any]:
    row = [t["values"].get(k) for k, *_ in d["columns"]]
    row[0] = f"{w(LABELS['total'])} {t['currency']}" if row[0] is None else row[0]
    return row


def to_pdf(d: Dict[str, Any], language: str) -> bytes:
    w = Text(language)
    kinds = [k for *_, k in d["columns"]]
    body = [[w.cell(r.get(k), kind, r.get("currency") or d["currency"]) for k, _, _, kind in d["columns"]] for r in d["rows"]]
    body += [[w.cell(v, kinds[i], t["currency"]) if not isinstance(v, str) else v for i, v in enumerate(_total_row(d, t, w))] for t in d["totals"]]
    # Column widths follow the longest text, within limits.
    longest = [max([len(w((en, km))) * 0.9, *(len(r[i]) for r in body[:400])], default=4) for i, (_, en, km, _) in enumerate(d["columns"])]
    size = [min(max(x, 6), 34) for x in longest]
    whole = sum(size)
    blocks: List[tuple] = [("text", w(d["company"])), ("title", w(d["name"])), ("facts", w.head(d))]
    blocks.append(("table", [w((en, km)) for _, en, km, _ in d["columns"]], body, {"widths": tuple(round(x * 100 / whole, 2) for x in size), "right": tuple(i for i, k in enumerate(kinds) if k in "mnip")}) if body else ("text", w(LABELS["none"])))
    blocks += [("text", w(n)) for n in d["notes"]]
    return render_blocks_pdf(blocks, f"{d['code']} {d['generated_at']:%d/%m/%Y %H:%M}", "", "A4L" if whole > 95 else "A4")


def to_xlsx(d: Dict[str, Any], language: str) -> bytes:
    """Numbers stay numbers, dates stay dates."""
    w, wb = Text(language), Workbook()
    ws = wb.active
    ws.title = d["code"]
    ws.append([w(d["company"])])
    ws.append([w(d["name"])])
    ws["A2"].font = Font(bold=True, size=14)
    for k, v in w.head(d):
        ws.append([k, plain_cell(v)])
    ws.append([])
    ws.append([w((en, km)) for _, en, km, _ in d["columns"]])
    top = ws.max_row
    for cell in ws[top]:
        cell.font, cell.fill, cell.alignment = Font(bold=True, color="FFFFFF"), PatternFill("solid", start_color="0F172A"), Alignment(horizontal="center")
    kinds = [k for *_, k in d["columns"]]

    def put(values: List[Any], currency: str, bold: bool = False) -> None:
        ws.append([w(v) if isinstance(v, tuple) else plain_cell(v) if isinstance(v, str) else v for v in (w.code(v) if kinds[i] == "c" and v else v for i, v in enumerate(values))])
        for i, cell in enumerate(ws[ws.max_row]):
            if kinds[i] == "m" and not isinstance(cell.value, str):
                cell.number_format = '#,##0" ៛"' if currency == "KHR" else '"$"#,##0.00' if currency == "USD" else "#,##0.00"
            elif kinds[i] == "d":
                cell.number_format = "dd/mm/yyyy"
            elif kinds[i] == "p":
                cell.number_format = "0.0"
            if bold:
                cell.font = Font(bold=True)

    for r in d["rows"]:
        put([r.get(k) for k, *_ in d["columns"]], r.get("currency") or d["currency"], r.get("_") in ("sum", "head"))
    for t in d["totals"]:
        put(_total_row(d, t, w), t["currency"], True)
    ws.freeze_panes = ws.cell(row=top + 1, column=1)
    for i in range(1, len(kinds) + 1):
        longest = max((len(str(c.value or "")) for c in ws[get_column_letter(i)][top - 1:top + 300]), default=10)
        ws.column_dimensions[get_column_letter(i)].width = min(max(longest + 3, 11), 45)
    ws.append([])
    for n in d["notes"]:
        ws.append([w(n)])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_csv(d: Dict[str, Any], language: str) -> bytes:
    w, out = Text(language), io.StringIO()
    write = csv.writer(out, lineterminator="\r\n")
    write.writerow([w(d["name"]), d["code"], w(d["company"])])
    write.writerow([f"{k}: {v}" for k, v in w.head(d)[1:]])
    write.writerow([w((en, km)) for _, en, km, _ in d["columns"]])
    for r in d["rows"]:
        write.writerow([plain_cell(w(v)) if isinstance(v, tuple) else w.code(v) if kind == "c" else v.isoformat() if kind == "d" and v else "" if v is None else plain_cell(v) for v, kind in ((r.get(k), kind) for k, _, _, kind in d["columns"])])
    for t in d["totals"]:
        write.writerow(["" if v is None else v for v in _total_row(d, t, w)])
    return out.getvalue().encode("utf-8-sig")


FILES = {"PDF": (to_pdf, "application/pdf", "pdf"), "XLSX": (to_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"), "CSV": (to_csv, "text/csv; charset=utf-8", "csv")}
