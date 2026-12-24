"""Tenant register and profile (FR-TEN-001..013)."""
import uuid
from datetime import date
from typing import Annotated, Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import AfterValidator, EmailStr, Field, TypeAdapter, model_validator
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.org import scoped_branch
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, forbidden, not_found, unprocessable
from app.core.security import blind_index, decrypt_text, encrypt_text, mask_number
from app.models.auth import User
from app.models.base import as_utc
from app.models.billing import Invoice, Payment, SecurityDeposit
from app.models.org import Branch, Company
from app.models.agreement import AgreementTenant, AgreementUnit, RentalAgreement
from app.models.property import Property
from app.models.tenant import Tenant, TenantAddress, TenantContact, TenantIdentification, TenantNote, TenantRelationship
from app.models.unit import RentableUnit
from app.schemas.common import Address, Phone, StrictModel, ok
from app.services.common import (
    apply_changes, apply_sort, assert_transition, audit, check_version, deny_as_missing, get_system_settings, like, log_export, paginate, row,
)
from app.services.export_service import render_excel_workbook
from app.services.numbering import next_number
from app.services.tenant_service import contact_key, find_duplicates, name_key, open_obligations, tenant_filter

router = APIRouter(prefix="/tenants", tags=["Tenants"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# ACTIVE and FORMER are set by agreement events only (Phase 2); FLAGGED -> previous status is "unflag".
TRANSITIONS = {
    "PROSPECT": ["INACTIVE", "FLAGGED"], "ACTIVE": ["FLAGGED"], "FORMER": ["INACTIVE", "FLAGGED"],
    "INACTIVE": ["PROSPECT", "FLAGGED"], "FLAGGED": ["PROSPECT", "ACTIVE", "FORMER", "INACTIVE"],
}
_phone, _email = TypeAdapter(Phone), TypeAdapter(EmailStr)


class ContactBody(StrictModel):
    contact_type: Literal["PHONE", "EMAIL", "MESSAGING"]
    value: str = Field(..., min_length=3, max_length=150)
    label: Optional[str] = Field(default=None, max_length=40)
    is_primary: bool = False

    @model_validator(mode="after")
    def _format(self):
        if self.contact_type == "PHONE":
            self.value = _phone.validate_python(self.value)
        elif self.contact_type == "EMAIL":
            self.value = _email.validate_python(self.value)
        return self


class AddressBody(StrictModel):
    address_type: Literal["RESIDENTIAL", "BUSINESS", "BILLING"]
    address: Address


def _id_chars(v: str) -> str:
    if not any(c.isalnum() for c in v) or any(not (c.isalnum() or c in " -/()") for c in v):
        raise ValueError("Use letters, digits, spaces, - and / only")
    return v


class IdentificationBody(StrictModel):
    id_type: Literal["NATIONAL_ID", "PASSPORT", "RESIDENCE_CARD", "DRIVING_LICENCE", "OTHER"]
    id_number: Annotated[str, Field(min_length=4, max_length=50), AfterValidator(_id_chars)]
    issuing_country: str = Field(default="Cambodia", min_length=2, max_length=60)
    expiry_date: Optional[date] = None

    @model_validator(mode="after")
    def _khmer_id(self):
        digits = "".join(c for c in self.id_number if c.isalnum())
        if self.id_type == "NATIONAL_ID" and self.issuing_country.lower() == "cambodia" and not (digits.isdigit() and 9 <= len(digits) <= 10):
            raise ValueError("A Cambodian national ID number has 9 or 10 digits")
        return self


class RelationshipBody(StrictModel):
    relation_type: Literal["EMERGENCY_CONTACT", "REPRESENTATIVE", "GUARANTOR", "CO_TENANT", "OCCUPANT"]
    related_tenant_id: Optional[uuid.UUID] = None
    name: str = Field(..., min_length=2, max_length=150)
    phone: Optional[Phone] = None
    email: Optional[EmailStr] = None
    details: Optional[str] = Field(default=None, max_length=1000)


class NoteBody(StrictModel):
    kind: Literal["NOTE", "COMPLAINT"]
    category: str = Field(..., min_length=2, max_length=40)
    note_date: date
    body: str = Field(..., min_length=2, max_length=4000)


class NoteStatusBody(StrictModel):
    status: Literal["OPEN", "RESOLVED"]


class DuplicateConfirm(StrictModel):
    confirm_duplicate: bool = False
    duplicate_reason: Optional[str] = Field(default=None, max_length=500)


class TenantFields(DuplicateConfirm):
    name_km: Optional[str] = Field(default=None, max_length=150)
    trading_name_en: Optional[str] = Field(default=None, max_length=150)
    trading_name_km: Optional[str] = Field(default=None, max_length=150)
    registration_no: Optional[str] = Field(default=None, max_length=50)
    tax_identifier: Optional[str] = Field(default=None, max_length=50)
    gender: Optional[Literal["MALE", "FEMALE", "OTHER"]] = None
    date_of_birth: Optional[date] = None
    nationality: Optional[str] = Field(default=None, max_length=60)
    preferred_lang: Literal["en", "km"] = "km"


class TenantCreate(TenantFields):
    branch_id: uuid.UUID
    tenant_type: Literal["INDIVIDUAL", "BUSINESS"]
    name_en: str = Field(..., min_length=2, max_length=150)
    contacts: List[ContactBody] = Field(..., min_length=1, max_length=20)
    addresses: List[AddressBody] = Field(default_factory=list, max_length=10)
    identification: Optional[IdentificationBody] = None
    relationships: List[RelationshipBody] = Field(default_factory=list, max_length=20)


class TenantUpdate(TenantFields):
    name_en: str = Field(default="", min_length=2, max_length=150)


class StatusBody(StrictModel):
    to_status: Literal["PROSPECT", "INACTIVE", "FLAGGED", "UNFLAG"]
    reason: str = Field(..., min_length=3, max_length=500)


# ---------------------------------------------------------------------------------- helpers
async def scoped_tenant(db: AsyncSession, cu: CurrentUser, tenant_id: uuid.UUID, lock: bool = False) -> Tenant:
    stmt = select(Tenant).where(Tenant.id == tenant_id, tenant_filter(cu))
    t = (await db.execute(stmt.with_for_update() if lock else stmt)).scalar_one_or_none()
    if t is None:
        raise await deny_as_missing(db, cu, "Tenant", tenant_id, "Tenant")
    return t


async def _check_fields(db: AsyncSession, tenant_type: str, v: Dict[str, Any]) -> None:
    """BR-TEN-001 and the optional personal fields of FR-TEN-001."""
    s = await get_system_settings(db)
    if v.get("gender") and not s.collect_gender:
        raise unprocessable("FIELD_NOT_ENABLED", "Collecting gender is switched off in Settings")
    if v.get("date_of_birth") and not s.collect_date_of_birth:
        raise unprocessable("FIELD_NOT_ENABLED", "Collecting date of birth is switched off in Settings")
    if v.get("date_of_birth") and v["date_of_birth"] >= date.today():
        raise unprocessable("INVALID_DATE", "Date of birth must be in the past")
    if tenant_type == "BUSINESS" and not v.get("registration_no"):
        raise unprocessable("REGISTRATION_REQUIRED", "A business tenant needs its registration number", "អ្នកជួលជាអាជីវកម្មត្រូវមានលេខចុះបញ្ជី")
    if tenant_type == "INDIVIDUAL" and any(v.get(k) for k in ("registration_no", "trading_name_en", "trading_name_km")):
        raise unprocessable("BUSINESS_FIELDS_ONLY", "Trading name and registration number are for business tenants")
    if tenant_type == "BUSINESS" and (v.get("gender") or v.get("date_of_birth")):
        raise unprocessable("INDIVIDUAL_FIELDS_ONLY", "Gender and date of birth are for individual tenants")


async def _guard_duplicates(db: AsyncSession, cu: CurrentUser, matches: list, confirm: DuplicateConfirm) -> bool:
    """AT-TEN-01. Returns True when a suspected duplicate was confirmed."""
    if not matches:
        return False
    if not confirm.confirm_duplicate:
        raise conflict("POSSIBLE_DUPLICATE", "This tenant may already be registered", "អ្នកជួលនេះអាចបានចុះឈ្មោះរួចហើយ", {"matches": matches})
    if not cu.has_permission("tenants", "approve"):
        raise forbidden("A Property Manager must confirm a suspected duplicate", "APPROVAL_REQUIRED")
    if len((confirm.duplicate_reason or "").strip()) < 3:
        raise unprocessable("REASON_REQUIRED", "Give a reason for creating or keeping a possible duplicate")
    return True


def _require(cu: CurrentUser, module: str, action: str = "view") -> None:
    if not cu.has_permission(module, action):
        raise forbidden(f"You do not have permission '{module}.{action}'")


async def _identification(db: AsyncSession, tenant: Tenant, body: IdentificationBody, user_id: uuid.UUID) -> TenantIdentification:
    rec = TenantIdentification(
        tenant_id=tenant.id, id_type=body.id_type, number_enc=encrypt_text(body.id_number), number_hash=blind_index(body.id_number),
        number_masked=mask_number(body.id_number), issuing_country=body.issuing_country, expiry_date=body.expiry_date, created_by=user_id,
    )
    db.add(rec)
    return rec


async def _dup_check(db: AsyncSession, cu: CurrentUser, t: Tenant, **override: Any) -> list:
    """Check an existing tenant with some of its data replaced or extended."""
    contacts = (await db.execute(select(TenantContact.contact_type, TenantContact.value).where(TenantContact.tenant_id == t.id))).tuples().all()
    args: Dict[str, Any] = dict(contacts=list(contacts), id_numbers=[], name_en=t.name_en, name_km=t.name_km, date_of_birth=t.date_of_birth, registration_no=t.registration_no)
    args.update(override)
    return await find_duplicates(db, cu, t.company_id, (await get_system_settings(db)).duplicate_rules, exclude_id=t.id, **args)


async def _list_rows(db: AsyncSession, rows: list[Tenant], with_contact: bool) -> list[dict]:
    ids = [r.id for r in rows]
    phones: Dict[uuid.UUID, str] = {}
    if with_contact:
        q = select(TenantContact).where(TenantContact.tenant_id.in_(ids), TenantContact.contact_type == "PHONE").order_by(TenantContact.is_primary, TenantContact.created_at.desc())
        phones = {c.tenant_id: c.value for c in (await db.execute(q)).scalars()}  # the last one wins: primary first registered
    branches = dict((await db.execute(select(Branch.id, Branch.code).where(Branch.id.in_({r.branch_id for r in rows})))).tuples().all())
    return [
        {"id": str(r.id), "tenant_code": r.tenant_code, "tenant_type": r.tenant_type, "name_en": r.name_en, "name_km": r.name_km,
         "branch_code": branches.get(r.branch_id), "status": r.status, "created_at": as_utc(r.created_at).isoformat(),
         **({"phone": phones.get(r.id)} if with_contact else {})}
        for r in rows
    ]


def _filters(cu: CurrentUser, q: Optional[str], status: Optional[str], tenant_type: Optional[str], branch_id: Optional[uuid.UUID]):
    stmt = select(Tenant).where(tenant_filter(cu))
    if q:
        conds = [c.ilike(like(q), escape="\\") for c in (Tenant.tenant_code, Tenant.name_en, Tenant.name_km, Tenant.trading_name_en)]
        digits = contact_key("PHONE", q)
        if cu.has_permission("tenant_details", "view") and len(digits) >= 5:
            conds.append(exists().where(TenantContact.tenant_id == Tenant.id, TenantContact.contact_type == "PHONE", TenantContact.value_key.like(f"%{digits}%")))
        stmt = stmt.where(or_(*conds))
    if status:
        stmt = stmt.where(Tenant.status == status)
    if tenant_type:
        stmt = stmt.where(Tenant.tenant_type == tenant_type)
    if branch_id:
        stmt = stmt.where(Tenant.branch_id == branch_id)
    return stmt


# ---------------------------------------------------------------------------------- register
@router.get("")
async def list_tenants(
    q: Optional[str] = None, status: Optional[str] = None, tenant_type: Optional[str] = None, branch_id: Optional[uuid.UUID] = None,
    sort: Optional[str] = None, page: int = 1, page_size: int = 25,
    cu: CurrentUser = Depends(require_permission("tenants", "view")), db: AsyncSession = Depends(get_db),
):
    stmt = apply_sort(_filters(cu, q, status, tenant_type, branch_id), Tenant, sort, ("tenant_code", "name_en", "status", "created_at"))
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok(await _list_rows(db, rows, cu.has_permission("tenant_details", "view")), page=page, page_size=page_size, total=total)


@router.get("/export")
async def export_tenants(
    q: Optional[str] = None, status: Optional[str] = None, tenant_type: Optional[str] = None, branch_id: Optional[uuid.UUID] = None,
    cu: CurrentUser = Depends(require_permission("tenants", "export")), db: AsyncSession = Depends(get_db),
):
    """TC-SEC-004: identification data is never part of this export."""
    rows = (await db.execute(_filters(cu, q, status, tenant_type, branch_id).order_by(Tenant.tenant_code).limit(20_000))).scalars().all()
    data = await _list_rows(db, rows, cu.has_permission("tenant_details", "view"))
    await log_export(db, cu, "TENANT_REGISTER", {"q": q, "status": status, "tenant_type": tenant_type, "branch_id": branch_id}, len(rows))
    await db.commit()
    body = render_excel_workbook(
        sheet_title="Tenants", headers=["Code", "Type", "Name (EN)", "Name (KM)", "Phone", "Branch", "Status"],
        rows=[[d["tenant_code"], d["tenant_type"], d["name_en"], d["name_km"] or "", d.get("phone") or "", d["branch_code"], d["status"]] for d in data],
    )
    return Response(body, media_type=XLSX, headers={"Content-Disposition": 'attachment; filename="tenants.xlsx"'})


@router.post("", status_code=201)
async def create_tenant(payload: TenantCreate, cu: CurrentUser = Depends(require_permission("tenants", "create")), db: AsyncSession = Depends(get_db)):
    branch = await scoped_branch(db, cu, payload.branch_id)
    if payload.identification:
        _require(cu, "tenant_sensitive", "update")
    fields = payload.model_dump(include={
        "tenant_type", "name_en", "name_km", "trading_name_en", "trading_name_km", "registration_no", "tax_identifier", "gender",
        "date_of_birth", "nationality", "preferred_lang"})
    await _check_fields(db, payload.tenant_type, fields)
    if not any(c.contact_type == "PHONE" for c in payload.contacts):
        raise unprocessable("PHONE_REQUIRED", "At least one phone number is required", "ត្រូវមានលេខទូរស័ព្ទយ៉ាងតិចមួយ")
    for rel in payload.relationships:
        if rel.related_tenant_id:
            await scoped_tenant(db, cu, rel.related_tenant_id)
    # Registrations of one company run one after the other, so two at once cannot miss each other as duplicates.
    company = (await db.execute(select(Company).where(Company.id == branch.company_id).with_for_update())).scalar_one()
    matches = await find_duplicates(
        db, cu, branch.company_id, (await get_system_settings(db)).duplicate_rules,
        contacts=[(c.contact_type, c.value) for c in payload.contacts],
        id_numbers=[payload.identification.id_number] if payload.identification else [],
        name_en=payload.name_en, name_km=payload.name_km, date_of_birth=payload.date_of_birth, registration_no=payload.registration_no,
    )
    confirmed = await _guard_duplicates(db, cu, matches, payload)

    t = Tenant(**fields, company_id=branch.company_id, branch_id=branch.id, tenant_code=await next_number(db, "TENANT", company, branch),
               name_key=name_key(payload.name_en), name_km_key=name_key(payload.name_km), created_by=cu.id)
    db.add(t)
    await db.flush()
    for c in payload.contacts:
        db.add(TenantContact(tenant_id=t.id, **c.model_dump(), value_key=contact_key(c.contact_type, c.value), created_by=cu.id))
    for a in payload.addresses:
        db.add(TenantAddress(tenant_id=t.id, **a.model_dump(), created_by=cu.id))
    for rel in payload.relationships:
        db.add(TenantRelationship(tenant_id=t.id, **rel.model_dump(), created_by=cu.id))
    if payload.identification:
        await _identification(db, t, payload.identification, cu.id)
    await audit(db, cu, "tenant.created", "Tenant", t.id, new={"tenant_code": t.tenant_code, **fields})
    if confirmed:
        await audit(db, cu, "tenant.duplicate_confirmed", "Tenant", t.id, new={"matches": [m["tenant_code"] for m in matches]}, reason=payload.duplicate_reason)
    await db.commit()
    return ok({"id": str(t.id), "tenant_code": t.tenant_code, "status": t.status})


# ---------------------------------------------------------------------------------- profile
@router.get("/{tenant_id}")
async def get_tenant(tenant_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("tenants", "view")), db: AsyncSession = Depends(get_db)):
    """Only sections the user may see are present in the response (AT-TEN-02)."""
    t = await scoped_tenant(db, cu, tenant_id)
    out = (await _list_rows(db, [t], False))[0]
    out |= {"trading_name_en": t.trading_name_en, "trading_name_km": t.trading_name_km, "preferred_lang": t.preferred_lang,
            "row_version": t.row_version, "branch_id": str(t.branch_id), "company_id": str(t.company_id)}

    async def rows(model, *exclude):
        return [row(r, *exclude) for r in (await db.execute(select(model).where(model.tenant_id == t.id).order_by(model.created_at))).scalars()]

    if cu.has_permission("tenant_details", "view"):
        out |= {"registration_no": t.registration_no, "tax_identifier": t.tax_identifier, "gender": t.gender, "nationality": t.nationality,
                "date_of_birth": t.date_of_birth.isoformat() if t.date_of_birth else None,
                "contacts": await rows(TenantContact, "value_key"), "addresses": await rows(TenantAddress), "relationships": await rows(TenantRelationship)}
    if cu.has_permission("tenant_sensitive", "view"):
        out["identifications"] = await rows(TenantIdentification, "number_enc", "number_hash")
        await audit(db, cu, "tenant.sensitive_viewed", "Tenant", t.id)
    if cu.has_permission("tenant_notes", "view"):
        names = dict((await db.execute(select(User.id, User.username))).tuples().all())
        notes = (await db.execute(select(TenantNote).where(TenantNote.tenant_id == t.id).order_by(TenantNote.note_date.desc(), TenantNote.created_at.desc()))).scalars()
        out["notes"] = [{**row(n), "author": names.get(n.created_by)} for n in notes]
    await db.commit()
    return ok(out)


@router.patch("/{tenant_id}")
async def update_tenant(tenant_id: uuid.UUID, payload: TenantUpdate, request: Request, cu: CurrentUser = Depends(require_permission("tenants", "update")), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id, lock=True)
    check_version(request, t)
    values = payload.model_dump(exclude_unset=True, exclude={"confirm_duplicate", "duplicate_reason"})
    merged = {k: values.get(k, getattr(t, k)) for k in ("registration_no", "trading_name_en", "trading_name_km", "name_en", "name_km", "date_of_birth")}
    await _check_fields(db, t.tenant_type, {**merged, "gender": values.get("gender"), "date_of_birth": values.get("date_of_birth")})
    confirmed = False
    if any(merged[k] != getattr(t, k) for k in ("registration_no", "name_en", "name_km", "date_of_birth")):
        matches = await _dup_check(db, cu, t, contacts=[], **{k: merged[k] for k in ("registration_no", "name_en", "name_km", "date_of_birth")})
        confirmed = await _guard_duplicates(db, cu, matches, payload)
    old, new = apply_changes(t, values)
    t.name_key, t.name_km_key = name_key(t.name_en), name_key(t.name_km)
    await audit(db, cu, "tenant.updated", "Tenant", t.id, old=old, new=new)
    if confirmed:
        await audit(db, cu, "tenant.duplicate_confirmed", "Tenant", t.id, reason=payload.duplicate_reason)
    await db.commit()
    return ok({"id": str(t.id), "row_version": t.row_version})


@router.post("/{tenant_id}/status")
async def change_status(tenant_id: uuid.UUID, payload: StatusBody, cu: CurrentUser = Depends(require_permission("tenants", "approve")), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id, lock=True)
    if payload.to_status == "UNFLAG":
        if t.status != "FLAGGED":
            raise conflict("INVALID_STATE_TRANSITION", "The tenant is not flagged")
        target = t.status_before_flag or "PROSPECT"
    else:
        target = payload.to_status
        if t.status == "FLAGGED":
            raise conflict("INVALID_STATE_TRANSITION", "Remove the flag first")
        assert_transition(TRANSITIONS, t.status, target, "Tenant")
    if target == "INACTIVE" and t.status != "FLAGGED":
        blockers = await open_obligations(db, t.id)
        if blockers:
            raise conflict("TENANT_HAS_OBLIGATIONS", "The tenant still has open agreements, balances or deposits", details={"reasons": blockers})
    old = t.status
    t.status_before_flag = old if target == "FLAGGED" else None
    t.status = target
    t.row_version += 1
    await audit(db, cu, "tenant.status_changed", "Tenant", t.id, old={"status": old}, new={"status": target}, reason=payload.reason)
    await db.commit()
    return ok({"id": str(t.id), "status": t.status})


@router.get("/{tenant_id}/history")
async def tenant_history(tenant_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("tenants", "view")), db: AsyncSession = Depends(get_db)):
    """FR-TEN-010, each part only for who may see it."""
    await scoped_tenant(db, cu, tenant_id)
    out = []
    if cu.has_permission("agreements", "view"):
        q = (select(RentalAgreement, AgreementTenant.role, Property).join(AgreementTenant, AgreementTenant.agreement_id == RentalAgreement.id).join(Property, Property.id == RentalAgreement.property_id)
             .where(AgreementTenant.tenant_id == tenant_id, cu.property_filter()).order_by(RentalAgreement.start_date.desc()))
        found = (await db.execute(q)).all()
        units: Dict[uuid.UUID, list] = {}
        for aid, code in (await db.execute(select(AgreementUnit.agreement_id, RentableUnit.code).join(RentableUnit, RentableUnit.id == AgreementUnit.unit_id).where(AgreementUnit.agreement_id.in_([a.id for a, _, _ in found])).order_by(RentableUnit.code))).all():
            units.setdefault(aid, []).append(code)
        out = [{"id": str(a.id), "agreement_no": a.agreement_no, "agreement_type": a.agreement_type, "status": a.status, "role": role, "property_code": p.code, "units": units.get(a.id, []),
                "start_date": a.start_date.isoformat(), "end_date": a.end_date.isoformat() if a.end_date else None} for a, role, p in found]
    mine = select(Property.id).where(cu.property_filter())

    async def last(model, module: str, columns: tuple[str, ...], order) -> list:
        if not cu.has_permission(module, "view"):
            return []
        rows = (await db.execute(select(model).where(model.tenant_id == tenant_id, model.property_id.in_(mine)).order_by(order.desc()).limit(50))).scalars()
        return [{k: v for k, v in row(r).items() if k in columns} for r in rows]

    return ok({"agreements": out,
               "invoices": await last(Invoice, "invoices", ("id", "invoice_no", "invoice_type", "status", "issue_date", "due_date", "total", "outstanding", "currency"), Invoice.created_at),
               "payments": await last(Payment, "payments", ("id", "payment_no", "payment_date", "method", "amount", "currency", "status"), Payment.created_at),
               "deposits": await last(SecurityDeposit, "deposits", ("id", "agreement_id", "required", "balance", "currency", "status"), SecurityDeposit.created_at)})


# ---------------------------------------------------------------------------------- contacts, addresses, IDs, relationships, notes
async def _child(db: AsyncSession, cu: CurrentUser, tenant_id: uuid.UUID, model, child_id: uuid.UUID):
    t = await scoped_tenant(db, cu, tenant_id)
    c = (await db.execute(select(model).where(model.id == child_id, model.tenant_id == t.id))).scalar_one_or_none()
    if c is None:
        raise not_found("Record")
    return t, c


class ContactAdd(ContactBody, DuplicateConfirm):
    pass


class IdentificationAdd(IdentificationBody, DuplicateConfirm):
    pass


async def _edit_details(cu: CurrentUser = Depends(require_permission("tenant_details", "update"))) -> CurrentUser:
    return cu


@router.post("/{tenant_id}/contacts", status_code=201)
async def add_contact(tenant_id: uuid.UUID, payload: ContactAdd, cu: CurrentUser = Depends(_edit_details), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id, lock=True)
    matches = await find_duplicates(db, cu, t.company_id, {"PHONE", "EMAIL"} & set((await get_system_settings(db)).duplicate_rules),
                                    contacts=[(payload.contact_type, payload.value)], id_numbers=[], name_en=t.name_en, name_km=None,
                                    date_of_birth=None, registration_no=None, exclude_id=t.id)
    confirmed = await _guard_duplicates(db, cu, matches, payload)
    if payload.is_primary:
        for c in (await db.execute(select(TenantContact).where(TenantContact.tenant_id == t.id, TenantContact.contact_type == payload.contact_type))).scalars():
            c.is_primary = False
    values = payload.model_dump(exclude={"confirm_duplicate", "duplicate_reason"})
    c = TenantContact(tenant_id=t.id, **values, value_key=contact_key(payload.contact_type, payload.value), created_by=cu.id)
    db.add(c)
    await audit(db, cu, "tenant.contact_added", "Tenant", t.id, new=values, reason=payload.duplicate_reason if confirmed else None)
    await db.commit()
    return ok(row(c, "value_key"))


@router.delete("/{tenant_id}/contacts/{child_id}")
async def remove_contact(tenant_id: uuid.UUID, child_id: uuid.UUID, cu: CurrentUser = Depends(_edit_details), db: AsyncSession = Depends(get_db)):
    t, c = await _child(db, cu, tenant_id, TenantContact, child_id)
    if c.contact_type == "PHONE":
        phones = (await db.execute(select(TenantContact.id).where(TenantContact.tenant_id == t.id, TenantContact.contact_type == "PHONE"))).scalars().all()
        if len(phones) < 2:
            raise conflict("PHONE_REQUIRED", "At least one phone number is required", "ត្រូវមានលេខទូរស័ព្ទយ៉ាងតិចមួយ")
    await audit(db, cu, "tenant.contact_removed", "Tenant", t.id, old=row(c, "value_key"))
    await db.delete(c)
    await db.commit()
    return ok({"removed": True})


@router.post("/{tenant_id}/addresses", status_code=201)
async def add_address(tenant_id: uuid.UUID, payload: AddressBody, cu: CurrentUser = Depends(_edit_details), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id)
    a = TenantAddress(tenant_id=t.id, **payload.model_dump(), created_by=cu.id)
    db.add(a)
    await audit(db, cu, "tenant.address_added", "Tenant", t.id, new=payload.model_dump())
    await db.commit()
    return ok(row(a))


@router.delete("/{tenant_id}/addresses/{child_id}")
async def remove_address(tenant_id: uuid.UUID, child_id: uuid.UUID, cu: CurrentUser = Depends(_edit_details), db: AsyncSession = Depends(get_db)):
    t, a = await _child(db, cu, tenant_id, TenantAddress, child_id)
    await audit(db, cu, "tenant.address_removed", "Tenant", t.id, old=row(a))
    await db.delete(a)
    await db.commit()
    return ok({"removed": True})


@router.post("/{tenant_id}/relationships", status_code=201)
async def add_relationship(tenant_id: uuid.UUID, payload: RelationshipBody, cu: CurrentUser = Depends(_edit_details), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id)
    if payload.related_tenant_id == t.id:
        raise unprocessable("SELF_RELATIONSHIP", "A tenant cannot be related to itself")
    if payload.related_tenant_id:
        await scoped_tenant(db, cu, payload.related_tenant_id)
    r = TenantRelationship(tenant_id=t.id, **payload.model_dump(), created_by=cu.id)
    db.add(r)
    await audit(db, cu, "tenant.relationship_added", "Tenant", t.id, new=payload.model_dump())
    await db.commit()
    return ok(row(r))


@router.delete("/{tenant_id}/relationships/{child_id}")
async def remove_relationship(tenant_id: uuid.UUID, child_id: uuid.UUID, cu: CurrentUser = Depends(_edit_details), db: AsyncSession = Depends(get_db)):
    t, r = await _child(db, cu, tenant_id, TenantRelationship, child_id)
    await audit(db, cu, "tenant.relationship_removed", "Tenant", t.id, old=row(r))
    await db.delete(r)
    await db.commit()
    return ok({"removed": True})


@router.post("/{tenant_id}/identifications", status_code=201)
async def add_identification(tenant_id: uuid.UUID, payload: IdentificationAdd, cu: CurrentUser = Depends(require_permission("tenant_sensitive", "update")), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id, lock=True)
    rules = {"IDENTIFICATION"} & set((await get_system_settings(db)).duplicate_rules)
    matches = await find_duplicates(db, cu, t.company_id, rules, contacts=[], id_numbers=[payload.id_number], name_en=t.name_en, name_km=None,
                                    date_of_birth=None, registration_no=None, exclude_id=t.id)
    confirmed = await _guard_duplicates(db, cu, matches, payload)
    rec = await _identification(db, t, payload, cu.id)
    await audit(db, cu, "tenant.identification_added", "Tenant", t.id, new={"id_type": rec.id_type, "number_masked": rec.number_masked},
                reason=payload.duplicate_reason if confirmed else None)
    await db.commit()
    return ok(row(rec, "number_enc", "number_hash"))


@router.post("/{tenant_id}/identifications/{child_id}/reveal")
async def reveal_identification(tenant_id: uuid.UUID, child_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("tenant_sensitive", "view")), db: AsyncSession = Depends(get_db)):
    """The full number is shown only on request, and every request is logged (BR-SEC-004, NFR-SEC-008)."""
    t, rec = await _child(db, cu, tenant_id, TenantIdentification, child_id)
    await audit(db, cu, "tenant.identification_revealed", "Tenant", t.id, new={"id_type": rec.id_type, "number_masked": rec.number_masked})
    await db.commit()
    return ok({"id_number": decrypt_text(rec.number_enc)})


@router.delete("/{tenant_id}/identifications/{child_id}")
async def remove_identification(tenant_id: uuid.UUID, child_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("tenant_sensitive", "update")), db: AsyncSession = Depends(get_db)):
    t, rec = await _child(db, cu, tenant_id, TenantIdentification, child_id)
    await audit(db, cu, "tenant.identification_removed", "Tenant", t.id, old={"id_type": rec.id_type, "number_masked": rec.number_masked})
    await db.delete(rec)
    await db.commit()
    return ok({"removed": True})


@router.post("/{tenant_id}/notes", status_code=201)
async def add_note(tenant_id: uuid.UUID, payload: NoteBody, cu: CurrentUser = Depends(require_permission("tenant_notes", "create")), db: AsyncSession = Depends(get_db)):
    t = await scoped_tenant(db, cu, tenant_id)
    n = TenantNote(tenant_id=t.id, **payload.model_dump(), created_by=cu.id)
    db.add(n)
    # Notes are restricted, so the text stays out of the audit trail.
    await audit(db, cu, "tenant.note_added", "Tenant", t.id, new={"kind": n.kind, "category": n.category})
    await db.commit()
    return ok(row(n))


@router.post("/{tenant_id}/notes/{child_id}/status")
async def change_note_status(tenant_id: uuid.UUID, child_id: uuid.UUID, payload: NoteStatusBody, cu: CurrentUser = Depends(require_permission("tenant_notes", "update")), db: AsyncSession = Depends(get_db)):
    t, n = await _child(db, cu, tenant_id, TenantNote, child_id)
    old, n.status = n.status, payload.status
    await audit(db, cu, "tenant.note_status_changed", "Tenant", t.id, old={"status": old}, new={"status": n.status, "note_id": n.id})
    await db.commit()
    return ok(row(n))
