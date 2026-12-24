"""Companies, branches, exchange rates and /settings/* configuration (FR-ORG-001..010)."""
import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, List, Literal, Optional
from fastapi import APIRouter, Depends, Request
from pydantic import EmailStr, Field, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, require_permission
from app.core.exceptions import bad_request, conflict, forbidden, not_found, unprocessable
from app.models.auth import Role, User, UserPropertyAccess, UserRole
from app.models.org import (
    DUPLICATE_RULES, Branch, Company, Currency, DocumentSequence, DocumentTemplate, ExchangeRate, FeeCode, RentalTermDefault, TaxCode,
)
from app.models.property import Property
from app.schemas.common import Address, Code, Phone, StrictModel, ok
from app.services.common import apply_changes, assert_transition, audit, check_version, deny_as_missing, get_system_settings, json_safe, row
from app.services.numbering import create_default_sequences, render, validate_pattern
from app.services.options import all_options, option, set_option
from app.services.posting import ensure_accounts

router = APIRouter(tags=["Organisation & Configuration"])
Cur = Field(..., pattern=r"^[A-Z]{3}$")


# ---------------------------------------------------------------------------------- schemas
class CompanyBase(StrictModel):
    legal_name_km: Optional[str] = Field(default=None, max_length=150)
    trading_name_en: Optional[str] = Field(default=None, max_length=150)
    trading_name_km: Optional[str] = Field(default=None, max_length=150)
    registration_no: Optional[str] = Field(default=None, max_length=50)
    tax_identifier: Optional[str] = Field(default=None, max_length=50)
    address: Address = Field(default_factory=Address)
    phone: Optional[Phone] = None
    email: Optional[EmailStr] = None
    fiscal_year_start_month: int = Field(default=1, ge=1, le=12)


class CompanyCreate(CompanyBase):
    code: Code
    legal_name_en: str = Field(..., min_length=2, max_length=150)
    base_currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    accounting_currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")


class CompanyUpdate(CompanyBase):
    legal_name_en: str = Field(default="", min_length=2, max_length=150)
    is_active: bool = True


class BranchCreate(StrictModel):
    company_id: uuid.UUID
    code: Code
    name_en: str = Field(..., min_length=2, max_length=120)
    name_km: Optional[str] = Field(default=None, max_length=120)
    address: Address = Field(default_factory=Address)
    phone: Optional[Phone] = None
    manager_user_id: Optional[uuid.UUID] = None


class BranchUpdate(StrictModel):
    name_en: str = Field(default="", min_length=2, max_length=120)
    name_km: Optional[str] = Field(default=None, max_length=120)
    address: Address = Field(default_factory=Address)
    phone: Optional[Phone] = None
    manager_user_id: Optional[uuid.UUID] = None
    is_active: bool = True


class CurrencyBody(StrictModel):
    code: str = Cur
    name_en: str = Field(..., min_length=2, max_length=60)
    name_km: Optional[str] = Field(default=None, max_length=60)
    symbol: str = Field(..., min_length=1, max_length=5)
    minor_units: int = Field(..., ge=0, le=4)
    cash_rounding: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)
    is_active: bool = True


class RateBody(StrictModel):
    company_id: uuid.UUID
    from_currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    to_currency: str = Field(default="KHR", pattern=r"^[A-Z]{3}$")
    rate: Decimal = Field(..., gt=0, max_digits=18, decimal_places=6)
    effective_date: date
    source: str = Field(..., min_length=2, max_length=100)


class SequenceBody(StrictModel):
    pattern: str = Field(..., min_length=7, max_length=60)


class TaxBody(StrictModel):
    company_id: uuid.UUID
    code: Code
    name_en: str = Field(..., min_length=2, max_length=100)
    name_km: Optional[str] = Field(default=None, max_length=100)
    rate_pct: Decimal = Field(..., ge=0, le=100, max_digits=9, decimal_places=6)
    tax_base: str = Field(..., min_length=2, max_length=100)
    is_inclusive: bool = False
    effective_from: date
    effective_to: Optional[date] = None
    verification_reference: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _dates(self):
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("The end date is before the start date")
        return self


class FeeBody(StrictModel):
    company_id: uuid.UUID
    code: Code
    name_en: str = Field(..., min_length=2, max_length=100)
    name_km: Optional[str] = Field(default=None, max_length=100)
    default_amount: Optional[Decimal] = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    is_active: bool = True


class TemplateBody(StrictModel):
    company_id: uuid.UUID
    template_type: Literal["AGREEMENT", "INVOICE", "RECEIPT", "CREDIT_NOTE", "DEPOSIT_STATEMENT", "NOTICE"]
    language: Literal["EN", "KM", "BILINGUAL"]
    name: str = Field(..., min_length=2, max_length=120)
    body: str = Field(..., min_length=5, max_length=100_000)


class LateFeeRule(StrictModel):
    """Values are contract terms the business enters; none is suggested (CN-6)."""

    method: Literal["FIXED", "PERCENT"]
    value: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)
    cap: Optional[Decimal] = Field(default=None, gt=0, max_digits=18, decimal_places=2)


class RentalDefaultsBody(StrictModel):
    company_id: uuid.UUID
    property_id: Optional[uuid.UUID] = None
    due_day: int = Field(..., ge=1, le=31)
    grace_days: int = Field(..., ge=0, le=60)
    notice_days: int = Field(..., ge=0, le=365)
    proration_method: Literal["ACTUAL_DAYS", "DAYS_30", "DAILY_RATE"]
    late_fee_rule: Optional[LateFeeRule] = None


class SettingsUpdate(StrictModel):
    default_lang: Optional[Literal["en", "km"]] = None
    date_format: Optional[Literal["DD/MM/YYYY", "YYYY-MM-DD", "DD-MM-YYYY"]] = None
    number_format: Optional[Literal["1,234.56", "1.234,56"]] = None
    timezone: Optional[Literal["Asia/Phnom_Penh"]] = None
    collect_gender: Optional[bool] = None
    collect_date_of_birth: Optional[bool] = None
    duplicate_rules: Optional[List[Literal[DUPLICATE_RULES]]] = None  # type: ignore[valid-type]
    max_upload_mb: Optional[int] = Field(default=None, ge=1, le=20)
    business_hours_start: Optional[int] = Field(default=None, ge=0, le=23)
    business_hours_end: Optional[int] = Field(default=None, ge=1, le=24)
    reduced_sod_mode: Optional[bool] = None


# ---------------------------------------------------------------------------------- helpers
async def scoped_company(db: AsyncSession, cu: CurrentUser, company_id: uuid.UUID, lock: bool = False) -> Company:
    stmt = select(Company).where(Company.id == company_id, cu.company_filter())
    c = (await db.execute(stmt.with_for_update() if lock else stmt)).scalar_one_or_none()
    if c is None:
        raise await deny_as_missing(db, cu, "Company", company_id, "Company")
    return c


async def scoped_branch(db: AsyncSession, cu: CurrentUser, branch_id: uuid.UUID, lock: bool = False) -> Branch:
    stmt = select(Branch).where(Branch.id == branch_id, cu.branch_filter())
    b = (await db.execute(stmt.with_for_update() if lock else stmt)).scalar_one_or_none()
    if b is None:
        raise await deny_as_missing(db, cu, "Branch", branch_id, "Branch")
    return b


async def check_user(db: AsyncSession, user_id: Optional[uuid.UUID]) -> None:
    if user_id and not (await db.execute(select(User.id).where(User.id == user_id, User.status != "INACTIVE"))).first():
        raise unprocessable("INVALID_MANAGER", "The selected manager is not an active user")


async def check_currency(db: AsyncSession, *codes: str) -> None:
    known = set((await db.execute(select(Currency.code).where(Currency.is_active.is_(True)))).scalars())
    if set(codes) - known:
        raise unprocessable("UNKNOWN_CURRENCY", f"Unknown or inactive currency: {', '.join(sorted(set(codes) - known))}")


def company_ids(cu: CurrentUser):
    return select(Company.id).where(cu.company_filter())


# ---------------------------------------------------------------------------------- companies & branches
@router.get("/companies")
async def list_companies(cu: CurrentUser = Depends(require_permission("org", "view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Company).where(cu.company_filter()).order_by(Company.code))).scalars().all()
    return ok([row(r) for r in rows], total=len(rows))


@router.post("/companies", status_code=201)
async def create_company(payload: CompanyCreate, cu: CurrentUser = Depends(require_permission("org", "create")), db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(Company.id).where(Company.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", "Company code already exists", "លេខកូដក្រុមហ៊ុនមានរួចហើយ")
    await check_currency(db, payload.base_currency, payload.accounting_currency)
    c = Company(**payload.model_dump(), created_by=cu.id)
    db.add(c)
    await db.flush()
    # The creator must be able to finish the setup of the new company. Owners and administrators
    # made by app.cli before any company existed get the first one; later companies are granted by hand.
    members = {cu.id}
    if not (await db.execute(select(Company.id).where(Company.id != c.id))).first():
        members |= set((await db.execute(select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
            Role.code.in_(("OWNER", "SYSADMIN")), UserRole.status == "ACTIVE"))).scalars())
    db.add_all(UserPropertyAccess(user_id=uid, scope_type="COMPANY", scope_id=c.id) for uid in members)
    db.add(RentalTermDefault(company_id=c.id, created_by=cu.id))
    await create_default_sequences(db, c.id, cu.id)
    await ensure_accounts(db, c.id)
    await audit(db, cu, "company.created", "Company", c.id, new=payload.model_dump())
    await db.commit()
    return ok(row(c))


@router.patch("/companies/{company_id}")
async def update_company(company_id: uuid.UUID, payload: CompanyUpdate, request: Request, cu: CurrentUser = Depends(require_permission("org", "update")), db: AsyncSession = Depends(get_db)):
    c = await scoped_company(db, cu, company_id, lock=True)
    check_version(request, c)
    old, new = apply_changes(c, payload.model_dump(exclude_unset=True))
    await audit(db, cu, "company.updated", "Company", c.id, old=old, new=new)
    await db.commit()
    return ok(row(c))


@router.get("/branches")
async def list_branches(company_id: Optional[uuid.UUID] = None, include_inactive: bool = False, cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Any signed-in user may list the branches in their own scope (branch switcher, forms)."""
    stmt = select(Branch, func.count(Property.id)).outerjoin(Property, Property.branch_id == Branch.id).where(cu.branch_filter()).group_by(Branch.id).order_by(Branch.code)
    if company_id:
        stmt = stmt.where(Branch.company_id == company_id)
    if not include_inactive:
        stmt = stmt.where(Branch.is_active.is_(True))
    return ok([{**row(b), "property_count": n} for b, n in (await db.execute(stmt)).all()])


@router.post("/branches", status_code=201)
async def create_branch(payload: BranchCreate, cu: CurrentUser = Depends(require_permission("org", "create")), db: AsyncSession = Depends(get_db)):
    if payload.company_id not in cu.scopes["COMPANY"]:
        raise await deny_as_missing(db, cu, "Company", payload.company_id, "Company")
    if (await db.execute(select(Branch.id).where(Branch.company_id == payload.company_id, Branch.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", "Branch code already exists in this company", "លេខកូដសាខាមានរួចហើយ")
    await check_user(db, payload.manager_user_id)
    b = Branch(**payload.model_dump(), created_by=cu.id)
    db.add(b)
    await audit(db, cu, "branch.created", "Branch", b.id, new=payload.model_dump())
    await db.commit()
    return ok(row(b))


@router.patch("/branches/{branch_id}")
async def update_branch(branch_id: uuid.UUID, payload: BranchUpdate, request: Request, cu: CurrentUser = Depends(require_permission("org", "update")), db: AsyncSession = Depends(get_db)):
    b = await scoped_branch(db, cu, branch_id, lock=True)
    check_version(request, b)
    values = payload.model_dump(exclude_unset=True)
    await check_user(db, values.get("manager_user_id"))
    if values.get("is_active") is False and b.is_active:
        open_props = (await db.execute(select(func.count(Property.id)).where(Property.branch_id == b.id, Property.status == "ACTIVE"))).scalar()
        if open_props:
            raise conflict("BRANCH_HAS_PROPERTIES", f"Move or close the {open_props} active properties of this branch first")
    old, new = apply_changes(b, values)
    await audit(db, cu, "branch.updated", "Branch", b.id, old=old, new=new)
    await db.commit()
    return ok(row(b))


# ---------------------------------------------------------------------------------- currencies & rates
@router.get("/settings/currencies")
async def list_currencies(cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return ok([row(r) for r in (await db.execute(select(Currency).order_by(Currency.code.desc()))).scalars()])


@router.put("/settings/currencies")
async def save_currency(payload: CurrencyBody, cu: CurrentUser = Depends(require_permission("finance_settings", "update")), db: AsyncSession = Depends(get_db)):
    c = (await db.execute(select(Currency).where(Currency.code == payload.code))).scalar_one_or_none()
    if c is None:
        c = Currency(**payload.model_dump(), created_by=cu.id)
        db.add(c)
        old, new = None, payload.model_dump()
    else:
        old, new = apply_changes(c, payload.model_dump())
    await audit(db, cu, "currency.saved", "Currency", c.id, old=old, new=new)
    await db.commit()
    return ok(row(c))


async def rate_on(db: AsyncSession, company_id: uuid.UUID, from_cur: str, to_cur: str, on: date) -> Optional[ExchangeRate]:
    """The rate for a transaction date. Transactions copy the value (AT-ORG-01), so later rates never change them."""
    return (
        await db.execute(
            select(ExchangeRate).where(ExchangeRate.company_id == company_id, ExchangeRate.from_currency == from_cur,
                                       ExchangeRate.to_currency == to_cur, ExchangeRate.effective_date <= on)
            .order_by(ExchangeRate.effective_date.desc(), ExchangeRate.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()


@router.get("/exchange-rates")
async def list_rates(cu: CurrentUser = Depends(require_permission("finance_settings", "view")), db: AsyncSession = Depends(get_db)):
    q = (select(ExchangeRate, User.username).outerjoin(User, User.id == ExchangeRate.created_by).where(ExchangeRate.company_id.in_(company_ids(cu)))
         .order_by(ExchangeRate.effective_date.desc(), ExchangeRate.created_at.desc()).limit(500))
    return ok([{**row(r), "entered_by": name} for r, name in (await db.execute(q)).all()])


@router.get("/exchange-rates/current")
async def current_rate(company_id: uuid.UUID, on: Optional[date] = None, from_currency: str = "USD", to_currency: str = "KHR",
                       cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await scoped_company(db, cu, company_id)
    r = await rate_on(db, company_id, from_currency, to_currency, on or date.today())
    return ok(row(r) if r else None)


@router.post("/exchange-rates", status_code=201)
async def add_rate(payload: RateBody, cu: CurrentUser = Depends(require_permission("finance_settings", "create")), db: AsyncSession = Depends(get_db)):
    await scoped_company(db, cu, payload.company_id)
    if payload.from_currency == payload.to_currency:
        raise unprocessable("SAME_CURRENCY", "Choose two different currencies")
    await check_currency(db, payload.from_currency, payload.to_currency)
    r = ExchangeRate(**payload.model_dump(), created_by=cu.id)
    db.add(r)
    await audit(db, cu, "exchange_rate.entered", "ExchangeRate", r.id, new=payload.model_dump())
    await db.commit()
    return ok(row(r))


# ---------------------------------------------------------------------------------- numbering
@router.get("/settings/sequences")
async def list_sequences(company_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("settings", "view")), db: AsyncSession = Depends(get_db)):
    c = await scoped_company(db, cu, company_id)
    rows = (await db.execute(select(DocumentSequence).where(DocumentSequence.company_id == company_id).order_by(DocumentSequence.doc_type, DocumentSequence.version.desc()))).scalars()
    sample = {"COMPANY": c.code, "BRANCH": "PP1", "PROPERTY": "P-01", "YYYY": f"{date.today():%Y}", "YY": f"{date.today():%y}"}
    return ok([{**row(r), "example": render(r.pattern, sample, 1)} for r in rows])


@router.put("/settings/sequences/{sequence_id}")
async def change_sequence(sequence_id: uuid.UUID, payload: SequenceBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    """A new pattern starts a new version; numbers already issued stay as they are."""
    seq = (await db.execute(select(DocumentSequence).where(DocumentSequence.id == sequence_id, DocumentSequence.company_id.in_(company_ids(cu))).with_for_update())).scalar_one_or_none()
    if seq is None:
        raise not_found("Numbering sequence")
    if not seq.is_active:
        raise conflict("INVALID_STATE_TRANSITION", "Only the active version can be changed")
    validate_pattern(payload.pattern)
    if payload.pattern == seq.pattern:
        return ok(row(seq))
    seq.is_active = False
    new = DocumentSequence(company_id=seq.company_id, doc_type=seq.doc_type, pattern=payload.pattern, version=seq.version + 1, created_by=cu.id)
    db.add(new)
    await audit(db, cu, "sequence.changed", "DocumentSequence", new.id, old={"pattern": seq.pattern}, new={"pattern": new.pattern, "version": new.version})
    await db.commit()
    return ok(row(new))


# ---------------------------------------------------------------------------------- tax & fee codes
TAX_TRANSITIONS = {"DRAFT": ["ACTIVE"], "ACTIVE": ["INACTIVE"], "INACTIVE": ["ACTIVE"]}


async def _tax(db: AsyncSession, cu: CurrentUser, tax_id: uuid.UUID) -> TaxCode:
    t = (await db.execute(select(TaxCode).where(TaxCode.id == tax_id, TaxCode.company_id.in_(company_ids(cu))).with_for_update())).scalar_one_or_none()
    if t is None:
        raise not_found("Tax code")
    return t


@router.get("/settings/tax-codes")
async def list_tax_codes(cu: CurrentUser = Depends(require_permission("finance_settings", "view")), db: AsyncSession = Depends(get_db)):
    return ok([row(r) for r in (await db.execute(select(TaxCode).where(TaxCode.company_id.in_(company_ids(cu))).order_by(TaxCode.code))).scalars()])


@router.post("/settings/tax-codes", status_code=201)
async def create_tax_code(payload: TaxBody, cu: CurrentUser = Depends(require_permission("finance_settings", "create")), db: AsyncSession = Depends(get_db)):
    await scoped_company(db, cu, payload.company_id)
    if (await db.execute(select(TaxCode.id).where(TaxCode.company_id == payload.company_id, TaxCode.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", "Tax code already exists")
    t = TaxCode(**payload.model_dump(), created_by=cu.id)
    db.add(t)
    await audit(db, cu, "tax_code.created", "TaxCode", t.id, new=payload.model_dump())
    await db.commit()
    return ok(row(t))


@router.put("/settings/tax-codes/{tax_id}")
async def update_tax_code(tax_id: uuid.UUID, payload: TaxBody, cu: CurrentUser = Depends(require_permission("finance_settings", "update")), db: AsyncSession = Depends(get_db)):
    t = await _tax(db, cu, tax_id)
    if t.status != "DRAFT":
        raise conflict("INVALID_STATE_TRANSITION", "Only a draft can be edited. Deactivate this code and create a new one.")
    if payload.company_id != t.company_id or payload.code != t.code:
        raise unprocessable("READ_ONLY_FIELD", "Company and code cannot be changed")
    old, new = apply_changes(t, payload.model_dump())
    await audit(db, cu, "tax_code.updated", "TaxCode", t.id, old=old, new=new)
    await db.commit()
    return ok(row(t))


@router.post("/settings/tax-codes/{tax_id}/{action}")
async def change_tax_status(tax_id: uuid.UUID, action: Literal["activate", "deactivate"], cu: CurrentUser = Depends(require_permission("finance_settings", "update")), db: AsyncSession = Depends(get_db)):
    t = await _tax(db, cu, tax_id)
    target = "ACTIVE" if action == "activate" else "INACTIVE"
    assert_transition(TAX_TRANSITIONS, t.status, target, "Tax code")
    if target == "ACTIVE" and not (t.verification_reference or "").strip():  # BR-BILL-008, AT-ORG-02
        raise unprocessable("VERIFICATION_REQUIRED", "Enter the verification reference before activating this tax code", "ត្រូវបញ្ចូលឯកសារយោងផ្ទៀងផ្ទាត់ជាមុនសិន")
    old, t.status = t.status, target
    await audit(db, cu, f"tax_code.{action}d", "TaxCode", t.id, old={"status": old}, new={"status": target, "rate_pct": t.rate_pct, "verification_reference": t.verification_reference})
    await db.commit()
    return ok(row(t))


@router.get("/settings/fee-codes")
async def list_fee_codes(cu: CurrentUser = Depends(require_permission("finance_settings", "view")), db: AsyncSession = Depends(get_db)):
    return ok([row(r) for r in (await db.execute(select(FeeCode).where(FeeCode.company_id.in_(company_ids(cu))).order_by(FeeCode.code))).scalars()])


@router.put("/settings/fee-codes")
async def save_fee_code(payload: FeeBody, cu: CurrentUser = Depends(require_permission("finance_settings", "update")), db: AsyncSession = Depends(get_db)):
    await scoped_company(db, cu, payload.company_id)
    await check_currency(db, payload.currency)
    f = (await db.execute(select(FeeCode).where(FeeCode.company_id == payload.company_id, FeeCode.code == payload.code))).scalar_one_or_none()
    if f is None:
        f = FeeCode(**payload.model_dump(), created_by=cu.id)
        db.add(f)
        old, new = None, payload.model_dump()
    else:
        old, new = apply_changes(f, payload.model_dump())
    await audit(db, cu, "fee_code.saved", "FeeCode", f.id, old=old, new=new)
    await db.commit()
    return ok(row(f))


# ---------------------------------------------------------------------------------- templates
PLACEHOLDERS = {
    "company_name", "company_address", "branch_name", "tenant_name", "tenant_code", "tenant_address", "property_name", "unit_code", "document_no",
    "date", "due_date", "period_start", "period_end", "start_date", "end_date", "rent_amount", "deposit_amount", "currency", "total", "total_khr",
    "exchange_rate", "lines", "notice_days", "signature_block",
    # agreements
    "agreement_type", "units", "co_tenants", "guarantors", "due_day", "grace_days", "advance_rent", "late_fee", "renewal_terms", "escalation_terms",
    "utility_arrangements", "maintenance_responsibilities", "service_charges", "tax_treatment", "other_terms",
}


@router.get("/settings/templates")
async def list_templates(cu: CurrentUser = Depends(require_permission("settings", "view")), db: AsyncSession = Depends(get_db)):
    q = select(DocumentTemplate).where(DocumentTemplate.company_id.in_(company_ids(cu))).order_by(DocumentTemplate.template_type, DocumentTemplate.language, DocumentTemplate.version.desc())
    return ok({"placeholders": sorted(PLACEHOLDERS), "items": [row(r) for r in (await db.execute(q)).scalars()]})


@router.post("/settings/templates", status_code=201)
async def save_template(payload: TemplateBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    """Every save is a new draft version, so documents already produced keep their template."""
    await scoped_company(db, cu, payload.company_id, lock=True)
    unknown = set(re.findall(r"\{\{\s*([^}]*?)\s*\}\}", payload.body)) - PLACEHOLDERS
    if unknown:
        raise unprocessable("UNKNOWN_PLACEHOLDER", "Unknown placeholder: " + ", ".join(sorted(unknown)))
    last = (await db.execute(select(func.max(DocumentTemplate.version)).where(
        DocumentTemplate.company_id == payload.company_id, DocumentTemplate.template_type == payload.template_type, DocumentTemplate.language == payload.language))).scalar()
    t = DocumentTemplate(**payload.model_dump(), version=(last or 0) + 1, created_by=cu.id)
    db.add(t)
    await audit(db, cu, "template.version_saved", "DocumentTemplate", t.id, new={"type": t.template_type, "language": t.language, "version": t.version})
    await db.commit()
    return ok(row(t))


@router.post("/settings/templates/{template_id}/activate")
async def activate_template(template_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    t = (await db.execute(select(DocumentTemplate).where(DocumentTemplate.id == template_id, DocumentTemplate.company_id.in_(company_ids(cu))).with_for_update())).scalar_one_or_none()
    if t is None:
        raise not_found("Template")
    if t.status == "ACTIVE":
        raise conflict("INVALID_STATE_TRANSITION", "This version is already active")
    await db.execute(
        update(DocumentTemplate).where(
            DocumentTemplate.company_id == t.company_id, DocumentTemplate.template_type == t.template_type,
            DocumentTemplate.language == t.language, DocumentTemplate.status == "ACTIVE").values(status="ARCHIVED").execution_options(synchronize_session=False))
    t.status = "ACTIVE"
    await audit(db, cu, "template.activated", "DocumentTemplate", t.id, new={"type": t.template_type, "language": t.language, "version": t.version})
    await db.commit()
    return ok(row(t))


# ---------------------------------------------------------------------------------- rental defaults
@router.get("/settings/rental-defaults")
async def list_rental_defaults(cu: CurrentUser = Depends(require_permission("settings", "view")), db: AsyncSession = Depends(get_db)):
    q = select(RentalTermDefault, Property.code).outerjoin(Property, Property.id == RentalTermDefault.property_id).where(RentalTermDefault.company_id.in_(company_ids(cu)))
    return ok([{**row(r), "property_code": code} for r, code in (await db.execute(q)).all()])


@router.put("/settings/rental-defaults")
async def save_rental_defaults(payload: RentalDefaultsBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    await scoped_company(db, cu, payload.company_id, lock=True)
    if payload.property_id and not (await db.execute(select(Property.id).where(Property.id == payload.property_id, Property.company_id == payload.company_id, cu.property_filter()))).first():
        raise await deny_as_missing(db, cu, "Property", payload.property_id, "Property")
    values = payload.model_dump(mode="json", exclude={"company_id", "property_id"})
    target = RentalTermDefault.property_id == payload.property_id if payload.property_id else RentalTermDefault.property_id.is_(None)
    d = (await db.execute(select(RentalTermDefault).where(RentalTermDefault.company_id == payload.company_id, target))).scalar_one_or_none()
    if d is None:
        d = RentalTermDefault(company_id=payload.company_id, property_id=payload.property_id, created_by=cu.id, **values)
        db.add(d)
        old, new = None, values
    else:
        old, new = apply_changes(d, values)
    await audit(db, cu, "rental_defaults.saved", "RentalTermDefault", d.id, old=old, new=new)
    await db.commit()
    return ok(row(d))


async def effective_rental_defaults(db: AsyncSession, company_id: uuid.UUID, property_id: Optional[uuid.UUID]) -> Optional[RentalTermDefault]:
    """Property override first, then the company default. Used by agreements (Phase 2)."""
    rows = (await db.execute(select(RentalTermDefault).where(RentalTermDefault.company_id == company_id))).scalars().all()
    by_property = {r.property_id: r for r in rows}
    return by_property.get(property_id) or by_property.get(None)


# ---------------------------------------------------------------------------------- system settings
@router.get("/settings/public")
async def public_settings(cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """What every signed-in user needs for display."""
    s = await get_system_settings(db)
    company = (await db.execute(select(Company).where(cu.company_filter()).order_by(Company.code).limit(1))).scalar_one_or_none()
    rate = await rate_on(db, company.id, "USD", "KHR", date.today()) if company else None
    await db.commit()
    return ok({
        "company_name_en": (company.trading_name_en or company.legal_name_en) if company else None,
        "company_name_km": (company.trading_name_km or company.legal_name_km) if company else None,
        "exchange_rate_khr": str(rate.rate) if rate else None, "exchange_rate_date": rate.effective_date.isoformat() if rate else None,
        "default_lang": s.default_lang, "date_format": s.date_format, "number_format": s.number_format, "timezone": s.timezone,
        "collect_gender": s.collect_gender, "collect_date_of_birth": s.collect_date_of_birth, "max_upload_mb": s.max_upload_mb, "assets_enabled": bool(await option(db, "assets_enabled")), "portal_enabled": bool(await option(db, "portal_enabled")),
    })


@router.get("/settings")
async def get_settings_full(cu: CurrentUser = Depends(require_permission("settings", "view")), db: AsyncSession = Depends(get_db)):
    s = await get_system_settings(db)
    await db.commit()
    return ok(row(s))


@router.patch("/settings")
async def update_settings(payload: SettingsUpdate, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    values = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if "reduced_sod_mode" in values and "OWNER" not in cu.role_codes:  # D-11
        raise forbidden("Only the Business Owner can change the separation-of-duties mode")
    s = await get_system_settings(db)
    old, new = apply_changes(s, values)
    if s.business_hours_start >= s.business_hours_end:
        raise bad_request("INVALID_HOURS", "Opening hour must be before closing hour")
    await audit(db, cu, "settings.updated", "SystemSetting", s.id, old=old, new=new)
    await db.commit()
    return ok(row(s))


# ------------------------------------------------------------------------------- working rules
class OptionsBody(StrictModel):
    """Only what is sent changes."""

    reading_high_factor: Decimal = Field(default=None, gt=1, le=100)
    reading_average_periods: int = Field(default=None, ge=1, le=24)
    cost_overrun_pct: Decimal = Field(default=None, ge=0, le=100)
    emergency_approval_hours: int = Field(default=None, ge=1, le=168)
    renewal_alert_days: List[Annotated[int, Field(ge=1, le=366)]] = Field(default=None, min_length=1, max_length=6)
    separate_utility_invoice: List[uuid.UUID] = Field(default=None, max_length=1000)
    credit_unused_rent: bool = Field(default=None)
    over_budget: Literal["WARN", "ESCALATE"] = Field(default=None)
    portal_enabled: bool = Field(default=None)
    assets_enabled: bool = Field(default=None)
    online_payment_bank_account: Optional[uuid.UUID] = None


@router.get("/settings/options")
async def get_options(cu: CurrentUser = Depends(require_permission("settings", "view")), db: AsyncSession = Depends(get_db)):
    return ok(await all_options(db))


@router.put("/settings/options")
async def change_options(payload: OptionsBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    old, new = await all_options(db), json_safe(payload.model_dump(exclude_unset=True))
    for k, v in new.items():
        await set_option(db, k, v, cu.id)
    await audit(db, cu, "settings.options_changed", "AppOption", None, old={k: old[k] for k in new}, new=new)
    await db.commit()
    return ok(await all_options(db))
