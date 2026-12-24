"""The end of a tenancy: renewal, notice, termination, expiry, move-out, final bill, closure (SRS 6.6 REN, 6.13, WF-13..15)."""
import json
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, unprocessable
from app.models.agreement import BLOCKING, AgreementTenant, AgreementUnit, AgreementVersion, RentalAgreement
from app.models.auth import ApprovalRequest
from app.models.billing import OPEN_INVOICE, AdvanceRent, Invoice, InvoiceLine, SecurityDeposit
from app.models.inspection import Inspection, KeyHandover
from app.models.lease_end import AgreementClosure, MoveOut, MoveOutWaiver, RenewalOffer, TerminationRequest
from app.models.property import Property
from app.models.tenant import Tenant
from app.models.unit import RentableUnit
from app.models.utility import UtilityMeter
from app.services import agreement_service as ag
from app.services import billing_service as bs
from app.services import deposit_service as ds
from app.services import unit_service as us
from app.services import utility_service as uts
from app.services.approval_service import on_decision
from app.services.common import audit, json_safe

ZERO = Decimal("0")
DAY = timedelta(days=1)
OVER = ("TERMINATED", "EXPIRED", "RENEWED")


async def lock(db: AsyncSession, agreement_id: Any) -> RentalAgreement:
    return (await db.execute(select(RentalAgreement).where(RentalAgreement.id == uuid.UUID(str(agreement_id))).with_for_update().execution_options(populate_existing=True))).scalar_one()


async def approved_end(db: AsyncSession, agreement_id: uuid.UUID) -> Optional[TerminationRequest]:
    return (await db.execute(select(TerminationRequest).where(TerminationRequest.agreement_id == agreement_id, TerminationRequest.status == "APPROVED"))).scalar_one_or_none()


async def next_term(db: AsyncSession, agreement_id: uuid.UUID) -> Optional[RentalAgreement]:
    """The renewal of this agreement, while it is alive."""
    return (await db.execute(select(RentalAgreement).join(RenewalOffer, RenewalOffer.new_agreement_id == RentalAgreement.id).where(RenewalOffer.agreement_id == agreement_id, RentalAgreement.status != "CANCELLED").limit(1))).scalar_one_or_none()


async def _new_draft(db: AsyncSession, cu: Any, old: RentalAgreement, fields: Dict[str, Any], family: Optional[uuid.UUID], term_no: int) -> RentalAgreement:
    """A new agreement with the parties of the old one."""
    aid = uuid.uuid4()
    a = RentalAgreement(id=aid, family_id=family or aid, term_no=term_no, company_id=old.company_id, property_id=old.property_id, agreement_type=fields["agreement_type"], currency=old.currency, primary_tenant_id=old.primary_tenant_id,
                        start_date=fields["start_date"], end_date=fields["end_date"], status="DRAFT", row_version=1, created_by=cu.id)
    db.add(a)
    await db.flush()
    version = AgreementVersion(id=uuid.uuid4(), agreement_id=a.id, version_no=1, effective_from=fields["start_date"], version_status="DRAFT", created_by=cu.id, **fields)
    db.add(version)
    a.current_version_id = version.id
    await db.flush()
    await ag.set_unit_rows(db, a, fields, False, cu.id)
    for t in (await db.execute(select(AgreementTenant).where(AgreementTenant.agreement_id == old.id))).scalars().all():
        db.add(AgreementTenant(agreement_id=a.id, tenant_id=t.tenant_id, role=t.role, responsibilities=t.responsibilities, created_by=cu.id))
    await db.flush()
    return a


async def draft_transfer(db: AsyncSession, cu: Any, old: RentalAgreement, from_unit: uuid.UUID, to_unit: uuid.UUID, day: date, rent: Decimal) -> RentalAgreement:
    before = ag.fields_of(await ag.version_of(db, old))
    v = {**before, "start_date": day, "advance_rent": ZERO, "units": [{"unit_id": to_unit}], "escalations": [], "promotions": [], "rent_free": [],
         "charges": [{"unit_id": to_unit, "charge_code": c["charge_code"], "amount": rent if c["charge_code"] == "RENT" else Decimal(c["amount"]), "frequency": c["frequency"], "description": c.get("description"),
                      "daily_rate": Decimal(c["daily_rate"]) if c.get("daily_rate") else None, "tax_code_id": c.get("tax_code_id")} for c in before["pricing"]["charges"] if c["unit_id"] == str(from_unit) and c["start"] <= day.isoformat() <= (c["end"] or "9999")]}
    fields, _ = await ag.compose(db, old.company_id, v, await ag.minor_units(db, old.currency))
    return await _new_draft(db, cu, old, fields, None, 1)


# ------------------------------------------------------------------------------- renewal (WF-13)
async def convert_offer(db: AsyncSession, cu: Any, old: RentalAgreement, o: RenewalOffer) -> RentalAgreement:
    """FR-REN: a new linked term with its own version, schedule and document. The old agreement stays as it is."""
    if o.status != "ACCEPTED":
        raise conflict("INVALID_STATE_TRANSITION", "The tenant has to accept the offer first", "អ្នកជួលត្រូវទទួលយកសំណើជាមុនសិន")
    before = ag.fields_of(await ag.version_of(db, old))
    rents = {r["unit_id"]: Decimal(r["amount"]) for r in o.rents}
    last = max((c["end"] or "9999" for c in before["pricing"]["charges"]), default="9999")
    charges = []
    for c in before["pricing"]["charges"]:
        if (c["end"] or "9999") == last and (c["unit_id"] is None or c["unit_id"] in rents):
            amount = rents[c["unit_id"]] if c["charge_code"] == "RENT" else Decimal(c["amount"])
            charges.append({"unit_id": uuid.UUID(c["unit_id"]) if c["unit_id"] else None, "charge_code": c["charge_code"], "amount": amount, "frequency": c["frequency"], "description": c.get("description"),
                            "daily_rate": Decimal(c["daily_rate"]) if c.get("daily_rate") else None, "tax_code_id": c.get("tax_code_id")})
    kind = "MONTH_TO_MONTH" if o.end_date is None else "FIXED_TERM" if old.agreement_type == "MONTH_TO_MONTH" else old.agreement_type
    terms = {**before["terms"], **({"other_terms": o.terms} if o.terms else {})}
    v = {**before, "agreement_type": kind, "start_date": o.start_date, "end_date": o.end_date, "deposit_required": o.deposit_required, "advance_rent": ZERO, "terms": terms, "units": [{"unit_id": u} for u in rents],
         "charges": charges, "escalations": [], "promotions": [], "rent_free": []}
    fields, _ = await ag.compose(db, old.company_id, v, await ag.minor_units(db, old.currency))
    a = await _new_draft(db, cu, old, fields, old.family_id, old.term_no + 1)
    o.status, o.new_agreement_id = "CONVERTED", a.id
    o.row_version += 1
    await db.flush()
    await audit(db, cu, "renewal.converted", "Agreement", old.id, new={"offer_no": o.offer_no, "new_agreement_id": a.id, "term_no": a.term_no})
    return a


async def renewed(db: AsyncSession, cu: Any, new: RentalAgreement) -> None:
    """Called when a renewal becomes active: the deposit moves over and the previous term ends (AT-REN-02)."""
    old_id = await ds.previous_term(db, new.id)
    if old_id is None:
        return
    old = await lock(db, old_id)
    if old.status != "ACTIVE":
        return
    source = await ds.deposit_of(db, old, create=False)
    if source and source.balance - await ds.refund_reserved(db, source.id) > 0:
        await ds.transfer(db, cu, source, await ds.deposit_of(db, new), source.balance - await ds.refund_reserved(db, source.id), f"Renewal of {old.agreement_no}")
    rows = {r.unit_id: r for r in await ag.unit_rows(db, new.id)}
    for r in await ag.unit_rows(db, old.id):
        if r.unit_id in rows and r.moved_in_on:  # the tenant stays where they are
            rows[r.unit_id].moved_in_on = new.start_date
        if r.unit_id in rows or not r.moved_in_on:
            r.blocking = False
    await ds.withdraw_requests(db, cu, old, "The agreement was renewed")
    await ag.move(db, cu, old, "RENEWED", "renewed", new_agreement=new.agreement_no)


# ------------------------------------------------------------------------------- termination (WF-14)
async def after_end(db: AsyncSession, a: RentalAgreement, end: date) -> List[Dict[str, Any]]:
    """What was billed for days after the end. A month that lies wholly after it is never owed; the rest of a started month depends on D-08."""
    units, out = await bs.minor_units(db, a.currency), []
    q = select(InvoiceLine, Invoice).join(Invoice, Invoice.id == InvoiceLine.invoice_id).where(InvoiceLine.agreement_id == a.id, InvoiceLine.source == "SCHEDULE", InvoiceLine.is_cancelled.is_(False), InvoiceLine.period_end > end).order_by(InvoiceLine.period_start)
    for x, inv in (await db.execute(q)).all():
        left, days = x.amount - x.discount - x.credited, (x.period_end - x.period_start).days + 1
        unused = (x.period_end - max(end, x.period_start - DAY)).days
        amount = min(bs.money((x.amount - x.discount) * unused / days, units), left)
        if amount > 0:
            out.append({"line": x, "invoice": inv, "amount": amount, "whole": unused == days, "unused_days": unused, "days": days})
    return out


async def impact(db: AsyncSession, a: RentalAgreement, end: date, fee: Decimal, credit_unused: bool) -> Dict[str, Any]:
    found = await after_end(db, a, end)
    credit = [x for x in found if x["whole"] or credit_unused]
    d = await ds.deposit_of(db, a, create=False, lock=False)
    owed = (await db.execute(select(func.sum(Invoice.outstanding)).where(Invoice.agreement_id == a.id, Invoice.status.in_(OPEN_INVOICE)))).scalar() or ZERO
    return json_safe({"final_rent_to": end, "proposed_credit_note": sum((x["amount"] for x in credit), ZERO), "proposed_termination_fee": fee, "deposit_held": d.balance if d else ZERO, "outstanding": owed, "currency": a.currency,
                      "credit_lines": [{"invoice_no": x["invoice"].invoice_no, "description": x["line"].description, "unused_days": x["unused_days"], "days": x["days"], "amount": x["amount"]} for x in credit],
                      "unused_rent_not_credited": sum((x["amount"] for x in found if x not in credit), ZERO)})


async def cut_term(db: AsyncSession, cu: Any, a: RentalAgreement, end: date, reason: str, by: Optional[uuid.UUID]) -> None:
    """A new version whose units and charges stop on the last day. The signed version stays untouched."""
    current = await ag.version_of(db, a)
    v = {**ag.fields_of(current), **json.loads(json.dumps(json_safe({"units": current.units, "pricing": current.pricing})))}
    if end == current.end_date:
        return
    last = (ag.last_night(v["agreement_type"], end) or end).isoformat()
    v["end_date"] = end
    v["units"] = [{**u, "end": min(u["end"] or last, last)} for u in v["units"] if u["start"] <= last]
    v["pricing"]["charges"] = [{**c, "end": min(c["end"] or last, last)} for c in v["pricing"]["charges"] if c["start"] <= last]
    v["pricing"]["escalations"] = [e for e in v["pricing"]["escalations"] if e["effective_from"] <= last]
    for k in ("promotions", "rent_free"):
        v["pricing"][k] = [{**r, "end": min(r["end"], last)} for r in v["pricing"][k] if r["start"] <= last]
    new = AgreementVersion(id=uuid.uuid4(), agreement_id=a.id, version_no=current.version_no + 1, **v, effective_from=min(max(date.today(), a.start_date), end), reason=reason, approved_by=cu.id, sign_method="AMENDMENT", signed_on=date.today(), signatory=current.signatory, created_by=by)
    db.add(new)
    await db.flush()
    ag.execute(new)
    current.version_status = "SUPERSEDED"
    await ag.set_unit_rows(db, a, v, True, cu.id)
    a.current_version_id, a.end_date = new.id, end
    a.row_version += 1
    await ag.add_schedule(db, a, new, cu.id)


@on_decision("TERMINATION")
async def _termination_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    a = await lock(db, req.entity_id)
    t = (await db.execute(select(TerminationRequest).where(TerminationRequest.id == uuid.UUID(req.payload["termination_id"])).with_for_update())).scalar_one()
    if not approved:
        t.status = "REJECTED"
        await audit(db, cu, "termination.rejected", "Agreement", a.id, new={"end_date": t.end_date})
        return
    if a.status != "ACTIVE":
        raise conflict("INVALID_STATE_TRANSITION", "The agreement is no longer active", "កិច្ចសន្យាលែងសកម្មហើយ")
    if await next_term(db, a.id):
        raise conflict("RENEWAL_EXISTS", "Cancel the renewal of this agreement first", "សូមលុបចោលការបន្តកិច្ចសន្យាជាមុនសិន")
    found = [x for x in await after_end(db, a, t.end_date) if x["whole"] or t.credit_unused_rent]
    t.impact = await impact(db, a, t.end_date, t.fee_amount, t.credit_unused_rent)
    t.status = "APPROVED"
    await cut_term(db, cu, a, t.end_date, f"Termination: {t.reason}"[:1000], req.requested_by)
    by_invoice: Dict[uuid.UUID, List[Tuple[uuid.UUID, Decimal]]] = {}
    for x in found:
        by_invoice.setdefault(x["invoice"].id, []).append((x["line"].id, x["amount"]))
    for iid, wanted in by_invoice.items():
        inv = await bs.lock_invoice(db, iid)
        if inv.status == "DRAFT":  # nobody received it; the new schedule bills what is still due
            await bs.cancel(db, cu, inv, "The agreement was terminated")
            continue
        lines = await bs.credit_lines(db, inv, wanted)
        tax = sum((x.tax_amount for x in lines), ZERO)
        await bs.propose_credit(db, cu, inv, sum((x.amount for x in lines), ZERO) + tax, tax, f"Rent after the end of the agreement on {t.end_date:%d/%m/%Y}", "CREDIT", lines)
    if t.fee_amount > 0:
        await bs.draft(db, company_id=a.company_id, property_id=a.property_id, tenant_id=a.primary_tenant_id, agreement_id=a.id, currency=a.currency, due_date=max(t.end_date, date.today()), grace_days=0, user_id=cu.id, notes=t.fee_basis,
                       lines=[{"charge_code": "TERMINATION_FEE", "description": f"Early termination fee: {t.fee_basis}"[:280], "amount": t.fee_amount}])
    await audit(db, cu, "termination.approved", "Agreement", a.id, new={"end_date": t.end_date, **t.impact}, reason=t.reason)
    await ag.notify_property(db, await db.get(Property, a.property_id), ["PROPMGR", "RENTOFF", "ACCT"], f"Agreement {a.agreement_no} ends on {t.end_date:%d/%m/%Y}", "Plan the move-out and the final bill.", f"/agreements/{a.id}")
    if t.end_date < date.today():
        await over(db, cu, a, "TERMINATED", "terminated", t.reason)


async def over(db: AsyncSession, cu: Any, a: RentalAgreement, status: str, action: str, reason: str) -> None:
    """The agreement has ended. Units with a tenant inside stay occupied until the move-out (BR-INS-001)."""
    rows = await ag.unit_rows(db, a.id)
    units = await us.lock_units(db, [r.unit_id for r in rows])
    out = await moved_out(db, a.id)
    for r in rows:
        if not r.moved_in_on or r.unit_id in out:
            r.blocking = False
    await ds.withdraw_requests(db, cu, a, "The agreement has ended")
    await ag.move(db, cu, a, status, action, reason, end_date=a.end_date)
    await us.release(db, cu, units.values(), f"Agreement {a.agreement_no} ended")


async def moved_out(db: AsyncSession, agreement_id: uuid.UUID) -> Dict[uuid.UUID, date]:
    return dict((await db.execute(select(MoveOut.unit_id, MoveOut.moved_out_on).where(MoveOut.agreement_id == agreement_id))).tuples().all())


async def still_inside(db: AsyncSession, a: RentalAgreement) -> List[str]:
    out, new = await moved_out(db, a.id), await next_term(db, a.id) if a.status == "RENEWED" else None
    kept = {r.unit_id for r in await ag.unit_rows(db, new.id)} if new else set()
    ids = [r.unit_id for r in await ag.unit_rows(db, a.id) if r.moved_in_on and r.unit_id not in out and r.unit_id not in kept]
    return list((await db.execute(select(RentableUnit.code).where(RentableUnit.id.in_(ids)).order_by(RentableUnit.code))).scalars())


async def run_lease_jobs(db: AsyncSession) -> int:
    """An approved termination takes effect the day after the last day. A natural end never does this by itself (AT-REN-03)."""
    ids = (await db.execute(select(RentalAgreement.id).join(TerminationRequest, TerminationRequest.agreement_id == RentalAgreement.id)
                            .where(TerminationRequest.status == "APPROVED", RentalAgreement.status == "ACTIVE", TerminationRequest.end_date < date.today()))).scalars().all()
    for aid in ids:
        a = await lock(db, aid)
        if a.status == "ACTIVE":
            await over(db, None, a, "TERMINATED", "terminated", (await approved_end(db, a.id)).reason)
        await db.commit()
    return len(ids)


# ------------------------------------------------------------------------------- move-out (WF-15)
async def may_leave(db: AsyncSession, a: RentalAgreement, day: date) -> None:
    if a.status in ("TERMINATED", "EXPIRED", "RENEWED") or (a.status == "ACTIVE" and (await approved_end(db, a.id) or (a.end_date and day >= a.end_date - timedelta(days=31)))):
        return
    raise conflict("TERMINATION_REQUIRED", "The agreement goes on. Request its termination before the move-out.", "កិច្ចសន្យានៅបន្ត។ សូមស្នើសុំបញ្ចប់មុននឹងចាកចេញ", {"status": a.status})


async def waived(db: AsyncSession, inspection_id: uuid.UUID) -> set:
    return {s for w in (await db.execute(select(MoveOutWaiver.steps).where(MoveOutWaiver.inspection_id == inspection_id, MoveOutWaiver.status == "APPROVED"))).scalars() for s in w}


async def keys_out(db: AsyncSession, agreement_id: uuid.UUID, unit_id: uuid.UUID) -> List[KeyHandover]:
    """The keys that were handed over at the move-in, also by an earlier term of the same tenancy."""
    family = select(RentalAgreement.id).where(RentalAgreement.family_id == select(RentalAgreement.family_id).where(RentalAgreement.id == agreement_id).scalar_subquery())
    q = select(KeyHandover).join(Inspection, Inspection.id == KeyHandover.inspection_id).where(KeyHandover.agreement_id.in_(family), KeyHandover.unit_id == unit_id, Inspection.status == "COMPLETED").order_by(KeyHandover.key_type, KeyHandover.description)
    return list((await db.execute(q)).scalars())


async def move_in_of(db: AsyncSession, agreement_id: uuid.UUID, unit_id: uuid.UUID) -> Optional[Inspection]:
    family = select(RentalAgreement.id).where(RentalAgreement.family_id == select(RentalAgreement.family_id).where(RentalAgreement.id == agreement_id).scalar_subquery())
    return (await db.execute(select(Inspection).where(Inspection.agreement_id.in_(family), Inspection.unit_id == unit_id, Inspection.inspection_type == "MOVE_IN", Inspection.status == "COMPLETED").order_by(Inspection.completed_at.desc()).limit(1))).scalar_one_or_none()


async def open_steps(db: AsyncSession, unit: RentableUnit) -> List[str]:
    """What keeps an occupied unit from being available (AT-PROP-02, AT-INS-02)."""
    au = (await db.execute(select(AgreementUnit).where(AgreementUnit.unit_id == unit.id, AgreementUnit.blocking.is_(True), AgreementUnit.moved_in_on.is_not(None)).order_by(AgreementUnit.moved_in_on.desc()).limit(1))).scalar_one_or_none()
    if au is None:
        return []
    i = (await db.execute(select(Inspection).where(Inspection.agreement_id == au.agreement_id, Inspection.unit_id == unit.id, Inspection.inspection_type == "MOVE_OUT", Inspection.status != "CANCELLED"))).scalar_one_or_none()
    done, steps = await waived(db, i.id) if i else set(), ["move-out inspection"]
    if "KEYS" not in done and any(k.quantity_returned < k.quantity_issued for k in await keys_out(db, au.agreement_id, unit.id)):
        steps.append("key return")
    if "READING" not in done and await utilities_to_read(db, unit) - (await readings_of(db, i) if i else set()):
        steps.append("final meter readings")
    return steps


async def utilities_to_read(db: AsyncSession, unit: RentableUnit) -> set:
    from app.models.utility import UtilityType
    codes = set((await db.execute(select(UtilityType.code).join(UtilityMeter, UtilityMeter.utility_type_id == UtilityType.id).where(UtilityMeter.unit_id == unit.id, UtilityMeter.status == "ACTIVE", UtilityType.code.in_(("ELECTRICITY", "WATER"))))).scalars())
    return codes | {c for c, m in (("ELECTRICITY", unit.electricity_meter), ("WATER", unit.water_meter)) if m}


async def readings_of(db: AsyncSession, i: Inspection) -> set:
    from app.models.inspection import OpeningReading
    return set((await db.execute(select(OpeningReading.utility).where(OpeningReading.inspection_id == i.id))).scalars())


async def complete_move_out(db: AsyncSession, cu: Any, i: Inspection, unit: RentableUnit, day: date) -> None:
    """The caller checked that nothing is missing. Frees the unit and closes the meters for this tenant."""
    a = await lock(db, i.agreement_id)
    await may_leave(db, a, day)
    au = (await db.execute(select(AgreementUnit).where(AgreementUnit.agreement_id == a.id, AgreementUnit.unit_id == unit.id))).scalar_one()
    if day < au.moved_in_on:
        raise unprocessable("INVALID_DATE", "The move-out is before the move-in", "ថ្ងៃចាកចេញនៅមុនថ្ងៃចូល")
    await uts.from_inspection(db, cu, i, "CLOSING")
    db.add(MoveOut(agreement_id=a.id, unit_id=unit.id, inspection_id=i.id, moved_out_on=day, created_by=cu.id))
    au.blocking = False
    await db.flush()
    await audit(db, cu, "moveout.inspected", "Inspection", i.id, new={"unit": unit.code, "agreement_id": a.id, "moved_out_on": day, "acknowledged_by": i.acknowledged_by, "method": i.acknowledge_method})
    others = (await db.execute(select(AgreementUnit.id).where(AgreementUnit.unit_id == unit.id, AgreementUnit.blocking.is_(True), AgreementUnit.moved_in_on.is_not(None)).limit(1))).first()
    if unit.status == "OCCUPIED" and not others:
        await us.set_status(db, cu, unit, "AVAILABLE", f"Move-out completed, agreement {a.agreement_no}")
        if await us.has_commitment(db, unit.id):
            await us.hold(db, cu, [unit], "An agreement holds this unit")
    await ag.notify_property(db, await db.get(Property, a.property_id), ["ACCT"], f"Move-out of {unit.code} completed", "Prepare the final bill and settle the deposit.", f"/agreements/{a.id}")


@on_decision("MOVE_OUT_WAIVER")
async def _waiver_decided(db: AsyncSession, cu: Any, req: ApprovalRequest, approved: bool) -> None:
    w = await db.get(MoveOutWaiver, uuid.UUID(req.payload["waiver_id"]))
    w.status = "APPROVED" if approved else "REJECTED"
    await audit(db, cu, "moveout.waiver_approved" if approved else "moveout.waiver_rejected", "Inspection", w.inspection_id, new={"steps": w.steps}, reason=w.reason)


# ------------------------------------------------------------------------------- final bill, settlement, closure
async def final_lines(db: AsyncSession, a: RentalAgreement) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Rent up to the last day and utilities up to the final readings that nobody billed yet."""
    v = await ag.version_of(db, a)
    end = a.end_date or date.today()
    if a.status == "EXPIRED" or a.status == "ACTIVE":  # a tenant who stayed on pays until the move-out (D-07)
        end = max([end, *(await moved_out(db, a.id)).values()])
    lines = await bs.unbilled_rent(db, a, v, end)
    extra, problems = await uts.waiting(db, [a], end.replace(day=1), max(end, date.today()))
    return lines + [x for x in extra.get(a.id, []) if not x["dedupe_key"].startswith("FIXED:") or a.status != "RENEWED"], problems


async def settlement(db: AsyncSession, a: RentalAgreement) -> Dict[str, Any]:
    lines, problems = await final_lines(db, a) if a.status in (*OVER, "ACTIVE") else ([], [])
    invoices = (await db.execute(select(Invoice).where(Invoice.agreement_id == a.id, Invoice.status.in_(OPEN_INVOICE)).order_by(Invoice.due_date))).scalars().all()
    drafts = (await db.execute(select(Invoice).where(Invoice.agreement_id == a.id, Invoice.status == "DRAFT").order_by(Invoice.created_at))).scalars().all()
    d = (await db.execute(select(SecurityDeposit).where(SecurityDeposit.agreement_id == a.id))).scalar_one_or_none()
    adv = (await db.execute(select(AdvanceRent).where(AdvanceRent.agreement_id == a.id))).scalar_one_or_none()
    from app.models.billing import CreditNote
    credits = (await db.execute(select(func.sum(CreditNote.total)).join(Invoice, Invoice.id == CreditNote.invoice_id).where(Invoice.agreement_id == a.id, CreditNote.status == "PENDING"))).scalar() or ZERO
    unbilled, owed, waiting = sum((x["amount"] for x in lines), ZERO), sum((i.outstanding for i in invoices if i.invoice_type not in ("DEPOSIT_REQUEST", "ADVANCE_RENT")), ZERO), sum((i.total for i in drafts), ZERO)
    held, prepaid = d.balance if d else ZERO, adv.balance if adv else ZERO
    result = held + prepaid + credits - owed - unbilled - waiting
    closed = (await db.execute(select(AgreementClosure).where(AgreementClosure.agreement_id == a.id))).scalar_one_or_none()
    return json_safe({"currency": a.currency, "unbilled": [{k: x[k] for k in ("description", "charge_code", "amount", "period_start", "period_end")} for x in lines], "unbilled_total": unbilled, "problems": problems,
                      "invoices": [{"id": i.id, "invoice_no": i.invoice_no, "due_date": i.due_date, "outstanding": i.outstanding, "invoice_type": i.invoice_type} for i in invoices], "drafts": [{"id": i.id, "total": i.total, "invoice_type": i.invoice_type, "notes": i.notes} for i in drafts],
                      "outstanding": owed, "drafts_total": waiting, "pending_credits": credits, "deposit_id": d.id if d else None, "deposit_held": held, "deposit_status": d.status if d else None, "advance_balance": prepaid,
                      "to_refund": max(result, ZERO), "to_pay": max(-result, ZERO), "inside": await still_inside(db, a), "open_steps": await steps_to_close(db, a) if a.status in OVER else [], "closed_on": closed.closed_on if closed else None})


async def steps_to_close(db: AsyncSession, a: RentalAgreement) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []

    def need(code: str, en: str, km: str) -> None:
        out.append({"code": code, "message_en": en, "message_km": km})

    inside = await still_inside(db, a)
    if inside:
        need("MOVE_OUT", f"Move-out of {', '.join(inside)}", f"ការប្រគល់បន្ទប់ {', '.join(inside)}")
    if (await final_lines(db, a))[0]:
        need("FINAL_BILL", "Bill the last rent and utilities", "ចេញវិក្កយបត្រថ្លៃជួល និងទឹកភ្លើងចុងក្រោយ")
    if (await db.execute(select(Invoice.id).where(Invoice.agreement_id == a.id, Invoice.status == "DRAFT").limit(1))).first():
        need("DRAFT_INVOICES", "Issue or cancel the draft invoices", "ចេញ ឬលុបចោលវិក្កយបត្រព្រាង")
    if (await db.execute(select(Invoice.id).where(Invoice.agreement_id == a.id, Invoice.status.in_(OPEN_INVOICE), Invoice.outstanding > 0).limit(1))).first():
        need("OPEN_INVOICES", "Collect or settle the open invoices", "ប្រមូល ឬទូទាត់វិក្កយបត្រដែលនៅសល់")
    if (await db.execute(select(SecurityDeposit.id).where(SecurityDeposit.agreement_id == a.id, SecurityDeposit.balance > 0).limit(1))).first():
        need("DEPOSIT", "Refund or transfer the deposit", "សង ឬផ្ទេរប្រាក់កក់")
    if (await db.execute(select(AdvanceRent.id).where(AdvanceRent.agreement_id == a.id, AdvanceRent.balance > 0).limit(1))).first():
        need("ADVANCE", "Refund the unused advance rent", "សងថ្លៃជួលបង់មុនដែលនៅសល់")
    return out


async def close(db: AsyncSession, cu: Any, a: RentalAgreement, remarks: Optional[str]) -> None:
    if a.status not in OVER:
        raise conflict("AGREEMENT_NOT_ENDED", "Only an ended agreement can be closed", "អាចបិទបានតែកិច្ចសន្យាដែលបានបញ្ចប់")
    if (await db.execute(select(AgreementClosure.id).where(AgreementClosure.agreement_id == a.id))).first():
        raise conflict("INVALID_STATE_TRANSITION", "The file is already closed", "ឯកសារនេះបានបិទហើយ")
    steps = await steps_to_close(db, a)
    if steps:
        raise conflict("CLOSURE_INCOMPLETE", "Still open: " + "; ".join(s["message_en"] for s in steps), "នៅសល់៖ " + "; ".join(s["message_km"] for s in steps), {"open_steps": steps})
    db.add(AgreementClosure(agreement_id=a.id, closed_on=date.today(), remarks=remarks, created_by=cu.id))
    await audit(db, cu, "agreement.closed", "Agreement", a.id, new={"agreement_no": a.agreement_no}, reason=remarks)
    q = select(Tenant).join(AgreementTenant, AgreementTenant.tenant_id == Tenant.id).where(AgreementTenant.agreement_id == a.id, AgreementTenant.role.in_(("PRIMARY", "CO_TENANT"))).with_for_update(of=Tenant)
    for t in (await db.execute(q)).scalars().all():
        busy = select(RentalAgreement.id).join(AgreementTenant, AgreementTenant.agreement_id == RentalAgreement.id).where(AgreementTenant.tenant_id == t.id, RentalAgreement.status.in_(BLOCKING)).limit(1)
        if (await db.execute(busy)).first():
            continue
        if t.status == "FLAGGED":
            t.status_before_flag = "FORMER"
        elif t.status == "ACTIVE":
            t.status = "FORMER"
            t.row_version += 1
            await audit(db, cu, "tenant.status_changed", "Tenant", t.id, old={"status": "ACTIVE"}, new={"status": "FORMER"}, reason=f"Agreement {a.agreement_no} closed")
