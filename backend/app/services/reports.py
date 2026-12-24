"""The report catalogue RPT-01..48 (SRS 20.2, 20.3). Figures come from metrics.py and statements.py, the frame from report_base.py."""
import re
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import func, or_, select

from app.core.exceptions import unprocessable
from app.models.agreement import AgreementTenant, AgreementUnit, AgreementVersion, RentalAgreement, RentalSchedule, RentalScheduleVersion, ScheduleChargeLine
from app.models.auth import ApprovalHistory, ApprovalLimit, ApprovalRequest, AuditLog, Role
from app.models.billing import CashierSession, CreditNote, DepositDeduction, DepositTransaction, Invoice, Payment, Receipt, Refund, SecurityDeposit, TenantCredit
from app.models.expense import Expense, ExpenseCategory, ExpensePayment, PropertyBudget, Vendor
from app.models.finance import AccountMapping, JournalEntry, JournalLine
from app.models.inspection import Inspection, InspectionItem
from app.models.lease_end import AgreementNotice, MoveOut, RenewalOffer, TerminationRequest
from app.models.maintenance import Contractor, MaintenanceCategory, MaintenanceRequest, WorkOrder
from app.models.property import PropertyType
from app.models.tenant import Tenant, TenantContact
from app.models.unit import UnitAttributeDefinition, UnitAttributeValue
from app.models.utility import MeterReading, SharedCostAllocation, SharedCostPool, UtilityMeter, UtilityType
from app.services import metrics as m
from app.services import statements as st
from app.services.charges import CHARGES
from app.services.report_base import INCOME, MANAGEMENT, PROPERTY, ZERO, Bi, Ctx, Out, both, report
from app.services.tenant_service import tenant_filter
from app.services.unit_service import held_units

PORTFOLIO, TENANTS, RENT, DEPOSITS, UTILITIES, EXPENSES, FINANCE = "PORTFOLIO", "TENANTS", "RENT", "DEPOSITS", "UTILITIES", "EXPENSES", "FINANCE"
SHARED: Bi = ("A payment settles an invoice as a whole; its lines share it in proportion, tax included.", "ការទូទាត់មួយទូទាត់វិក្កយបត្រទាំងមូល ហើយបែងចែកតាមសមាមាត្រនៃជួរ រួមទាំងពន្ធ។")
NO_TAX: Bi = ("Without tax, less credit notes; written-off amounts stay included.", "មិនរាប់បញ្ចូលពន្ធ ដកលិខិតឥណទាន។ បំណុលលុបចោលនៅតែរាប់បញ្ចូល។")
WARN_DEPOSIT: Bi = ("Security deposits are a liability and never part of revenue.", "ប្រាក់កក់ជាបំណុល មិនមែនជាចំណូលទេ។")


async def _all(c: Ctx, q: Any) -> List[Any]:
    return list((await c.db.execute(q)).all())


async def _one(c: Ctx, q: Any) -> List[Any]:
    return list((await c.db.execute(q)).scalars())


async def _agreements(c: Ctx, *where: Any) -> Dict[uuid.UUID, RentalAgreement]:
    rows = await _one(c, select(RentalAgreement).where(RentalAgreement.property_id.in_(c.ids), *where).order_by(RentalAgreement.start_date))
    await c.need_tenants(a.primary_tenant_id for a in rows)
    return {a.id: a for a in rows}


async def _units_of(c: Ctx, ids: Any) -> Dict[uuid.UUID, List[AgreementUnit]]:
    out: Dict[uuid.UUID, List[AgreementUnit]] = defaultdict(list)
    for x in await _one(c, select(AgreementUnit).where(AgreementUnit.agreement_id.in_(ids))):
        out[x.agreement_id].append(x)
    return out


def _codes(c: Ctx, units: List[AgreementUnit]) -> str:
    return ", ".join(sorted(c.u(x.unit_id)["unit"] for x in units))


async def _rents(c: Ctx, version_ids: Any) -> Dict[uuid.UUID, List[ScheduleChargeLine]]:
    out: Dict[uuid.UUID, List[ScheduleChargeLine]] = defaultdict(list)
    for x in await _one(c, select(ScheduleChargeLine).where(ScheduleChargeLine.schedule_version_id.in_(version_ids), ScheduleChargeLine.charge_code == "RENT").order_by(ScheduleChargeLine.start_date, ScheduleChargeLine.line_no)):
        out[x.schedule_version_id].append(x)
    return out


# =============================================================================== property reports
@report(1, "Property register", "បញ្ជីអចលនទ្រព្យ", PORTFOLIO, ("properties", "view"), "property")
async def rpt01(c: Ctx) -> Out:
    kinds, n = {x.id: x for x in await _one(c, select(PropertyType))}, defaultdict(int)
    for u in c.units.values():
        n[u.property_id] += u.status != "RETIRED"
    rows = [{"branch": c.branches[p.branch_id].code, **c.p(p.id), "kind": both(kinds[p.property_type_id]), "manager": c.users.get(p.manager_user_id, ""), "status": p.status, "units": n[p.id]} for p in c.properties.values()]
    return Out(["branch", "property", "property_name", "kind", "manager", "status", "units"], sorted(rows, key=lambda r: (r["branch"], r["property"])), ("units",))


@report(2, "Unit register", "បញ្ជីបន្ទប់", PORTFOLIO, ("units", "view"), "property unit_type status")
async def rpt02(c: Ctx) -> Out:
    text: Dict[Any, List[str]] = defaultdict(list)
    for v, d in await _all(c, select(UnitAttributeValue, UnitAttributeDefinition).join(UnitAttributeDefinition, UnitAttributeDefinition.id == UnitAttributeValue.definition_id).where(UnitAttributeValue.unit_id.in_(select(UnitAttributeValue.unit_id))).order_by(UnitAttributeDefinition.sort_order)):
        if v.unit_id in c.units:
            text[v.unit_id].append(f"{d.name_en}: {v.value}")
    rows = [{**c.p(u.property_id), "unit": u.code, "floor": u.floor, "kind": c.unit_kind(u), "size": u.size, "price": u.base_price, "currency": u.currency, "status": u.status, "details": "; ".join(text[u.id])}
            for u in c.units.values() if (u.status == c.f.status if c.f.status else u.status != "RETIRED") and c.f.unit_type_id in (None, u.unit_type_id)]
    return Out(["property", "unit", "floor", "kind", "size", "price", "currency", "status", "details"], sorted(rows, key=lambda r: (r["property"], r["unit"])))


@report(3, "Unit availability", "បន្ទប់ទំនេរ", PORTFOLIO, ("units", "view"), "period property unit_type price size", "PDF XLSX", period="ahead")
async def rpt03(c: Ctx) -> Out:
    held = set(await _one(c, held_units(c.start, c.end)))
    rows = [{**c.p(u.property_id), "unit": u.code, "floor": u.floor, "kind": c.unit_kind(u), "size": u.size, "price": u.base_price, "currency": u.currency, "status": u.status}
            for u in c.units.values() if u.id not in held and u.status not in ("UNDER_MAINTENANCE", "UNAVAILABLE", "RETIRED") and c.f.unit_type_id in (None, u.unit_type_id)
            and (c.f.max_price is None or u.base_price <= c.f.max_price) and (c.f.min_size is None or (u.size or 0) >= c.f.min_size)]
    return Out(["property", "unit", "floor", "kind", "size", "price", "currency", "status"], sorted(rows, key=lambda r: (r["property"], r["kind"][0], r["unit"])))


@report(4, "Occupancy", "អត្រាជួល", PORTFOLIO, PROPERTY, "as_of property", "PDF XLSX")
async def rpt04(c: Ctx) -> Out:
    states, groups = await m.unit_states(c.db, c.ids, c.day), defaultdict(list)
    for i, s in states.items():
        groups[c.units[i].property_id, c.unit_kind(c.units[i])].append(i)

    def area(ids: Any) -> Optional[Decimal]:
        ids = [i for i in ids if states[i] not in ("UNAVAILABLE", "RETIRED")]
        return m.pct(sum((c.units[i].size or ZERO for i in ids if states[i] == "OCCUPIED"), ZERO), sum((c.units[i].size or ZERO for i in ids), ZERO))
    rows = [{**c.p(p), "kind": kind, **m.occupancy(states[i] for i in ids), "area_rate": area(ids)} for (p, kind), ids in groups.items()]
    rows.sort(key=lambda r: (r["property"], -(r["rate"] or 0)))
    return Out(["property", "property_name", "kind", "units", "occupied", "vacant", "reserved", "maintenance", "unavailable", "rate", "area_rate"], rows, ("units", "occupied", "vacant", "reserved", "maintenance", "unavailable"),
               {"rate": m.occupancy(states.values())["rate"], "area_rate": area(states)}, [("Occupied divided by units that can be let (not unavailable, not retired).", "បន្ទប់មានអ្នកជួល ចែកនឹងបន្ទប់ដែលអាចជួលបាន។")])


@report(5, "Vacancy", "បន្ទប់ទំនេរ និងរយៈពេល", PORTFOLIO, PROPERTY, "as_of property", "PDF XLSX")
async def rpt05(c: Ctx) -> Out:
    states = await m.unit_states(c.db, c.ids, c.day)
    left = dict((a, b) for a, b in await _all(c, select(MoveOut.unit_id, func.max(MoveOut.moved_out_on)).where(MoveOut.moved_out_on <= c.day).group_by(MoveOut.unit_id)))
    rows = []
    for i, s in states.items():
        if s == "AVAILABLE":
            u = c.units[i]
            since = left.get(i) or m.local_day(u.created_at)
            rows.append({**c.p(u.property_id), "unit": u.code, "kind": c.unit_kind(u), "price": u.base_price, "currency": u.currency, "since": since, "days": max((c.day - since).days, 0)})
    o = m.occupancy(states.values())
    return Out(["property", "unit", "kind", "price", "currency", "since", "days"], sorted(rows, key=lambda r: (r["property"], -r["days"])), notes=[
        (f"Vacant {o['vacant']} + occupied {o['occupied']} + reserved {o['reserved']} + maintenance {o['maintenance']} + unavailable {o['unavailable']} = {o['units']} units.",
         f"ទំនេរ {o['vacant']} + មានអ្នកជួល {o['occupied']} + បានកក់ {o['reserved']} + ជួសជុល {o['maintenance']} + មិនអាចជួល {o['unavailable']} = {o['units']} បន្ទប់។"),
        ("Counted from the last move-out, or from registration when nobody lived there yet.", "គិតចាប់ពីការចាកចេញចុងក្រោយ ឬពីការចុះបញ្ជី។")])


async def performance(c: Ctx) -> List[Dict[str, Any]]:
    """Revenue, cost, collection, receivables and deposits of each property, in the accounting currency."""
    pl = await st.by_property(c.db, c.company.id, c.start, c.end, ("REVENUE", "EXPENSE"), properties=c.ledger)
    out: Dict[Any, Dict[str, Decimal]] = {p: defaultdict(lambda: ZERO) for p in c.ids}
    everything = tuple({v[2] for v in CHARGES.values()} - {"DEPOSIT", "ADVANCE"})
    for i, x, amount in await m.billed(c.db, c.ids, c.start, c.end, everything):
        out[i.property_id]["invoiced"] += await c.to_base(amount, i.currency, c.end)
    for _, i, _, _, part in await m.collected(c.db, c.ids, c.start, c.end, everything):
        out[i.property_id]["collected"] += await c.to_base(part, i.currency, c.end)
    for i, x in await m.receivable(c.db, c.ids, c.end):
        out[i.property_id]["receivable"] += await c.to_base(x, i.currency, c.end)
    for d, x in await m.deposits(c.db, c.ids, c.end):
        out[d.property_id]["deposits"] += await c.to_base(x, d.currency, c.end)
    rows = []
    for p in [*c.ids, *([None] if None in pl else [])]:
        x, y = pl.get(p, {}), out.get(p, defaultdict(lambda: ZERO))
        r, e = x.get("REVENUE", ZERO), x.get("EXPENSE", ZERO)
        rows.append({"id": str(p) if p else None, **c.p(p), "revenue": r, "expenses": e, "result": r - e, "invoiced": y["invoiced"], "collected": y["collected"], "collection": m.pct(y["collected"], y["invoiced"]), "receivable": y["receivable"], "deposits": y["deposits"]})
    return rows


@report(6, "Property performance", "លទ្ធផលតាមអចលនទ្រព្យ", PORTFOLIO, MANAGEMENT, "period property", "PDF XLSX", financial=True)
async def rpt06(c: Ctx) -> Out:
    rows = await performance(c)
    whole = {k: sum((r[k] for r in rows), ZERO) for k in ("collected", "invoiced")}
    return Out(["property", "property_name", "revenue", "expenses", "result", "invoiced", "collected", "collection", "receivable", "deposits"], rows, ("revenue", "expenses", "result", "invoiced", "collected", "receivable", "deposits"),
               {"collection": m.pct(whole["collected"], whole["invoiced"])}, [WARN_DEPOSIT, ("Revenue and expenses are posted journals; invoiced and collected come from billing and payments.", "ចំណូល និងចំណាយមកពីទិន្នានុប្បវត្តិ។ ការចេញវិក្កយបត្រ និងការប្រមូលមកពីប្រព័ន្ធវិក្កយបត្រ និងការទូទាត់។")])


@report(7, "Maintenance history", "ប្រវត្តិជួសជុល", PORTFOLIO, ("maintenance", "view"), "period property category")
async def rpt07(c: Ctx) -> Out:
    cats = {x.id: x for x in await _one(c, select(MaintenanceCategory))}
    q = select(MaintenanceRequest).where(MaintenanceRequest.property_id.in_(c.ids)).order_by(MaintenanceRequest.created_at)
    found = [r for r in await _one(c, q) if c.start <= m.local_day(r.created_at) <= c.end]
    costs = {e.id: e for e in await _one(c, select(Expense).where(Expense.maintenance_request_id.in_([r.id for r in found]), Expense.status.in_(m.INCURRED)))}
    spent: Dict[Any, Decimal] = defaultdict(lambda: ZERO)
    for e in costs.values():
        spent[e.maintenance_request_id, e.currency] += e.total
    rows = [{"date": m.local_day(r.created_at), "number": r.request_no, **c.p(r.property_id), **c.u(r.unit_id), "category": both(cats[r.category_id]), "title": r.title, "priority": r.priority, "status": r.status, "cost": spent[r.id, r.currency], "currency": r.currency} for r in found]
    return Out(["date", "number", "property", "unit", "category", "title", "priority", "status", "cost", "currency"], sorted(rows, key=lambda r: (r["property"], r["unit"], r["date"])), ("cost",))


@report(8, "Inspection history", "ប្រវត្តិត្រួតពិនិត្យ", PORTFOLIO, ("inspections", "view"), "period property", "PDF")
async def rpt08(c: Ctx) -> Out:
    day = func.coalesce(func.date(Inspection.completed_at), Inspection.scheduled_on)
    found = await _one(c, select(Inspection).where(Inspection.property_id.in_(c.ids), Inspection.scheduled_on >= c.start - timedelta(days=400), Inspection.scheduled_on <= c.end + timedelta(days=400)).order_by(day))
    found = [i for i in found if c.start <= (m.local_day(i.completed_at) if i.completed_at else i.scheduled_on) <= c.end]
    bad: Dict[Any, List[str]] = defaultdict(list)
    for x in await _one(c, select(InspectionItem).where(InspectionItem.inspection_id.in_([i.id for i in found]), InspectionItem.condition.in_(("DAMAGED", "MISSING"))).order_by(InspectionItem.sort_order)):
        bad[x.inspection_id].append(f"{x.name_en}: {x.condition.lower()}" + (f" ({x.notes})" if x.notes else ""))
    rows = [{"date": m.local_day(i.completed_at) if i.completed_at else i.scheduled_on, **c.p(i.property_id), **c.u(i.unit_id), "event": i.inspection_type, "status": i.status, "inspector": c.users.get(i.inspector_id, ""), "findings": "; ".join(bad[i.id])} for i in found]
    return Out(["property", "unit", "date", "event", "status", "inspector", "findings"], sorted(rows, key=lambda r: (r["property"], r["unit"], r["date"])))


# =============================================================================== tenant reports
@report(9, "Tenant register", "បញ្ជីអ្នកជួល", TENANTS, ("tenants", "view"), "property status", "XLSX CSV")
async def rpt09(c: Ctx) -> Out:
    q = select(Tenant).where(tenant_filter(c.cu), Tenant.company_id == c.company.id).order_by(Tenant.name_en)
    if c.f.status:
        q = q.where(Tenant.status == c.f.status)
    if c.f.property_id:
        q = q.where(Tenant.id.in_(select(AgreementTenant.tenant_id).join(RentalAgreement, RentalAgreement.id == AgreementTenant.agreement_id).where(RentalAgreement.property_id.in_(c.ids))))
    found = await _one(c, q)
    contact: Dict[Any, str] = {}
    for x in await _one(c, select(TenantContact).order_by(TenantContact.is_primary)):
        contact[x.tenant_id, x.contact_type] = x.value
    kinds = {"INDIVIDUAL": ("Individual", "បុគ្គល"), "COMPANY": ("Company", "ក្រុមហ៊ុន"), "ORGANIZATION": ("Organisation", "អង្គការ")}
    rows = [{"tenant_code": t.tenant_code, "tenant": (t.name_en or t.name_km, t.name_km or t.name_en), "kind": kinds.get(t.tenant_type, (t.tenant_type.capitalize(), t.tenant_type)), "phone": contact.get((t.id, "PHONE"), ""), "email": contact.get((t.id, "EMAIL"), ""), "status": t.status} for t in found]
    return Out(["tenant_code", "tenant", "kind", "phone", "email", "status"], rows, notes=[("Identity documents are not part of this report.", "របាយការណ៍នេះមិនមានឯកសារអត្តសញ្ញាណទេ។")])


@report(10, "Current tenants", "អ្នកជួលបច្ចុប្បន្ន", TENANTS, ("tenants", "view"), "as_of property", "PDF XLSX")
async def rpt10(c: Ctx) -> Out:
    ags = await _agreements(c, RentalAgreement.status.in_(("ACTIVE", "RENEWED", "TERMINATED", "EXPIRED")), RentalAgreement.start_date <= c.day)
    units, gone = await _units_of(c, ags), {(a, u): d for a, u, d in await _all(c, select(MoveOut.agreement_id, MoveOut.unit_id, MoveOut.moved_out_on))}
    latest = {a: v for a, v in await _all(c, select(RentalSchedule.agreement_id, RentalScheduleVersion.id).join(RentalScheduleVersion, RentalScheduleVersion.schedule_id == RentalSchedule.id).where(RentalSchedule.agreement_id.in_(ags)).order_by(RentalScheduleVersion.version_no))}
    lines, rows = await _rents(c, list(latest.values())), []
    for a in ags.values():
        for x in units[a.id]:
            if x.occupancy_start > c.day or (gone.get((a.id, x.unit_id)) or date.max) <= c.day or (a.status != "ACTIVE" and (x.occupancy_end or date.max) < c.day):
                continue
            rent = [ln.amount for ln in lines[latest.get(a.id)] if ln.unit_id in (x.unit_id, None) and ln.start_date <= c.day and (ln.end_date or date.max) >= c.day]
            rows.append({**c.p(a.property_id), **c.u(x.unit_id), **c.t(a.primary_tenant_id), "agreement": a.agreement_no, "start": a.start_date, "end": a.end_date, "moved_in": x.moved_in_on, "rent": rent[-1] if rent else None, "currency": a.currency})
    return Out(["property", "unit", "tenant_code", "tenant", "agreement", "start", "end", "moved_in", "rent", "currency"], sorted(rows, key=lambda r: (r["property"], r["unit"])))


@report(11, "Tenant history", "ប្រវត្តិអ្នកជួល", TENANTS, ("tenants", "view"), "tenant property", "PDF")
async def rpt11(c: Ctx) -> Out:
    ags = await _agreements(c, RentalAgreement.status.notin_(("DRAFT",)))
    q = select(AgreementTenant).where(AgreementTenant.agreement_id.in_(ags))
    links = await _one(c, q.where(AgreementTenant.tenant_id == c.f.tenant_id) if c.f.tenant_id else q)
    await c.need_tenants(x.tenant_id for x in links)
    units, rows = await _units_of(c, ags), []
    for x in links:
        a = ags[x.agreement_id]
        rows.append({**c.t(x.tenant_id), "agreement": a.agreement_no, "role": x.role, **c.p(a.property_id), "unit": _codes(c, units[a.id]), "start": a.start_date, "end": a.end_date, "status": a.status})
    return Out(["tenant_code", "tenant", "agreement", "role", "property", "unit", "start", "end", "status"], sorted(rows, key=lambda r: (r["tenant_code"], r["start"])))


@report(12, "Upcoming move-ins", "ការចូលនៅខាងមុខ", TENANTS, ("agreements", "view"), "period property", "PDF XLSX", period="ahead")
async def rpt12(c: Ctx) -> Out:
    ags = await _agreements(c, RentalAgreement.status.in_(("SCHEDULED", "ACTIVE")), RentalAgreement.start_date >= c.start, RentalAgreement.start_date <= c.end)
    units = await _units_of(c, ags)
    rows = [{"date": a.start_date, **c.p(a.property_id), "unit": _codes(c, left), **c.t(a.primary_tenant_id), "agreement": a.agreement_no, "status": a.status} for a in ags.values() if (left := [x for x in units[a.id] if x.moved_in_on is None])]
    return Out(["date", "property", "unit", "tenant_code", "tenant", "agreement", "status"], rows)


@report(13, "Upcoming move-outs", "ការចាកចេញខាងមុខ", TENANTS, ("agreements", "view"), "period property", "PDF XLSX", period="ahead")
async def rpt13(c: Ctx) -> Out:
    ags = await _agreements(c, RentalAgreement.status.in_(("ACTIVE", "TERMINATED", "EXPIRED")))
    units, gone = await _units_of(c, ags), {(a, u) for a, u in await _all(c, select(MoveOut.agreement_id, MoveOut.unit_id))}
    when: Dict[Any, Tuple[date, str]] = {a.id: (a.end_date, "EXPIRY") for a in ags.values() if a.end_date}
    when.update({n.agreement_id: (n.intended_end, "NOTICE") for n in await _one(c, select(AgreementNotice).where(AgreementNotice.agreement_id.in_(ags)).order_by(AgreementNotice.created_at))})
    when.update({x.agreement_id: (x.end_date, "TERMINATION") for x in await _one(c, select(TerminationRequest).where(TerminationRequest.agreement_id.in_(ags), TerminationRequest.status == "APPROVED"))})
    rows = [{"date": day, "event": why, **c.p(ags[i].property_id), "unit": _codes(c, left), **c.t(ags[i].primary_tenant_id), "agreement": ags[i].agreement_no, "status": ags[i].status}
            for i, (day, why) in when.items() if c.start <= day <= c.end and (left := [x for x in units[i] if (i, x.unit_id) not in gone])]
    return Out(["date", "event", "property", "unit", "tenant_code", "tenant", "agreement", "status"], sorted(rows, key=lambda r: r["date"]))


async def expiring(c: Ctx, days: int) -> List[Dict[str, Any]]:
    today = date.today()
    ags = await _agreements(c, RentalAgreement.status == "ACTIVE", RentalAgreement.end_date >= today, RentalAgreement.end_date <= today + timedelta(days=days))
    units = await _units_of(c, ags)
    offers = {o.agreement_id: o.status for o in await _one(c, select(RenewalOffer).where(RenewalOffer.agreement_id.in_(ags)).order_by(RenewalOffer.offer_no))}
    return sorted(({"days": (a.end_date - today).days, "end": a.end_date, **c.p(a.property_id), "unit": _codes(c, units[a.id]), **c.t(a.primary_tenant_id), "agreement": a.agreement_no, "renewal": offers.get(a.id, "NONE")} for a in ags.values()), key=lambda r: r["days"])


@report(14, "Expiring agreements", "កិច្ចសន្យាជិតផុតកំណត់", TENANTS, ("agreements", "view"), "days property", "PDF XLSX")
async def rpt14(c: Ctx) -> Out:
    return Out(["days", "end", "property", "unit", "tenant_code", "tenant", "agreement", "renewal"], await expiring(c, c.f.days or 60))


@report(15, "Tenant payment history", "ប្រវត្តិទូទាត់របស់អ្នកជួល", TENANTS, ("payments", "view"), "tenant period property", "PDF XLSX")
async def rpt15(c: Ctx) -> Out:
    from app.models.property import Property
    from app.services.finance_documents import statement
    t = (await c.db.execute(select(Tenant).where(Tenant.id == c.f.tenant_id, Tenant.company_id == c.company.id, tenant_filter(c.cu)))).scalar_one_or_none() if c.f.tenant_id else None
    if t is None:
        raise unprocessable("TENANT_REQUIRED", "Choose a tenant", "សូមជ្រើសរើសអ្នកជួល")
    rows: List[Dict[str, Any]] = []
    for cur in sorted(set(await _one(c, select(Invoice.currency).where(Invoice.tenant_id == t.id).distinct()))):
        s = await statement(c.db, t, Property.id.in_(c.ids), cur, c.start, c.end)
        rows.append({"_": "head", "event": "OPENING", "date": c.start, "balance": s["opening"], "currency": cur})
        rows += [{"date": r["date"], "event": r["kind"], "number": r["document"], "description": r["text"], "charge": r["debit"] or None, "payment": r["credit"] or None, "balance": r["balance"], "currency": cur} for r in s["rows"]]
        rows.append({"_": "sum", "event": "CLOSING", "date": min(c.end, date.today()), "balance": s["closing"], "currency": cur})
    return Out(["date", "event", "number", "description", "charge", "payment", "balance", "currency"], rows, notes=[(f"{t.name_en or t.name_km} ({t.tenant_code})", f"{t.name_km or t.name_en} ({t.tenant_code})")])


# =============================================================================== rental income
async def _rent_accounts(c: Ctx) -> set:
    return set(await _one(c, select(AccountMapping.account_id).where(AccountMapping.company_id == c.company.id, AccountMapping.mapping_key == "CHARGE:RENT")))


async def _recognised(c: Ctx, start: date, end: date, column: Any) -> Dict[Any, Decimal]:
    q = select(column, func.sum(JournalLine.base_credit - JournalLine.base_debit)).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).where(
        JournalEntry.company_id == c.company.id, JournalEntry.status == "POSTED", JournalEntry.entry_date >= start, JournalEntry.entry_date <= end, JournalLine.account_id.in_(await _rent_accounts(c)))
    if c.ledger is not None:
        q = q.where(JournalLine.property_id.in_(c.ledger))
    return {k: Decimal(v or 0) for k, v in await _all(c, q.group_by(column))}


@report(16, "Monthly rental income", "ចំណូលជួលប្រចាំខែ", RENT, MANAGEMENT, "year property", "PDF XLSX", financial=True)
async def rpt16(c: Ctx) -> Out:
    by_day, months = await _recognised(c, date(c.year, 1, 1), date(c.year, 12, 31), JournalEntry.entry_date), defaultdict(lambda: ZERO)
    for d, x in by_day.items():
        months[d.month] += x
    return Out(["month", "recognised"], [{"month": f"{n:02d}/{c.year}", "recognised": months[n]} for n in range(1, 13)], ("recognised",))


@report(17, "Rent billed", "ថ្លៃជួលបានចេញវិក្កយបត្រ", RENT, INCOME, "period property")
async def rpt17(c: Ctx) -> Out:
    found = await m.billed(c.db, c.ids, c.start, c.end)
    await c.need_tenants(i.tenant_id for i, _, _ in found)
    rows = [{"date": m.begins(i, x), **c.p(i.property_id), **c.u(x.unit_id), **c.t(i.tenant_id), "invoice": i.invoice_no, "amount": x.amount - x.discount, "credited": x.amount - x.discount - amount, "net": amount, "currency": i.currency} for i, x, amount in found]
    return Out(["date", "property", "unit", "tenant_code", "tenant", "invoice", "amount", "credited", "net", "currency"], rows, ("amount", "credited", "net"), notes=[NO_TAX])


@report(18, "Rent collected", "ថ្លៃជួលប្រមូលបាន", RENT, INCOME, "period property method", "PDF XLSX")
async def rpt18(c: Ctx) -> Out:
    found = [x for x in await m.collected(c.db, c.ids, c.start, c.end) if not c.f.method or x[2].method == c.f.method]
    await c.need_tenants(i.tenant_id for _, i, _, _, _ in found)
    receipts = {a: b for a, b in await _all(c, select(Receipt.payment_id, Receipt.receipt_no).where(Receipt.payment_id.in_([p.id for _, _, p, _, _ in found])))}
    rows = [{"date": a.allocated_on, "number": receipts.get(p.id) or p.payment_no, "method": p.method, **c.p(i.property_id), **c.t(i.tenant_id), "invoice": i.invoice_no, "amount": part, "currency": i.currency} for a, i, p, _, part in found]
    other = sum([await c.to_base(part, i.currency, c.end) for _, i, _, _, part in await m.collected(c.db, c.ids, c.start, c.end, sources=("CREDIT", "ADVANCE", "DEPOSIT"))], ZERO)
    return Out(["date", "number", "method", "property", "tenant_code", "tenant", "invoice", "amount", "currency"], rows, ("amount",), notes=[SHARED, (f"Not included: {other:,.2f} {c.base} of rent settled from tenant credit, advance rent or deposits.", f"មិនរាប់បញ្ចូល៖ {other:,.2f} {c.base} ដែលទូទាត់ពីឥណទាន ថ្លៃជួលបង់មុន ឬប្រាក់កក់។")])


@report(19, "Outstanding rent", "ថ្លៃជួលនៅជំពាក់", RENT, INCOME, "as_of property tenant", "PDF XLSX")
async def rpt19(c: Ctx) -> Out:
    found = await m.receivable_lines(c.db, await m.receivable(c.db, c.ids, c.day, c.f.tenant_id), ("RENT",))
    await c.need_tenants(i.tenant_id for i, _, _ in found)
    rows = [{**c.p(i.property_id), **c.t(i.tenant_id), "invoice": i.invoice_no, **c.u(x.unit_id), "due": i.due_date, "outstanding": part, "currency": i.currency} for i, x, part in found]
    return Out(["property", "tenant_code", "tenant", "invoice", "unit", "due", "outstanding", "currency"], sorted(rows, key=lambda r: (r["property"], r["tenant_code"], r["due"])), ("outstanding",), notes=[SHARED])


@report(20, "Overdue invoices", "វិក្កយបត្រហួសកំណត់", RENT, INCOME, "as_of property tenant")
async def rpt20(c: Ctx) -> Out:
    found = [(i, x) for i, x in await m.receivable(c.db, c.ids, c.day, c.f.tenant_id) if x > 0 and m.is_overdue(i, c.day)]
    await c.need_tenants(i.tenant_id for i, _ in found)
    rows = [{"overdue_days": m.days_overdue(i, c.day), "invoice": i.invoice_no, "due": i.due_date, **c.p(i.property_id), **c.t(i.tenant_id), "outstanding": x, "currency": i.currency} for i, x in found]
    return Out(["overdue_days", "invoice", "due", "property", "tenant_code", "tenant", "outstanding", "currency"], sorted(rows, key=lambda r: -r["overdue_days"]), ("outstanding",))


async def _income_by(c: Ctx, key: str) -> Dict[Any, Dict[str, Decimal]]:
    out: Dict[Any, Dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for i, x, amount in await m.billed(c.db, c.ids, c.start, c.end):
        out[i.property_id if key == "property" else (i.property_id, x.unit_id)]["invoiced"] += await c.to_base(amount, i.currency, c.end)
    if key == "property":
        for p, x in (await _recognised(c, c.start, c.end, JournalLine.property_id)).items():
            out[p]["recognised"] += x
    else:
        q = select(JournalLine.property_id, JournalLine.unit_id, func.sum(JournalLine.base_credit - JournalLine.base_debit)).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).where(JournalEntry.company_id == c.company.id, JournalEntry.status == "POSTED",
            JournalEntry.entry_date >= c.start, JournalEntry.entry_date <= c.end, JournalLine.account_id.in_(await _rent_accounts(c)), *([JournalLine.property_id.in_(c.ledger)] if c.ledger is not None else []))
        for p, u, x in await _all(c, q.group_by(JournalLine.property_id, JournalLine.unit_id)):
            out[p, u]["recognised"] += Decimal(x or 0)
    return out


@report(21, "Rental income by property", "ចំណូលជួលតាមអចលនទ្រព្យ", RENT, INCOME, "period property", "PDF XLSX")
async def rpt21(c: Ctx) -> Out:
    return Out(["property", "property_name", "invoiced", "recognised"], sorted(({**c.p(p), "invoiced": x["invoiced"], "recognised": x["recognised"]} for p, x in (await _income_by(c, "property")).items()), key=lambda r: r["property"]), ("invoiced", "recognised"), notes=[NO_TAX])


@report(22, "Rental income by unit", "ចំណូលជួលតាមបន្ទប់", RENT, INCOME, "period property", "XLSX CSV")
async def rpt22(c: Ctx) -> Out:
    return Out(["property", "unit", "invoiced", "recognised"], sorted(({**c.p(p), **c.u(u), "invoiced": x["invoiced"], "recognised": x["recognised"]} for (p, u), x in (await _income_by(c, "unit")).items()), key=lambda r: (r["property"], r["unit"])), ("invoiced", "recognised"), notes=[NO_TAX])


@report(23, "Rental income by tenant", "ចំណូលជួលតាមអ្នកជួល", RENT, INCOME, "period property", "XLSX CSV")
async def rpt23(c: Ctx) -> Out:
    out: Dict[Any, Dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for i, _, amount in await m.billed(c.db, c.ids, c.start, c.end):
        out[i.tenant_id, i.currency]["invoiced"] += amount
    for _, i, _, _, part in await m.collected(c.db, c.ids, c.start, c.end):
        out[i.tenant_id, i.currency]["collected"] += part
    for i, x in await m.receivable(c.db, c.ids, min(c.end, date.today())):
        out[i.tenant_id, i.currency]["outstanding"] += x
    await c.need_tenants(t for t, _ in out)
    rows = [{**c.t(t), **{k: x[k] for k in ("invoiced", "collected", "outstanding")}, "currency": cur} for (t, cur), x in out.items()]
    return Out(["tenant_code", "tenant", "invoiced", "collected", "outstanding", "currency"], sorted(rows, key=lambda r: (r["tenant_code"], r["currency"])), ("invoiced", "collected", "outstanding"),
               notes=[("Invoiced and collected are rent of the period; outstanding is everything the tenant owes at its end.", "ចេញវិក្កយបត្រ និងប្រមូលបាន ជាថ្លៃជួលក្នុងរយៈពេល។ នៅជំពាក់ ជាបំណុលទាំងអស់នៅចុងរយៈពេល។")])


@report(24, "Rent adjustment history", "ប្រវត្តិកែប្រែថ្លៃជួល", RENT, INCOME, "period property", "PDF XLSX")
async def rpt24(c: Ctx) -> Out:
    """Changes between schedule versions, and the steps that a schedule contains itself."""
    ags = await _agreements(c, RentalAgreement.status.notin_(("DRAFT", "PENDING_APPROVAL")))
    versions: Dict[Any, List[RentalScheduleVersion]] = defaultdict(list)
    for a, v in await _all(c, select(RentalSchedule.agreement_id, RentalScheduleVersion).join(RentalScheduleVersion, RentalScheduleVersion.schedule_id == RentalSchedule.id).where(RentalSchedule.agreement_id.in_(ags)).order_by(RentalScheduleVersion.version_no)):
        versions[a].append(v)
    lines, rows = await _rents(c, [v.id for vs in versions.values() for v in vs]), []

    def at(v: RentalScheduleVersion, unit: Any, day: date) -> Optional[Decimal]:
        fits = [x.amount for x in lines[v.id] if x.unit_id == unit and x.start_date <= day and (x.end_date or date.max) >= day]
        return fits[-1] if fits else None

    def add(a: RentalAgreement, unit: Any, day: date, old: Any, new: Any, why: str, v: RentalScheduleVersion) -> None:
        if c.start <= day <= c.end and old != new:
            rows.append({"date": day, "agreement": a.agreement_no, **c.p(a.property_id), "unit": c.u(unit)["unit"], **c.t(a.primary_tenant_id), "old": old, "new": new, "change": m.pct((new or ZERO) - old, old) if old else None, "reason": why, "approver": c.users.get(v.approved_by, ""), "currency": a.currency})
    for i, vs in versions.items():
        for before, v in zip([None, *vs], vs):
            for unit in {x.unit_id for x in [*lines[v.id], *(lines[before.id] if before else [])]}:
                start = v.effective_from if before else ags[i].start_date
                if before:
                    add(ags[i], unit, start, at(before, unit, start), at(v, unit, start), v.reason or "", v)
                if v is vs[-1]:
                    steps = sorted({x.start_date for x in lines[v.id] if x.unit_id == unit and x.start_date > start} | {x.end_date + timedelta(days=1) for x in lines[v.id] if x.unit_id == unit and x.end_date and x.end_date >= start and x.kind != "BASE"})
                    for day in steps:
                        new = at(v, unit, day)
                        if new is not None:
                            add(ags[i], unit, day, at(v, unit, day - timedelta(days=1)), new, next((x.description for x in lines[v.id] if x.unit_id == unit and x.start_date == day), ""), v)
    return Out(["date", "agreement", "property", "unit", "tenant", "old", "new", "change", "reason", "approver", "currency"], sorted(rows, key=lambda r: r["date"]))


# =============================================================================== deposits
@report(25, "Deposits held", "ប្រាក់កក់កាន់កាប់", DEPOSITS, ("deposits", "view"), "as_of property tenant", "PDF XLSX")
async def rpt25(c: Ctx) -> Out:
    found = [(d, x) for d, x in await m.deposits(c.db, c.ids, c.day) if c.f.tenant_id in (None, d.tenant_id)]
    ags = await _agreements(c)
    await c.need_tenants(d.tenant_id for d, _ in found)
    rows = [{**c.p(d.property_id), **c.t(d.tenant_id), "agreement": ags[d.agreement_id].agreement_no, "status": d.status, "required": d.required, "balance": x, "currency": d.currency} for d, x in found]
    return Out(["property", "tenant_code", "tenant", "agreement", "status", "required", "balance", "currency"], sorted(rows, key=lambda r: (r["property"], r["tenant_code"], r["currency"])), ("balance",), notes=[WARN_DEPOSIT])


@report(26, "Deposits received", "ប្រាក់កក់បានទទួល", DEPOSITS, ("deposits", "view"), "period property", "XLSX")
async def rpt26(c: Ctx) -> Out:
    ags = await _agreements(c)
    q = (select(DepositTransaction, SecurityDeposit, Payment.payment_no, Payment.method).join(SecurityDeposit, SecurityDeposit.id == DepositTransaction.deposit_id).outerjoin(Payment, Payment.id == DepositTransaction.payment_id)
         .where(SecurityDeposit.property_id.in_(c.ids), or_(DepositTransaction.txn_type.in_(("RECEIPT", "TOP_UP")), DepositTransaction.txn_type == "REVERSAL"), DepositTransaction.txn_date >= c.start, DepositTransaction.txn_date <= c.end).order_by(DepositTransaction.txn_date, DepositTransaction.created_at))
    found = await _all(c, q)
    await c.need_tenants(d.tenant_id for _, d, _, _ in found)
    rows = [{"date": x.txn_date, "event": x.txn_type, **c.p(d.property_id), **c.t(d.tenant_id), "agreement": ags[d.agreement_id].agreement_no, "number": no, "method": how, "amount": x.amount, "currency": d.currency} for x, d, no, how in found]
    return Out(["date", "event", "property", "tenant_code", "tenant", "agreement", "number", "method", "amount", "currency"], rows, ("amount",))


@report(27, "Deposit refunds", "ការសងប្រាក់កក់", DEPOSITS, ("deposits", "view"), "period property status", "PDF XLSX")
async def rpt27(c: Ctx) -> Out:
    found = [r for r in await _one(c, select(Refund).where(Refund.property_id.in_(c.ids), Refund.source == "DEPOSIT")) if c.start <= (r.paid_on or m.local_day(r.created_at)) <= c.end and c.f.status in (None, r.status)]
    who = {a: c.users.get(b, "") for a, b in await _all(c, select(ApprovalRequest.entity_id, ApprovalRequest.decided_by).where(ApprovalRequest.request_type == "REFUND", ApprovalRequest.status == "APPROVED"))}
    await c.need_tenants(r.tenant_id for r in found)
    rows = [{"date": r.paid_on or m.local_day(r.created_at), "number": r.refund_no, **c.p(r.property_id), **c.t(r.tenant_id), "status": r.status, "approver": who.get(str(r.id), ""), "method": r.method, "reference": r.reference, "amount": r.amount, "currency": r.currency} for r in found]
    return Out(["date", "number", "property", "tenant_code", "tenant", "status", "approver", "method", "reference", "amount", "currency"], sorted(rows, key=lambda r: r["date"]), ("amount",))


@report(28, "Deposit deductions", "ការកាត់ប្រាក់កក់", DEPOSITS, ("deposits", "view"), "period property", "PDF XLSX")
async def rpt28(c: Ctx) -> Out:
    words = {"UNPAID_INVOICE": ("Unpaid invoice", "វិក្កយបត្រមិនទាន់បង់"), "DAMAGE": ("Damage", "ការខូចខាត"), "CLEANING": ("Cleaning", "សម្អាត"), "TERMINATION_FEE": ("Termination fee", "ថ្លៃបញ្ចប់មុនកំណត់"), "OTHER": ("Other", "ផ្សេងៗ")}
    q = select(DepositDeduction, SecurityDeposit, ApprovalRequest.decided_by).join(SecurityDeposit, SecurityDeposit.id == DepositDeduction.deposit_id).outerjoin(ApprovalRequest, ApprovalRequest.id == DepositDeduction.approval_request_id).where(SecurityDeposit.property_id.in_(c.ids))
    found = [x for x in await _all(c, q) if c.start <= m.local_day(x[0].created_at) <= c.end]
    await c.need_tenants(d.tenant_id for _, d, _ in found)
    rows = [{"category": words.get(x.category, (x.category, x.category)), "date": m.local_day(x.created_at), **c.p(d.property_id), **c.t(d.tenant_id), "proposed": x.proposed_amount, "approved": x.approved_amount, "applied": x.applied_amount, "currency": d.currency, "status": x.status,
             "evidence": x.evidence or ("Inspection" if x.inspection_id else x.reason), "approver": c.users.get(who, "")} for x, d, who in found]
    return Out(["category", "date", "property", "tenant_code", "tenant", "proposed", "approved", "applied", "currency", "status", "evidence", "approver"], sorted(rows, key=lambda r: (r["category"][0], r["date"])), ("proposed", "approved", "applied"))


@report(29, "Outstanding deposit settlements", "ប្រាក់កក់មិនទាន់ទូទាត់", DEPOSITS, ("deposits", "view"), "property days", "PDF XLSX")
async def rpt29(c: Ctx) -> Out:
    ags, today = await _agreements(c, RentalAgreement.status.in_(("TERMINATED", "EXPIRED", "RENEWED"))), date.today()
    left = {a: d for a, d in await _all(c, select(MoveOut.agreement_id, func.max(MoveOut.moved_out_on)).group_by(MoveOut.agreement_id))}
    found = [d for d in await _one(c, select(SecurityDeposit).where(SecurityDeposit.agreement_id.in_(ags), SecurityDeposit.balance > 0))]
    await c.need_tenants(d.tenant_id for d in found)
    rows = []
    for d in found:
        a = ags[d.agreement_id]
        ended = left.get(a.id) or a.end_date or today
        if (today - ended).days >= (c.f.days or 0):
            rows.append({"days": (today - ended).days, "end": ended, **c.p(d.property_id), **c.t(d.tenant_id), "agreement": a.agreement_no, "status": d.status, "balance": d.balance, "currency": d.currency})
    return Out(["days", "end", "property", "tenant_code", "tenant", "agreement", "status", "balance", "currency"], sorted(rows, key=lambda r: -r["days"]), ("balance",))


# =============================================================================== utilities
async def _readings(c: Ctx) -> List[Any]:
    q = (select(MeterReading, UtilityMeter, UtilityType).join(UtilityMeter, UtilityMeter.id == MeterReading.meter_id).join(UtilityType, UtilityType.id == UtilityMeter.utility_type_id)
         .where(MeterReading.property_id.in_(c.ids), MeterReading.reading_date >= c.start, MeterReading.reading_date <= c.end))
    if c.f.utility_id:
        q = q.where(UtilityType.id == c.f.utility_id)
    return await _all(c, q.order_by(UtilityMeter.meter_no, MeterReading.reading_date, MeterReading.version_no))


@report(30, "Meter readings", "លេខកុងទ័រ", UTILITIES, ("utilities", "view"), "period property utility", "XLSX CSV")
async def rpt30(c: Ctx) -> Out:
    rows = [{"meter": x.meter_no, **c.p(r.property_id), "unit": c.u(r.unit_id)["unit"] or x.area, "utility": both(t), "date": r.reading_date, "previous": r.previous_value, "current": r.value, "consumption": r.consumption, "measure": t.unit_of_measure, "event": r.kind, "status": r.status, "flags": ", ".join(r.flags or []), "reason": r.reason}
            for r, x, t in await _readings(c)]
    return Out(["meter", "property", "unit", "utility", "date", "previous", "current", "consumption", "measure", "event", "status", "flags", "reason"], rows)


@report(31, "Utility consumption", "បរិមាណប្រើប្រាស់", UTILITIES, ("utilities", "view"), "period property utility", "PDF XLSX")
async def rpt31(c: Ctx) -> Out:
    out: Dict[Any, Decimal] = defaultdict(lambda: ZERO)
    for r, x, t in await _readings(c):
        if r.status == "VALID":
            out[c.p(r.property_id)["property"], c.u(r.unit_id)["unit"] or x.area or "", both(t), t.unit_of_measure] += r.consumption
    return Out(["property", "unit", "utility", "consumption", "measure"], [{"property": p, "unit": u, "utility": t, "consumption": x, "measure": w} for (p, u, t, w), x in sorted(out.items())])


UTILITY = ("UTILITY",)


@report(32, "Utility charges", "ថ្លៃសេវាប្រើប្រាស់", UTILITIES, ("utilities", "view"), "period property", "PDF XLSX")
async def rpt32(c: Ctx) -> Out:
    out: Dict[Any, List[Decimal]] = defaultdict(list)
    for i, x, amount in await m.billed(c.db, c.ids, c.start, c.end, UTILITY):
        out[CHARGES[x.charge_code][:2], c.p(i.property_id)["property"], i.currency].append(amount)
    return Out(["utility", "property", "count", "invoiced", "currency"], [{"utility": k, "property": p, "count": len(x), "invoiced": sum(x, ZERO), "currency": cur} for (k, p, cur), x in sorted(out.items())], ("count", "invoiced"), notes=[NO_TAX])


@report(33, "Utility collection status", "ស្ថានភាពប្រមូលថ្លៃសេវា", UTILITIES, ("utilities", "view"), "period property", "PDF XLSX")
async def rpt33(c: Ctx) -> Out:
    out: Dict[Any, Dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for i, _, amount in await m.billed(c.db, c.ids, c.start, c.end, UTILITY):
        out[c.p(i.property_id)["property"], i.currency]["invoiced"] += amount
    for _, i, _, _, part in await m.collected(c.db, c.ids, c.start, c.end, UTILITY, ("PAYMENT", "CREDIT", "ADVANCE", "DEPOSIT")):
        out[c.p(i.property_id)["property"], i.currency]["collected"] += part
    for i, _, part in await m.receivable_lines(c.db, await m.receivable(c.db, c.ids, min(c.end, date.today())), UTILITY):
        out[c.p(i.property_id)["property"], i.currency]["outstanding"] += part
    return Out(["property", "invoiced", "collected", "outstanding", "currency"], [{"property": p, **{k: x[k] for k in ("invoiced", "collected", "outstanding")}, "currency": cur} for (p, cur), x in sorted(out.items())], ("invoiced", "collected", "outstanding"), notes=[SHARED,
               ("Outstanding is everything still open at the end of the period, also from earlier months.", "នៅជំពាក់ រាប់បញ្ចូលខែមុនៗដែលមិនទាន់បង់នៅចុងរយៈពេល។")])


@report(34, "Shared utility allocation", "ការបែងចែកចំណាយរួម", UTILITIES, ("utilities", "view"), "period property utility", "PDF XLSX")
async def rpt34(c: Ctx) -> Out:
    q = (select(SharedCostPool, SharedCostAllocation).join(SharedCostAllocation, SharedCostAllocation.pool_id == SharedCostPool.id).where(SharedCostPool.property_id.in_(c.ids), SharedCostPool.status == "APPROVED", SharedCostPool.period_start >= c.start, SharedCostPool.period_start <= c.end))
    if c.f.utility_id:
        q = q.where(SharedCostPool.utility_type_id == c.f.utility_id)
    ags = await _agreements(c)
    rows = [{"date": p.period_start, **c.p(p.property_id), "pool": f"{p.description} ({p.amount:,.2f})", "basis": p.basis, **c.u(x.unit_id), "agreement": ags[x.agreement_id].agreement_no if x.agreement_id in ags else "", "weight": x.weight, "share": x.amount, "currency": p.currency} for p, x in await _all(c, q.order_by(SharedCostPool.period_start, SharedCostPool.id))]
    return Out(["date", "property", "pool", "basis", "unit", "agreement", "weight", "share", "currency"], rows, ("share",), notes=[("A share without an agreement is borne by the landlord.", "ចំណែកគ្មានកិច្ចសន្យា ជាបន្ទុករបស់ម្ចាស់។")])


# =============================================================================== expenses
@report(35, "Operating expenses", "ចំណាយប្រតិបត្តិការ", EXPENSES, ("expenses", "view"), "period property category")
async def rpt35(c: Ctx) -> Out:
    vendors = {a: b for a, b in await _all(c, select(Vendor.id, Vendor.name))}
    rows = [{"date": e.expense_date, "number": e.expense_no, **c.p(x.property_id), **c.u(x.unit_id), "category": both(k), "vendor": vendors.get(e.vendor_id, ""), "description": e.description, "amount": x.amount, "currency": e.currency}
            for e, x, k in await m.incurred(c.db, c.ids, c.start, c.end) if not k.is_capital and c.f.category_id in (None, k.id)]
    return Out(["date", "number", "property", "unit", "category", "vendor", "description", "amount", "currency"], sorted(rows, key=lambda r: (r["property"], r["category"][0], r["date"])), ("amount",), notes=[("By the day the cost arose, tax included, paid or not.", "តាមថ្ងៃកើតចំណាយ រួមទាំងពន្ធ ទោះបង់ហើយ ឬនៅ។")])


@report(36, "Maintenance expenses", "ចំណាយជួសជុល", EXPENSES, ("expenses", "view"), "period property", "PDF XLSX")
async def rpt36(c: Ctx) -> Out:
    who: Dict[Any, set] = defaultdict(set)
    for r, name in await _all(c, select(WorkOrder.request_id, Contractor.name).join(Contractor, Contractor.id == WorkOrder.contractor_id).where(WorkOrder.property_id.in_(c.ids), WorkOrder.status != "CANCELLED")):
        who[r].add(name)
    numbers = {a: b for a, b in await _all(c, select(MaintenanceRequest.id, MaintenanceRequest.request_no).where(MaintenanceRequest.property_id.in_(c.ids)))}
    vendors = {a: b for a, b in await _all(c, select(Vendor.id, Vendor.name))}
    rows = [{**c.p(x.property_id), "contractor": ", ".join(sorted(who[e.maintenance_request_id])) or vendors.get(e.vendor_id, ""), "date": e.expense_date, "number": e.expense_no, "record": numbers.get(e.maintenance_request_id, ""), **c.u(x.unit_id), "description": e.description, "amount": x.amount, "currency": e.currency}
            for e, x, k in await m.incurred(c.db, c.ids, c.start, c.end) if k.mapping_key == "EXPENSE:REPAIR"]
    return Out(["property", "contractor", "date", "number", "record", "unit", "description", "amount", "currency"], sorted(rows, key=lambda r: (r["property"], r["contractor"], r["date"])), ("amount",))


async def _expense_sums(c: Ctx, key: Any) -> Dict[Any, Dict[str, Decimal]]:
    out: Dict[Any, Dict[str, Decimal]] = defaultdict(lambda: {"operating": ZERO, "capital": ZERO})
    for e, x, k in await m.incurred(c.db, c.ids, c.start, c.end):
        out[key(e, x, k), e.currency]["capital" if k.is_capital else "operating"] += x.amount
    return out


@report(37, "Expenses by property", "ចំណាយតាមអចលនទ្រព្យ", EXPENSES, ("expenses", "view"), "period property", "PDF XLSX")
async def rpt37(c: Ctx) -> Out:
    rows = [{**c.p(p), **x, "total": x["operating"] + x["capital"], "currency": cur} for (p, cur), x in (await _expense_sums(c, lambda e, x, k: x.property_id)).items()]
    return Out(["property", "property_name", "operating", "capital", "total", "currency"], sorted(rows, key=lambda r: (r["property"], r["currency"])), ("operating", "capital", "total"))


@report(38, "Expenses by category", "ចំណាយតាមប្រភេទ", EXPENSES, ("expenses", "view"), "period property", "PDF XLSX")
async def rpt38(c: Ctx) -> Out:
    rows = [{"category": k, **x, "total": x["operating"] + x["capital"], "currency": cur} for (k, cur), x in (await _expense_sums(c, lambda e, x, k: both(k))).items()]
    return Out(["category", "operating", "capital", "total", "currency"], sorted(rows, key=lambda r: (r["category"][0], r["currency"])), ("operating", "capital", "total"))


@report(39, "Budget versus actual", "ថវិកាធៀបនឹងជាក់ស្តែង", EXPENSES, MANAGEMENT, "year period property", "PDF XLSX")
async def rpt39(c: Ctx) -> Out:
    """The months of the year up to the end of the period; without dates: the whole year."""
    given = c.f.date_from or c.f.date_to
    c.start, c.end = (max(c.start, date(c.year, 1, 1)), min(c.end, date(c.year, 12, 31))) if given else (date(c.year, 1, 1), date(c.year, 12, 31))
    cats = {x.id: x for x in await _one(c, select(ExpenseCategory))}
    out: Dict[Any, Dict[str, Decimal]] = defaultdict(lambda: {"budget": ZERO, "actual": ZERO})
    for b in await _one(c, select(PropertyBudget).where(PropertyBudget.property_id.in_(c.ids), PropertyBudget.year == c.year)):
        out[b.property_id, b.category_id, b.currency]["budget"] += sum((Decimal(x) for n, x in enumerate(b.months, 1) if c.start.month <= n <= c.end.month), ZERO)
    for e, x, k in await m.incurred(c.db, c.ids, c.start, c.end):
        out[x.property_id, k.id, e.currency]["actual"] += x.amount
    rows = [{**c.p(p), "category": both(cats[k]), **x, "variance": x["actual"] - x["budget"], "variance_pct": m.pct(x["actual"] - x["budget"], x["budget"]), "currency": cur} for (p, k, cur), x in out.items()]
    return Out(["property", "category", "budget", "actual", "variance", "variance_pct", "currency"], sorted(rows, key=lambda r: (r["property"], r["category"][0])), ("budget", "actual", "variance"), notes=[("A positive variance is spending above the budget.", "គម្លាតវិជ្ជមាន មានន័យថាចំណាយលើសថវិកា។")])


# =============================================================================== financial reports
BUCKETS = ("not_due", "b30", "b60", "b90", "b91")


@report(40, "Accounts receivable aging", "វិភាគអាយុបំណុល", FINANCE, MANAGEMENT, "as_of property", financial=True)
async def rpt40(c: Ctx) -> Out:
    out: Dict[Any, Dict[str, Decimal]] = defaultdict(lambda: {k: ZERO for k in (*BUCKETS, "credits")})
    for i, x in await m.receivable(c.db, c.ids, c.day):
        out[i.tenant_id, i.currency][m.bucket(i, c.day)] += x
    if c.day >= date.today():
        for t, cur, x in await _all(c, select(TenantCredit.tenant_id, TenantCredit.currency, func.sum(TenantCredit.remaining)).where(TenantCredit.property_id.in_(c.ids), TenantCredit.remaining > 0).group_by(TenantCredit.tenant_id, TenantCredit.currency)):
            out[t, cur]["credits"] += Decimal(x)
    await c.need_tenants(t for t, _ in out)
    rows = [{**c.t(t), **x, "total": sum((x[k] for k in BUCKETS), ZERO), "currency": cur} for (t, cur), x in out.items()]
    return Out(["tenant_code", "tenant", *BUCKETS, "total", "credits", "currency"], sorted(rows, key=lambda r: (r["tenant_code"], r["currency"])), (*BUCKETS, "total", "credits"),
               notes=[("Days after the due date. The total is the balance of the receivables account; credits of tenants are shown beside it, not deducted, and only for today.", "ចំនួនថ្ងៃក្រោយថ្ងៃកំណត់។ សរុបស្មើនឹងគណនីត្រូវទទួល។ ឥណទានអ្នកជួលបង្ហាញដាច់ដោយឡែក។")])


@report(41, "Cash and bank summary", "សង្ខេបសាច់ប្រាក់ និងធនាគារ", FINANCE, MANAGEMENT, "period", "PDF XLSX", financial=True, whole=True)
async def rpt41(c: Ctx) -> Out:
    cash = await st.cash_accounts(c.db, c.company.id)
    before = {b.account.id: b.net for b in await st.balances(c.db, c.company.id, None, c.start - timedelta(days=1), c.ledger)}
    moved = {b.account.id: b for b in await st.balances(c.db, c.company.id, c.start, c.end, c.ledger)}
    rows = []
    for i, a in (await st.accounts_of(c.db, c.company.id)).items():
        if i in cash:
            o, x = before.get(i, ZERO), moved.get(i)
            d, k = (x.debit, x.credit) if x else (ZERO, ZERO)
            rows.append({"account": a.code, "account_name": both(a), "opening": o, "receipts": d, "payments": k, "closing": o + d - k})
    return Out(["account", "account_name", "opening", "receipts", "payments", "closing"], rows, ("opening", "receipts", "payments", "closing"))


@report(42, "General ledger", "សៀវភៅធំ", FINANCE, MANAGEMENT, "period account property", "XLSX CSV", financial=True, whole=True)
async def rpt42(c: Ctx) -> Out:
    accounts = await st.accounts_of(c.db, c.company.id)
    balance = {b.account.id: b.net for b in await st.balances(c.db, c.company.id, None, c.start - timedelta(days=1), c.ledger)}
    where = [JournalEntry.company_id == c.company.id, JournalEntry.status == "POSTED", JournalEntry.entry_date >= c.start, JournalEntry.entry_date <= c.end]
    if c.ledger is not None:
        where.append(JournalLine.property_id.in_(c.ledger))
    if c.f.account_id:
        where.append(JournalLine.account_id == c.f.account_id)
        balance = {k: v for k, v in balance.items() if k == c.f.account_id}
    lines: Dict[Any, List[Any]] = defaultdict(list)
    for x, e in await _all(c, select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).where(*where).order_by(JournalEntry.entry_date, JournalEntry.entry_no, JournalLine.line_no)):
        lines[x.account_id].append((x, e))
    rows = []
    for i, a in accounts.items():
        run = balance.get(i, ZERO)
        if not run and i not in lines:
            continue
        rows.append({"_": "head", "account": a.code, "date": c.start, "description": f"{a.name_en}: opening balance", "balance": run})
        for x, e in lines[i]:
            run += x.base_debit - x.base_credit
            rows.append({"account": a.code, "date": e.entry_date, "journal": e.entry_no, "description": e.description, "property": c.p(x.property_id)["property"], "debit": x.base_debit, "credit": x.base_credit, "balance": run})
    return Out(["account", "date", "journal", "description", "property", "debit", "credit", "balance"], rows, ("debit", "credit"))


@report(43, "Trial balance", "តារាងតុល្យភាព", FINANCE, MANAGEMENT, "as_of property", "PDF XLSX", financial=True, whole=True)
async def rpt43(c: Ctx) -> Out:
    rows = [{"account": b.account.code, "account_name": both(b.account), "debit": b.net if b.net > 0 else None, "credit": -b.net if b.net < 0 else None} for b in await st.balances(c.db, c.company.id, None, c.day, c.ledger) if b.net]
    return Out(["account", "account_name", "debit", "credit"], rows, ("debit", "credit"))


def _group(title: Bi, rows: List[Tuple[Any, Decimal]], total: Bi) -> List[Dict[str, Any]]:
    return [{"_": "head", "account_name": title}, *({"account": a.code, "account_name": both(a), "amount": x} for a, x in rows if x), {"_": "sum", "account_name": total, "amount": sum((x for _, x in rows), ZERO)}]


@report(44, "Profit and loss", "ចំណេញ និងខាត", FINANCE, MANAGEMENT, "period property", "PDF XLSX", financial=True)
async def rpt44(c: Ctx) -> Out:
    p = await st.profit_and_loss(c.db, c.company.id, c.start, c.end, c.ledger)
    part = lambda kind: [(b.account, b.natural) for b in p["rows"] if b.account.account_type == kind]  # noqa: E731
    rows = _group(("Revenue", "ចំណូល"), part("REVENUE"), ("Total revenue", "ចំណូលសរុប")) + _group(("Expenses", "ចំណាយ"), part("EXPENSE"), ("Total expenses", "ចំណាយសរុប"))
    return Out(["account", "account_name", "amount"], [*rows, {"_": "sum", "account_name": ("Net result", "លទ្ធផលសុទ្ធ"), "amount": p["net"]}], notes=[WARN_DEPOSIT])


@report(45, "Balance sheet", "តារាងតុល្យការ", FINANCE, MANAGEMENT, "as_of", "PDF XLSX", financial=True, whole=True)
async def rpt45(c: Ctx) -> Out:
    b = await st.balance_sheet(c.db, c.company.id, c.day, c.ledger)
    part = lambda kind: [(x.account, x.natural) for x in b["rows"] if x.account.account_type == kind]  # noqa: E731
    rows = _group(("Assets", "ទ្រព្យសកម្ម"), part("ASSET"), ("Total assets", "ទ្រព្យសកម្មសរុប")) + _group(("Liabilities", "បំណុល"), part("LIABILITY"), ("Total liabilities", "បំណុលសរុប"))
    equity = _group(("Equity", "មូលធន"), part("EQUITY"), ("Total equity", "មូលធនសរុប"))
    equity[-1:] = [{"account_name": ("Result to date", "លទ្ធផលមកដល់ពេលនេះ"), "amount": b["result"]}, {"_": "sum", "account_name": ("Total equity", "មូលធនសរុប"), "amount": b["equity"]}]
    return Out(["account", "account_name", "amount"], [*rows, *equity, {"_": "sum", "account_name": ("Liabilities and equity", "បំណុល និងមូលធន"), "amount": b["liabilities"] + b["equity"]}], notes=[WARN_DEPOSIT])


@report(46, "Cash flow statement", "លំហូរសាច់ប្រាក់", FINANCE, MANAGEMENT, "period", "PDF XLSX", financial=True, whole=True)
async def rpt46(c: Ctx) -> Out:
    f = await st.cash_flow(c.db, c.company.id, c.start, c.end, c.ledger)
    names = {"OPERATING": (("Operating activities", "សកម្មភាពប្រតិបត្តិការ"), ("Cash from operating activities", "សាច់ប្រាក់ពីប្រតិបត្តិការ")), "INVESTING": (("Investing activities", "សកម្មភាពវិនិយោគ"), ("Cash from investing activities", "សាច់ប្រាក់ពីវិនិយោគ")),
             "FINANCING": (("Financing activities", "សកម្មភាពហិរញ្ញប្បទាន"), ("Cash from financing activities", "សាច់ប្រាក់ពីហិរញ្ញប្បទាន"))}
    rows: List[Dict[str, Any]] = []
    for k, (title, total) in names.items():
        g = _group(title, f["parts"][k], total)
        if k == "OPERATING":
            g.insert(1, {"account_name": ("Net result", "លទ្ធផលសុទ្ធ"), "amount": f["net"]})
            g[-1]["amount"] += f["net"]
        rows += g
    rows += [{"_": "sum", "account_name": ("Change in cash and bank", "ការប្រែប្រួលសាច់ប្រាក់ និងធនាគារ"), "amount": f["change"]}, {"account_name": ("Opening cash and bank", "សាច់ប្រាក់ និងធនាគារដើមគ្រា"), "amount": f["opening"]}, {"_": "sum", "account_name": ("Closing cash and bank", "សាច់ប្រាក់ និងធនាគារចុងគ្រា"), "amount": f["closing"]}]
    return Out(["account", "account_name", "amount"], rows, notes=[("Indirect method.", "វិធីប្រយោល។")])


@report(47, "Daily collection reconciliation", "ផ្ទៀងផ្ទាត់ការប្រមូលប្រចាំថ្ងៃ", FINANCE, ("payments", "view"), "period property", "PDF XLSX", period="day")
async def rpt47(c: Ctx) -> Out:
    """Cash by session with the count; everything that did not pass a cash drawer by method."""
    branches = {p.branch_id for p in c.properties.values()}
    rows: List[Dict[str, Any]] = []
    sessions = [s for s in await _one(c, select(CashierSession).where(CashierSession.branch_id.in_(branches)).order_by(CashierSession.opened_at)) if c.start <= m.local_day(s.opened_at) <= c.end]
    ids = [s.id for s in sessions]
    took = {(a, b): Decimal(x) for a, b, x in await _all(c, select(Payment.cashier_session_id, Payment.tendered_currency, func.sum(Payment.tendered_amount)).where(Payment.cashier_session_id.in_(ids), Payment.status != "REVERSED").group_by(Payment.cashier_session_id, Payment.tendered_currency))}
    gave: Dict[Any, Decimal] = defaultdict(lambda: ZERO)
    for model, col, extra in ((Refund, Refund.cashier_session_id, []), (ExpensePayment, ExpensePayment.session_id, [ExpensePayment.reversed.is_(False)])):
        for a, b, x in await _all(c, select(col, model.currency, func.sum(model.amount)).where(col.in_(ids), *extra).group_by(col, model.currency)):
            gave[a, b] += Decimal(x)
    for s in sessions:
        for cur in sorted({*s.opening_float, *(b for a, b in [*took, *gave] if a == s.id), *(s.counted or {})}):
            f, r, g = Decimal(s.opening_float.get(cur) or 0), took.get((s.id, cur), ZERO), gave.get((s.id, cur), ZERO)
            n = Decimal(s.counted[cur]) if s.counted and cur in s.counted else None
            rows.append({"date": m.local_day(s.opened_at), "branch": c.branches[s.branch_id].code, "cashier": c.users.get(s.cashier_id, ""), "number": s.session_no, "method": "CASH", "float": f, "receipts": r, "refunds": g, "expected": f + r - g, "counted": n, "variance": n - (f + r - g) if n is not None else None, "status": s.status, "reviewer": c.users.get(s.reviewed_by, ""), "currency": cur})
    q = (select(Payment.payment_date, Payment.method, Payment.tendered_currency, func.sum(Payment.tendered_amount)).where(Payment.property_id.in_(c.ids), Payment.method != "CASH", Payment.status == "COMPLETED", Payment.payment_date >= c.start, Payment.payment_date <= c.end)
         .group_by(Payment.payment_date, Payment.method, Payment.tendered_currency))
    rows += [{"date": d, "method": k, "receipts": Decimal(x), "expected": Decimal(x), "currency": cur} for d, k, cur, x in await _all(c, q)]
    rows.sort(key=lambda r: (r["date"], r["method"] != "CASH", r.get("cashier") or ""))
    return Out(["date", "branch", "cashier", "number", "method", "float", "receipts", "refunds", "expected", "counted", "variance", "status", "reviewer", "currency"], rows, ("receipts", "refunds", "variance"),
               notes=[("Money by bank, card or e-payment is compared with the bank statement in the bank reconciliation.", "ប្រាក់តាមធនាគារ កាត ឬអេឡិចត្រូនិក ត្រូវផ្ទៀងផ្ទាត់ជាមួយរបាយការណ៍ធនាគារ។")])


CONTROLS: Dict[str, Bi] = {"ABOVE_LIMIT": ("Approval above a role limit", "ការអនុម័តលើសដែនកំណត់"), "SELF": ("Approved by the requester", "អនុម័តដោយអ្នកស្នើ"), "REVERSAL": ("Payment or journal reversed", "ការទូទាត់ ឬទិន្នានុប្បវត្តិបញ្ច្រាស"), "CANCELLED": ("Invoice or expense cancelled", "វិក្កយបត្រ ឬចំណាយលុបចោល"),
                           "CREDIT": ("Credit note", "លិខិតឥណទាន"), "WRITE_OFF": ("Write-off", "លុបបំណុល"), "BELOW_PRICE": ("Rent below the base price", "ថ្លៃជួលទាបជាងតម្លៃគោល"), "GAP": ("Missing document number", "លេខឯកសារបាត់"), "REOPENED": ("Period reopened", "បើករយៈពេលឡើងវិញ")}


@report(48, "Control exceptions", "ករណីលើកលែងត្រួតពិនិត្យ", FINANCE, "control", "period", "PDF XLSX", whole=True)
async def rpt48(c: Ctx) -> Out:
    rows: List[Dict[str, Any]] = []

    def add(kind: str, day: date, record: Any, text: Any, user: Any, amount: Any = None, cur: Optional[str] = None) -> None:
        if c.start <= day <= c.end:
            rows.append({"control": CONTROLS[kind], "date": day, "record": record or "", "description": text or "", "user": c.users.get(user, ""), "amount": amount, "currency": cur or ""})
    limits = {k: x for k, x in await _all(c, select(ApprovalLimit.limit_type, ApprovalLimit.amount).join(Role, Role.id == ApprovalLimit.role_id).where(Role.code == "PROPMGR"))}
    for r, h in await _all(c, select(ApprovalRequest, ApprovalHistory).join(ApprovalHistory, ApprovalHistory.request_id == ApprovalRequest.id).where(ApprovalHistory.action == "APPROVED")):
        day = m.local_day(h.created_at)
        if h.self_approved:
            add("SELF", day, r.request_type, r.title, h.user_id, r.amount, "USD" if r.amount else None)
        low = limits.get(r.limit_type)
        if r.amount is not None and low is not None and r.amount > low:
            add("ABOVE_LIMIT", day, r.request_type, f"{r.title} (limit of the property manager: {low:,.2f})", h.user_id, r.amount, "USD")
    for a in await _one(c, select(AuditLog).where(AuditLog.action.in_(("payment.reversed", "expense.payment_reversed", "invoice.cancelled", "expense.cancelled", "period.reopened")))):
        new = a.new_values or {}
        kind = "REOPENED" if a.action.startswith("period") else "CANCELLED" if a.action.endswith("cancelled") else "REVERSAL"
        add(kind, m.local_day(a.created_at), next((new[k] for k in ("payment_no", "invoice_no", "expense_no", "period") if new.get(k)), a.entity_id), a.reason, a.user_id)
    for e in await _one(c, select(JournalEntry).where(JournalEntry.company_id == c.company.id, JournalEntry.kind == "MANUAL", JournalEntry.status == "POSTED", JournalEntry.reversal_of_id.is_not(None))):
        add("REVERSAL", e.entry_date, e.entry_no, e.description, e.posted_by)
    for n in await _one(c, select(CreditNote).where(CreditNote.company_id == c.company.id, CreditNote.status == "ISSUED")):
        add("WRITE_OFF" if n.kind == "WRITE_OFF" else "CREDIT", n.issue_date, n.credit_note_no, n.reason, n.created_by, n.total, n.currency)
    q = (select(RentalAgreement, ScheduleChargeLine, AgreementVersion.approved_by).join(RentalSchedule, RentalSchedule.agreement_id == RentalAgreement.id).join(RentalScheduleVersion, RentalScheduleVersion.schedule_id == RentalSchedule.id).join(ScheduleChargeLine, ScheduleChargeLine.schedule_version_id == RentalScheduleVersion.id)
         .outerjoin(AgreementVersion, AgreementVersion.id == RentalAgreement.current_version_id).where(RentalAgreement.property_id.in_(c.ids), RentalAgreement.approved_at.is_not(None), RentalScheduleVersion.version_no == 1, ScheduleChargeLine.charge_code == "RENT", ScheduleChargeLine.kind == "BASE", ScheduleChargeLine.frequency == "MONTHLY"))
    for a, x, who in await _all(c, q):
        u = c.units.get(x.unit_id)
        if u and u.currency == a.currency and u.price_period == "MONTHLY" and x.amount < u.base_price:
            add("BELOW_PRICE", m.local_day(a.approved_at), a.agreement_no, f"{u.code}: {x.amount:,.2f} instead of {u.base_price:,.2f}", who, x.amount, a.currency)
    for column, model in ((Invoice.invoice_no, Invoice), (CreditNote.credit_note_no, CreditNote), (Receipt.receipt_no, Receipt), (JournalEntry.entry_no, JournalEntry)):
        have: Dict[str, List[int]] = defaultdict(list)
        for no in await _one(c, select(column).where(model.company_id == c.company.id, column.is_not(None))):
            if x := re.fullmatch(r"(.*?)(\d+)", no):
                have[x.group(1)].append(int(x.group(2)))
        for prefix, numbers in have.items():
            for n in sorted(set(range(1, max(numbers))) - set(numbers))[:50]:
                rows.append({"control": CONTROLS["GAP"], "date": None, "record": f"{prefix}{n}", "description": "This number is not used", "user": "", "currency": ""})
    counts: Dict[Bi, int] = defaultdict(int)
    for r in rows:
        counts[r["control"]] += 1
    text = [", ".join(f"{CONTROLS[k][n]}: {counts.get(CONTROLS[k], 0)}" for k in CONTROLS) for n in (0, 1)]
    rows.sort(key=lambda r: (r["control"][0], r["date"] or date.min))
    return Out(["control", "date", "record", "description", "user", "amount", "currency"], rows, notes=[(text[0], text[1])])
