"""Renewal offers, notices, terminations, expiry, final settlement, closure (FR-REN-001.., WF-13..15)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.agreements import _nothing_pending, scoped_agreement
from app.api.v1.finance_common import Amount, Money, Reason, labels, pdf_response, usernames
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, unprocessable
from app.models.agreement import RentalAgreement
from app.models.lease_end import AgreementNotice, RenewalOffer, TerminationRequest
from app.models.property import Property
from app.models.unit import RentableUnit
from app.schemas.common import StrictModel, ok
from app.services import agreement_service as ag
from app.services import billing_service as bs
from app.services import lease_service as ls
from app.services import utility_service as uts
from app.services.approval_service import create_request
from app.services.common import audit, paginate, row
from app.services.document_service import store_generated
from app.services.finance_documents import final_statement_pdf
from app.services.idempotency import Once, once
from app.services.options import option

router = APIRouter(tags=["Lease end"])
change, view = require_permission("agreements", "update"), require_permission("agreements", "view")


def _active(a: RentalAgreement) -> None:
    if a.status != "ACTIVE":
        raise conflict("INVALID_STATE_TRANSITION", "Only an active agreement can do this", "អាចធ្វើបានតែកិច្ចសន្យាសកម្ម", {"current": a.status})


# ------------------------------------------------------------------------------- renewal
class RentIn(StrictModel):
    unit_id: uuid.UUID
    amount: Amount


class OfferBody(StrictModel):
    end_date: Optional[date] = None  # none = month to month
    rents: List[RentIn] = Field(default_factory=list, max_length=100)  # default: the present rent
    deposit_required: Optional[Money] = None
    terms: Optional[str] = Field(default=None, max_length=4000)
    valid_until: Optional[date] = None


class ResponseBody(StrictModel):
    response: Literal["ACCEPTED", "DECLINED", "WITHDRAWN"]
    note: Optional[str] = Field(default=None, max_length=1000)
    responded_on: date


async def _rents(db: AsyncSession, a: RentalAgreement) -> Dict[str, Decimal]:
    v = await ag.version_of(db, a)
    return {x.unit_id: x.amount for x in await ag.lines_of(db, v, a.currency) if x.charge_code == "RENT" and x.unit_id and x.kind in ("BASE", "ESCALATION") and x.end == (ag.last_night(v.agreement_type, v.end_date))}


@router.post("/agreements/{agreement_id}/renewal-offers", status_code=201)
async def make_offer(agreement_id: uuid.UUID, payload: OfferBody, o: Once = Depends(once), cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _active(a)
    if a.end_date is None:
        raise conflict("NO_END_DATE", "A month-to-month agreement goes on by itself. Change its terms with an amendment.", "កិច្ចសន្យាប្រចាំខែបន្តដោយខ្លួនឯង។ សូមប្រើវិសោធនកម្ម")
    if await ls.approved_end(db, a.id):
        raise conflict("TERMINATION_APPROVED", "The agreement is being terminated", "កិច្ចសន្យាកំពុងត្រូវបានបញ្ចប់")
    if (await db.execute(select(RenewalOffer.id).where(RenewalOffer.agreement_id == a.id, RenewalOffer.status.in_(("OFFERED", "ACCEPTED"))))).first() or await ls.next_term(db, a.id):
        raise conflict("OFFER_EXISTS", "There is already an open offer or a renewal", "មានសំណើបន្តរួចហើយ")
    start = a.end_date + timedelta(days=0 if a.agreement_type == "SHORT_TERM" else 1)
    if payload.end_date and payload.end_date <= start:
        raise unprocessable("INVALID_DATES", "The new end date must be after the present one", "កាលបរិច្ឆេទបញ្ចប់ថ្មីត្រូវនៅក្រោយកាលបរិច្ឆេទបច្ចុប្បន្ន")
    now, asked = await _rents(db, a), {str(r.unit_id): r.amount for r in payload.rents}
    if set(asked) - set(now):
        raise unprocessable("UNIT_NOT_IN_AGREEMENT", "The unit is not part of the agreement", "បន្ទប់មិនមែនជាផ្នែកនៃកិច្ចសន្យា")
    n = ((await db.execute(select(func.max(RenewalOffer.offer_no)).where(RenewalOffer.agreement_id == a.id))).scalar() or 0) + 1
    x = RenewalOffer(id=uuid.uuid4(), agreement_id=a.id, offer_no=n, start_date=start, end_date=payload.end_date, rents=[{"unit_id": u, "amount": str(asked.get(u, r)), "before": str(r)} for u, r in now.items()],
                     deposit_required=payload.deposit_required if payload.deposit_required is not None else (await ag.version_of(db, a)).deposit_required, terms=payload.terms, valid_until=payload.valid_until, status="OFFERED", created_by=cu.id)
    db.add(x)
    await audit(db, cu, "renewal.offered", "Agreement", a.id, new={"offer_no": n, "from": start, "to": payload.end_date, "rents": x.rents, "deposit": x.deposit_required})
    return await o.finish(ok({"id": str(x.id), "offer_no": n, "status": x.status, "start_date": str(start)}))


async def _offer(db: AsyncSession, cu: CurrentUser, offer_id: uuid.UUID) -> tuple[RenewalOffer, RentalAgreement]:
    from app.services.common import deny_as_missing
    x = await db.get(RenewalOffer, offer_id)
    if x is None:
        raise await deny_as_missing(db, cu, "RenewalOffer", offer_id, "Renewal offer")
    a = await scoped_agreement(db, cu, x.agreement_id, lock=True)
    await db.refresh(x)
    return x, a


@router.post("/renewal-offers/{offer_id}/respond")
async def respond(offer_id: uuid.UUID, payload: ResponseBody, cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    """The answer of the tenant, or the landlord takes the offer back."""
    x, a = await _offer(db, cu, offer_id)
    if x.status not in (("OFFERED", "ACCEPTED") if payload.response == "WITHDRAWN" else ("OFFERED",)):
        raise conflict("INVALID_STATE_TRANSITION", "The offer was already answered", "សំណើនេះបានឆ្លើយរួចហើយ")
    if payload.response == "ACCEPTED" and x.valid_until and payload.responded_on > x.valid_until:
        raise conflict("OFFER_EXPIRED", f"The offer was valid until {x.valid_until:%d/%m/%Y}", "សំណើនេះហួសកាលកំណត់ហើយ")
    if payload.responded_on > date.today():
        raise unprocessable("INVALID_DATE", "The date is in the future", "កាលបរិច្ឆេទស្ថិតនៅពេលអនាគត")
    x.status, x.response_note, x.responded_on = payload.response, payload.note, payload.responded_on
    x.row_version += 1
    await audit(db, cu, f"renewal.{payload.response.lower()}", "Agreement", a.id, new={"offer_no": x.offer_no}, reason=payload.note)
    await db.commit()
    return ok({"id": str(x.id), "status": x.status})


@router.post("/agreements/{agreement_id}/renew", status_code=201)
async def renew(agreement_id: uuid.UUID, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("agreements", "create")), db: AsyncSession = Depends(get_db)):
    """The accepted offer becomes the draft of the next term, which goes through the same approval and signature."""
    if again := await o.start():
        return again
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _active(a)
    x = (await db.execute(select(RenewalOffer).where(RenewalOffer.agreement_id == a.id, RenewalOffer.status.in_(("OFFERED", "ACCEPTED"))).with_for_update())).scalar_one_or_none()
    if x is None:
        raise conflict("NO_OFFER", "Make a renewal offer first", "សូមបង្កើតសំណើបន្តជាមុនសិន")
    new = await ls.convert_offer(db, cu, a, x)
    return await o.finish(ok({"id": str(new.id), "status": new.status, "term_no": new.term_no, "family_id": str(new.family_id)}))


@router.get("/renewals")
async def expiring(days: int = 90, page: int = 1, page_size: int = 25, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    """Agreements that end soon or have ended without a decision, with where their renewal stands."""
    stmt = select(RentalAgreement).where(RentalAgreement.status == "ACTIVE", RentalAgreement.end_date <= date.today() + timedelta(days=min(max(days, 1), 366)), RentalAgreement.property_id.in_(select(Property.id).where(cu.property_filter()))).order_by(RentalAgreement.end_date, RentalAgreement.id)
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    ids = [r.id for r in rows]
    offers: Dict[uuid.UUID, RenewalOffer] = {x.agreement_id: x for x in (await db.execute(select(RenewalOffer).where(RenewalOffer.agreement_id.in_(ids)).order_by(RenewalOffer.offer_no))).scalars()}
    ends = {x.agreement_id: x for x in (await db.execute(select(TerminationRequest).where(TerminationRequest.agreement_id.in_(ids), TerminationRequest.status != "REJECTED"))).scalars()}
    out = []
    for r, n, tenant in zip(rows, await labels(db, rows), await _tenant_names(db, rows)):
        x = offers.get(r.id)
        out.append({"id": str(r.id), "end_date": r.end_date.isoformat(), "days_left": (r.end_date - date.today()).days, **n, "agreement_no": r.agreement_no, **tenant, "offer_status": x.status if x else None,
                    "new_agreement_id": str(x.new_agreement_id) if x and x.new_agreement_id else None, "termination_status": ends[r.id].status if r.id in ends else None})
    return ok(out, page=page, page_size=page_size, total=total)


async def _tenant_names(db: AsyncSession, rows: List[RentalAgreement]) -> List[Dict[str, Any]]:
    from app.models.tenant import Tenant
    t = {x.id: x for x in (await db.execute(select(Tenant).where(Tenant.id.in_([r.primary_tenant_id for r in rows])))).scalars()}
    return [{"tenant_en": t[r.primary_tenant_id].name_en, "tenant_km": t[r.primary_tenant_id].name_km, "tenant_code": t[r.primary_tenant_id].tenant_code} for r in rows]


# ------------------------------------------------------------------------------- notice and termination
class NoticeBody(StrictModel):
    party: Literal["TENANT", "LANDLORD", "MUTUAL"]
    received_on: date
    intended_end: date
    notes: Optional[str] = Field(default=None, max_length=2000)


async def _notice(db: AsyncSession, cu: CurrentUser, a: RentalAgreement, party: str, received: date, end: date, notes: Optional[str]) -> AgreementNotice:
    if received > date.today():
        raise unprocessable("INVALID_DATE", "The date is in the future", "កាលបរិច្ឆេទស្ថិតនៅពេលអនាគត")
    if end < received or end < a.start_date:
        raise unprocessable("INVALID_DATES", "The end is before the notice or the start of the agreement", "កាលបរិច្ឆេទបញ្ចប់មុនការជូនដំណឹង")
    need, given = (await ag.version_of(db, a)).notice_days, (end - received).days
    n = AgreementNotice(id=uuid.uuid4(), agreement_id=a.id, party=party, received_on=received, intended_end=end, days_required=need, days_given=given, compliant=party == "MUTUAL" or given >= need, notes=notes, created_by=cu.id)
    db.add(n)
    await db.flush()
    await audit(db, cu, "notice.recorded", "Agreement", a.id, new={"party": party, "received_on": received, "intended_end": end, "days_given": given, "days_required": need, "compliant": n.compliant})
    return n


@router.post("/agreements/{agreement_id}/notices", status_code=201)
async def record_notice(agreement_id: uuid.UUID, payload: NoticeBody, cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _active(a)
    n = await _notice(db, cu, a, payload.party, payload.received_on, payload.intended_end, payload.notes)
    await db.commit()
    return ok(row(n))


class FeeIn(StrictModel):
    apply: bool = False
    basis: Optional[str] = Field(default=None, max_length=300)
    amount: Money = Decimal("0.00")


class TerminateBody(StrictModel):
    initiated_by: Literal["TENANT", "LANDLORD", "MUTUAL"]
    notice_received_on: date
    requested_end_date: date
    reason: Reason
    termination_fee: FeeIn = Field(default_factory=FeeIn)
    credit_unused_rent: Optional[bool] = None


@router.post("/agreements/{agreement_id}/terminate", status_code=201)
async def terminate(agreement_id: uuid.UUID, payload: TerminateBody, dry_run: bool = False, o: Once = Depends(once), cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    """AT-REN-01. Nothing changes before a General Manager approves; dry_run only shows the effect."""
    if not dry_run and (again := await o.start()):
        return again
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _active(a)
    if await ls.next_term(db, a.id):
        raise conflict("RENEWAL_EXISTS", "Cancel the renewal of this agreement first", "សូមលុបចោលការបន្តកិច្ចសន្យាជាមុនសិន")
    if (await db.execute(select(TerminationRequest.id).where(TerminationRequest.agreement_id == a.id, TerminationRequest.status.in_(("PENDING", "APPROVED"))))).first():
        raise conflict("TERMINATION_EXISTS", "A termination of this agreement is already recorded", "ការបញ្ចប់កិច្ចសន្យានេះបានកត់ត្រារួចហើយ")
    v = await ag.version_of(db, a)
    if v.end_date and payload.requested_end_date > v.end_date:
        raise unprocessable("INVALID_DATES", "The agreement ends before that day. Extend it with an amendment.", "កិច្ចសន្យាបញ្ចប់មុនថ្ងៃនោះ")
    fee = payload.termination_fee
    if fee.apply:
        if not v.terms.get("early_termination"):
            raise unprocessable("TERMINATION_FEE_NOT_DEFINED", "The agreement has no early termination clause, so no fee can be charged", "កិច្ចសន្យាមិនមានលក្ខខណ្ឌបញ្ចប់មុនកំណត់ ដូច្នេះមិនអាចគិតថ្លៃបានទេ")
        if fee.amount <= 0 or len((fee.basis or "").strip()) < 3:
            raise unprocessable("FEE_INCOMPLETE", "Enter the fee and the clause it is based on", "សូមបញ្ចូលថ្លៃ និងលក្ខខណ្ឌមូលដ្ឋាន")
    credit = payload.credit_unused_rent if payload.credit_unused_rent is not None else bool(await option(db, "credit_unused_rent"))
    n = await _notice(db, cu, a, payload.initiated_by, payload.notice_received_on, payload.requested_end_date, None)
    effect = await ls.impact(db, a, payload.requested_end_date, fee.amount if fee.apply else Decimal("0"), credit)
    effect["notice"] = {"compliant": n.compliant, "days_given": n.days_given, "days_required": n.days_required}
    if dry_run:
        await db.rollback()
        return ok({"id": None, "impact": effect})
    await _nothing_pending(db, a)
    t = TerminationRequest(id=uuid.uuid4(), agreement_id=a.id, notice_id=n.id, end_date=payload.requested_end_date, reason=payload.reason, fee_amount=fee.amount if fee.apply else 0, fee_basis=fee.basis if fee.apply else None, credit_unused_rent=credit, impact=effect, legal_review=True, status="PENDING", created_by=cu.id)
    db.add(t)
    await db.flush()
    await audit(db, cu, "termination.requested", "Agreement", a.id, new={"end_date": t.end_date, **effect}, reason=payload.reason)
    req = await create_request(db, cu, request_type="TERMINATION", title=f"Terminate {a.agreement_no} on {t.end_date:%d/%m/%Y}", entity_type="Agreement", entity_id=a.id, approver_roles=["GM", "OWNER"], payload={"termination_id": str(t.id)}, reason=payload.reason, property_id=a.property_id)
    return await o.finish(ok({"id": str(t.id), "status": t.status, "impact": effect, "legal_review": True, "approval_request_id": str(req.id)}))


@router.post("/agreements/{agreement_id}/expire")
async def expire(agreement_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("agreements", "approve")), db: AsyncSession = Depends(get_db)):
    """The natural end, as an explicit decision (BR-AGR-006)."""
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _active(a)
    if a.end_date is None or a.end_date > date.today():
        raise conflict("NOT_ENDED", "The end date has not been reached. Use a termination to end earlier.", "មិនទាន់ដល់កាលបរិច្ឆេទបញ្ចប់ទេ")
    if await ls.next_term(db, a.id):
        raise conflict("RENEWAL_EXISTS", "Cancel the renewal of this agreement first", "សូមលុបចោលការបន្តកិច្ចសន្យាជាមុនសិន")
    if inside := await ls.still_inside(db, a):
        raise conflict("MOVE_OUT_INCOMPLETE", f"Complete the move-out first: {', '.join(inside)}", "ត្រូវបញ្ចប់ការប្រគល់បន្ទប់វិញជាមុនសិន", {"units": inside})
    await ag.withdraw_requests(db, cu, a, "The agreement expired")
    await ls.over(db, cu, a, "EXPIRED", "expired", "End date reached")
    await db.commit()
    return ok({"id": str(a.id), "status": a.status})


# ------------------------------------------------------------------------------- the end of the file
@router.get("/agreements/{agreement_id}/lease-end")
async def lease_end(agreement_id: uuid.UUID, cu: CurrentUser = Depends(view), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id)
    users, codes = await usernames(db), dict((await db.execute(select(RentableUnit.id, RentableUnit.code).where(RentableUnit.property_id == a.property_id))).tuples().all())

    async def rows(model: Any, *order: Any) -> list:
        return [{**row(x), "by": users.get(x.created_by)} for x in (await db.execute(select(model).where(model.agreement_id == a.id).order_by(*order))).scalars()]

    offers = await rows(RenewalOffer, RenewalOffer.offer_no.desc())
    for x in offers:
        x["rents"] = [{**r, "unit_code": codes.get(uuid.UUID(r["unit_id"]))} for r in x["rents"]]
    family = (await db.execute(select(RentalAgreement).where(RentalAgreement.family_id == a.family_id).order_by(RentalAgreement.term_no, RentalAgreement.created_at))).scalars().all()
    return ok({"offers": offers, "notices": await rows(AgreementNotice, AgreementNotice.created_at.desc()), "terminations": await rows(TerminationRequest, TerminationRequest.created_at.desc()),
               "terms": [{"id": str(x.id), "agreement_no": x.agreement_no, "term_no": x.term_no, "status": x.status, "start_date": x.start_date.isoformat(), "end_date": x.end_date.isoformat() if x.end_date else None} for x in family],
               "moved_out": [{"unit_code": codes.get(u), "moved_out_on": d.isoformat()} for u, d in (await ls.moved_out(db, a.id)).items()]})


settle_view = require_permission("deposits", "view")


@router.get("/agreements/{agreement_id}/settlement")
async def get_settlement(agreement_id: uuid.UUID, cu: CurrentUser = Depends(settle_view), db: AsyncSession = Depends(get_db)):
    return ok(await ls.settlement(db, await scoped_agreement(db, cu, agreement_id)))


@router.post("/agreements/{agreement_id}/final-bill", status_code=201)
async def final_bill(agreement_id: uuid.UUID, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("invoices", "process")), db: AsyncSession = Depends(get_db)):
    if again := await o.start():
        return again
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    if a.status not in ls.OVER and not await ls.approved_end(db, a.id):
        raise conflict("AGREEMENT_NOT_ENDED", "The final bill follows the end of the agreement", "វិក្កយបត្រចុងក្រោយចេញក្រោយពេលកិច្ចសន្យាបញ្ចប់")
    lines, problems = await ls.final_lines(db, a)
    if problems:
        raise conflict("FINAL_BILL_BLOCKED", "Solve first: " + "; ".join(f"{p['code']} {p['message']}" for p in problems), "សូមដោះស្រាយបញ្ហាជាមុនសិន", {"problems": problems})
    if not lines:
        raise conflict("NOTHING_DUE", "Everything is billed already", "បានចេញវិក្កយបត្រទាំងអស់រួចហើយ")
    inv = await bs.draft(db, company_id=a.company_id, property_id=a.property_id, tenant_id=a.primary_tenant_id, agreement_id=a.id, currency=a.currency, due_date=date.today(), grace_days=(await ag.version_of(db, a)).grace_days, lines=lines,
                         period=(min(x["period_start"] for x in lines), max(x["period_end"] for x in lines)), notes="Final bill", user_id=cu.id)
    await uts.link(db, cu, inv, lines)
    await bs.issue(db, cu, inv)
    return await o.finish(ok({"id": str(inv.id), "invoice_no": inv.invoice_no, "total": str(inv.total)}))


@router.get("/agreements/{agreement_id}/settlement/pdf")
async def print_settlement(agreement_id: uuid.UUID, language: Literal["EN", "KM", "BILINGUAL"] = "BILINGUAL", cu: CurrentUser = Depends(settle_view), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id)
    return pdf_response(await final_statement_pdf(db, a, await ls.settlement(db, a), language), f"settlement-{a.agreement_no}")


@router.post("/agreements/{agreement_id}/settlement", status_code=201)
async def issue_settlement(agreement_id: uuid.UUID, o: Once = Depends(once), cu: CurrentUser = Depends(require_permission("deposits", "update")), db: AsyncSession = Depends(get_db)):
    """Keeps the statement as it was given to the tenant."""
    if again := await o.start():
        return again
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    if a.status not in ls.OVER:
        raise conflict("AGREEMENT_NOT_ENDED", "The settlement follows the end of the agreement", "ការទូទាត់ធ្វើក្រោយពេលកិច្ចសន្យាបញ្ចប់")
    s = await ls.settlement(db, a)
    f = await store_generated(db, cu, entity_type="AGREEMENT", entity_id=a.id, category="SETTLEMENT", title=f"Final settlement {a.agreement_no} {date.today():%d/%m/%Y}", file_name=f"settlement-{a.agreement_no}.pdf", data=await final_statement_pdf(db, a, s, "BILINGUAL"))
    await audit(db, cu, "settlement.issued", "Agreement", a.id, new={k: s[k] for k in ("outstanding", "unbilled_total", "deposit_held", "to_refund", "to_pay")})
    return await o.finish(ok({"attachment_id": str(f.id), "to_refund": s["to_refund"], "to_pay": s["to_pay"]}))


class CloseBody(StrictModel):
    remarks: Optional[str] = Field(default=None, max_length=2000)


@router.post("/agreements/{agreement_id}/close")
async def close_agreement(agreement_id: uuid.UUID, payload: CloseBody, cu: CurrentUser = Depends(require_permission("agreements", "process")), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    await ls.close(db, cu, a, payload.remarks)
    await db.commit()
    return ok({"id": str(a.id), "closed_on": str(date.today())})


class TransferUnitBody(StrictModel):
    from_unit_id: uuid.UUID
    to_unit_id: uuid.UUID
    move_on: date
    rent: Amount
    reason: Reason


@router.post("/agreements/{agreement_id}/transfer-unit", status_code=201)
async def transfer_unit(agreement_id: uuid.UUID, payload: TransferUnitBody, o: Once = Depends(once), cu: CurrentUser = Depends(change), db: AsyncSession = Depends(get_db)):
    """D-13: moving to another unit is a new agreement. This prepares its draft; the old one is terminated and its deposit transferred."""
    if again := await o.start():
        return again
    a = await scoped_agreement(db, cu, agreement_id, lock=True)
    _active(a)
    if not (await db.execute(select(RentableUnit.id).where(RentableUnit.id == payload.to_unit_id, RentableUnit.property_id == a.property_id))).first() or payload.from_unit_id not in {r.unit_id for r in await ag.unit_rows(db, a.id)}:
        raise unprocessable("INVALID_UNIT", "Choose units of this property", "សូមជ្រើសរើសបន្ទប់របស់អចលនទ្រព្យនេះ")
    if a.end_date and payload.move_on > a.end_date:
        raise unprocessable("INVALID_DATES", "The agreement ends before that day", "កិច្ចសន្យាបញ្ចប់មុនថ្ងៃនោះ")
    new = await ls.draft_transfer(db, cu, a, payload.from_unit_id, payload.to_unit_id, payload.move_on, payload.rent)
    await audit(db, cu, "agreement.unit_transferred", "Agreement", a.id, new={"new_agreement_id": new.id, "from_unit": payload.from_unit_id, "to_unit": payload.to_unit_id, "move_on": payload.move_on}, reason=payload.reason)
    return await o.finish(ok({"id": str(new.id), "status": new.status}))
