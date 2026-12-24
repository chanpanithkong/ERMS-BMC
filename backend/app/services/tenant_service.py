"""Tenant helpers: normalisation, duplicate detection (BR-TEN-002), obligations (BR-TEN-003)."""
import re
import unicodedata
import uuid
from datetime import date
from typing import Any, Dict, Iterable, List, Optional
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.security import blind_index
from app.models.agreement import BLOCKING, AgreementTenant, RentalAgreement
from app.models.billing import OPEN_INVOICE, AdvanceRent, Invoice, SecurityDeposit, TenantCredit
from app.models.org import Branch
from app.models.property import Property
from app.models.tenant import Tenant, TenantContact, TenantIdentification
from app.schemas.common import phone_key

SCORES = {"IDENTIFICATION": 100, "REGISTRATION_NO": 100, "PHONE": 80, "EMAIL": 80, "NAME_DOB": 70}


def name_key(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    text = unicodedata.normalize("NFKC", name).casefold()
    # Zero-width marks are common in typed Khmer; word order differs between Khmer and English names.
    text = re.sub(r"[\u200b-\u200d\u2060\ufeff]", "", text)
    return " ".join(sorted(re.sub(r"[.,'\"()\-]", " ", text).split()))[:150]


def reg_key(value: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", value.upper())


def contact_key(contact_type: str, value: str) -> str:
    return phone_key(value) if contact_type == "PHONE" else value.strip().lower()


async def find_duplicates(
    db: AsyncSession, cu: CurrentUser, company_id: uuid.UUID, rules: Iterable[str], *, contacts: List[tuple[str, str]], id_numbers: List[str],
    name_en: str, name_km: Optional[str], date_of_birth: Optional[date], registration_no: Optional[str], exclude_id: Optional[uuid.UUID] = None,
) -> List[Dict[str, Any]]:
    """Matches in the whole company. A match outside the user's scope is reported without its identity."""
    rules, hits = set(rules), {}

    async def collect(rule: str, stmt) -> None:
        for tid in (await db.execute(stmt)).scalars():
            hits.setdefault(tid, set()).add(rule)

    for rule, kind in (("PHONE", "PHONE"), ("EMAIL", "EMAIL")):
        keys = [contact_key(t, v) for t, v in contacts if t == kind]
        if rule in rules and keys:
            await collect(rule, select(TenantContact.tenant_id).where(TenantContact.contact_type == kind, TenantContact.value_key.in_(keys)))
    if "IDENTIFICATION" in rules and id_numbers:
        await collect("IDENTIFICATION", select(TenantIdentification.tenant_id).where(TenantIdentification.number_hash.in_([blind_index(n) for n in id_numbers])))
    if "REGISTRATION_NO" in rules and registration_no:
        wanted = reg_key(registration_no)
        for tid, reg in (await db.execute(select(Tenant.id, Tenant.registration_no).where(Tenant.company_id == company_id, Tenant.registration_no.is_not(None)))).all():
            if reg_key(reg) == wanted:
                hits.setdefault(tid, set()).add("REGISTRATION_NO")
    if "NAME_DOB" in rules:
        names = [Tenant.name_key == name_key(name_en)]
        if name_km:
            names.append(Tenant.name_km_key == name_key(name_km))
        # Birth dates are optional (V-05): when one is missing, an equal name alone is still worth a look.
        dob = or_(Tenant.date_of_birth == date_of_birth, Tenant.date_of_birth.is_(None)) if date_of_birth else True
        await collect("NAME_DOB", select(Tenant.id).where(and_(or_(*names), dob)))

    hits.pop(exclude_id, None)
    if not hits:
        return []
    visible = set((await db.execute(select(Tenant.id).where(Tenant.id.in_(hits), tenant_filter(cu)))).scalars())
    out = []
    for t in (await db.execute(select(Tenant).where(Tenant.id.in_(hits), Tenant.company_id == company_id))).scalars():
        seen = t.id in visible
        out.append({
            "tenant_id": str(t.id) if seen else None, "tenant_code": t.tenant_code if seen else None, "name_en": t.name_en if seen else None,
            "name_km": t.name_km if seen else None, "status": t.status if seen else None, "in_scope": seen,
            "reasons": sorted(hits[t.id]), "score": max(SCORES[r] for r in hits[t.id]),
        })
    return sorted(out, key=lambda m: -m["score"])


async def open_obligations(db: AsyncSession, tenant_id: uuid.UUID) -> List[str]:
    """BR-TEN-003: reasons why a tenant cannot be deactivated."""
    q = (select(RentalAgreement.agreement_no, RentalAgreement.status).join(AgreementTenant, AgreementTenant.agreement_id == RentalAgreement.id)
         .where(AgreementTenant.tenant_id == tenant_id, RentalAgreement.status.in_(BLOCKING)))
    out = [f"Agreement {no or ''} ({status})".replace("  ", " ") for no, status in (await db.execute(q)).all()]
    for what, stmt in (
        ("Unpaid invoices", select(Invoice.currency, func.sum(Invoice.outstanding)).where(Invoice.tenant_id == tenant_id, Invoice.status.in_(OPEN_INVOICE)).group_by(Invoice.currency)),
        ("Deposit held", select(SecurityDeposit.currency, func.sum(SecurityDeposit.balance)).where(SecurityDeposit.tenant_id == tenant_id, SecurityDeposit.balance > 0).group_by(SecurityDeposit.currency)),
        ("Tenant credit", select(TenantCredit.currency, func.sum(TenantCredit.remaining)).where(TenantCredit.tenant_id == tenant_id, TenantCredit.remaining > 0).group_by(TenantCredit.currency)),
        ("Advance rent", select(AdvanceRent.currency, func.sum(AdvanceRent.balance)).where(AdvanceRent.tenant_id == tenant_id, AdvanceRent.balance > 0).group_by(AdvanceRent.currency)),
    ):
        out += [f"{what}: {x} {c}" for c, x in (await db.execute(stmt)).all() if x]
    return out


def tenant_filter(cu: CurrentUser):
    """BR-SEC-001. Whole branches show their tenants. Access to single properties shows the tenants of agreements there,
    and those of the branch who have no agreement yet, so an agreement can be prepared for them."""
    mine = exists().where(AgreementTenant.tenant_id == Tenant.id, RentalAgreement.id == AgreementTenant.agreement_id, Property.id == RentalAgreement.property_id, cu.property_filter())
    anywhere = exists().where(AgreementTenant.tenant_id == Tenant.id)
    whole = Tenant.branch_id.in_(select(Branch.id).where(or_(Branch.id.in_(cu.scopes["BRANCH"]), Branch.company_id.in_(cu.scopes["COMPANY"]))))
    return or_(whole, mine, and_(Tenant.branch_id.in_(cu.branch_ids()), ~anywhere))
