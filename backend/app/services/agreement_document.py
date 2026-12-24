"""FR-AGR-007: the agreement as a document in English, Khmer or both.

The text comes from the active AGREEMENT template of the company (Settings > Templates). Without one, the built-in
text below is used. It is a neutral starting point, not legal advice: a lawyer has to review it (V-01, V-08).
Template syntax: plain text, "# " starts a heading, {{lines}} and {{signature_block}} stand alone on their line.
"""
import re
from datetime import date
from typing import Any, Dict, List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agreement import AgreementTenant, AgreementUnit, RentalAgreement
from app.models.org import Branch, Company, DocumentTemplate, FeeCode
from app.models.property import Property
from app.models.tenant import Tenant, TenantAddress
from app.models.unit import RentableUnit
from app.services import agreement_service as ag
from app.services.billing import CUSTOM
from app.services.export_service import render_blocks_pdf

BUILT_IN: Dict[str, str] = {
    "EN": """RENTAL AGREEMENT No. {{document_no}}
# 1. Parties
Landlord: {{company_name}}, {{company_address}}
Tenant: {{tenant_name}} ({{tenant_code}}), {{tenant_address}}
Co-tenants: {{co_tenants}}
Guarantors: {{guarantors}}
# 2. Property
{{property_name}}, units: {{units}}
# 3. Term
Type of agreement: {{agreement_type}}
From {{start_date}} to {{end_date}}
# 4. Rent and other charges
{{lines}}
Payment is due on day {{due_day}} of the month. Days of grace: {{grace_days}}. Late payment: {{late_fee}}
Advance rent: {{advance_rent}}
# 5. Deposit
{{deposit_amount}}
# 6. Utilities
{{utility_arrangements}}
# 7. Maintenance
{{maintenance_responsibilities}}
# 8. Service charges and tax
{{service_charges}}
{{tax_treatment}}
# 9. Rent increases and renewal
{{escalation_terms}}
{{renewal_terms}}
# 10. Notice
Either party gives notice of at least {{notice_days}} days.
# 11. Other terms
{{other_terms}}
{{signature_block}}""",
    "KM": """កិច្ចសន្យាជួល លេខ {{document_no}}
# ១. ភាគី
ម្ចាស់ទ្រព្យ៖ {{company_name}} {{company_address}}
អ្នកជួល៖ {{tenant_name}} ({{tenant_code}}) {{tenant_address}}
អ្នកជួលរួម៖ {{co_tenants}}
អ្នកធានា៖ {{guarantors}}
# ២. អចលនទ្រព្យ
{{property_name}} បន្ទប់៖ {{units}}
# ៣. រយៈពេល
ប្រភេទកិច្ចសន្យា៖ {{agreement_type}}
ចាប់ពី {{start_date}} ដល់ {{end_date}}
# ៤. ថ្លៃជួល និងថ្លៃផ្សេងៗ
{{lines}}
ការបង់ប្រាក់ត្រូវធ្វើនៅថ្ងៃទី {{due_day}} នៃខែ។ ចំនួនថ្ងៃអនុគ្រោះ៖ {{grace_days}}។ ការបង់យឺត៖ {{late_fee}}
ថ្លៃជួលបង់មុន៖ {{advance_rent}}
# ៥. ប្រាក់កក់
{{deposit_amount}}
# ៦. ទឹក ភ្លើង និងសេវា
{{utility_arrangements}}
# ៧. ការថែទាំ
{{maintenance_responsibilities}}
# ៨. ថ្លៃសេវា និងពន្ធ
{{service_charges}}
{{tax_treatment}}
# ៩. ការឡើងថ្លៃ និងការបន្តកិច្ចសន្យា
{{escalation_terms}}
{{renewal_terms}}
# ១០. ការជូនដំណឹង
ភាគីនីមួយៗត្រូវជូនដំណឹងយ៉ាងតិច {{notice_days}} ថ្ងៃ។
# ១១. លក្ខខណ្ឌផ្សេងទៀត
{{other_terms}}
{{signature_block}}""",
}
_en, _km = BUILT_IN["EN"].split("\n"), BUILT_IN["KM"].split("\n")
# Both languages, clause by clause; a line that is only a placeholder appears once.
BUILT_IN["BILINGUAL"] = "\n".join(x if k == x else f"{k} / {x.removeprefix('# ')}" if k.startswith("# ") else f"{k}\n{x}" for k, x in zip(_km, _en))

WORDS = {
    "EN": {"none": "None", "open": "no fixed end", "charge": "Charge", "unit": "Unit", "all": "All", "amount": "Amount", "from": "From", "to": "To", "landlord": "Landlord", "tenant": "Tenant", "name_date": "Name, date",
           "pct": "{v}% of the overdue amount", "fixed": "{v} per late payment", "cap": ", at most {v}", "draft": "DRAFT - NOT VALID FOR SIGNATURE", "built_in": "Standard text, not yet reviewed by a lawyer"},
    "KM": {"none": "គ្មាន", "open": "គ្មានកាលកំណត់", "charge": "ថ្លៃ", "unit": "បន្ទប់", "all": "ទាំងអស់", "amount": "ចំនួន", "from": "ចាប់ពី", "to": "ដល់", "landlord": "ម្ចាស់ទ្រព្យ", "tenant": "អ្នកជួល", "name_date": "ឈ្មោះ កាលបរិច្ឆេទ",
           "pct": "{v}% នៃចំនួនហួសកំណត់", "fixed": "{v} ក្នុងមួយលើក", "cap": " មិនលើសពី {v}", "draft": "សេចក្តីព្រាង - មិនទាន់អាចចុះហត្ថលេខា", "built_in": "អត្ថបទគំរូ មិនទាន់ពិនិត្យដោយមេធាវី"},
}
TYPES = {"FIXED_TERM": ("Fixed-term lease", "ជួលមានកាលកំណត់"), "MONTH_TO_MONTH": ("Month-to-month rental", "ជួលប្រចាំខែ"), "SHORT_TERM": ("Short-term rental", "ជួលរយៈពេលខ្លី"), "COMMERCIAL": ("Commercial lease", "ជួលពាណិជ្ជកម្ម")}
FREQUENCY = {"DAILY": ("per day", "ក្នុងមួយថ្ងៃ"), "WEEKLY": ("per week", "ក្នុងមួយសប្តាហ៍"), "MONTHLY": ("per month", "ក្នុងមួយខែ"), "QUARTERLY": ("per quarter", "ក្នុងមួយត្រីមាស"), "ANNUAL": ("per year", "ក្នុងមួយឆ្នាំ"),
             **{k: (f"every {n} months", f"រៀងរាល់ {n} ខែ") for k, n in CUSTOM.items()}}
CHARGES_KM = {"RENT": "ថ្លៃជួល", "SERVICE": "ថ្លៃសេវា", "PARKING": "ចំណតយានយន្ត", "COMMON_AREA": "ថ្លៃទីធ្លារួម", "INTERNET": "អ៊ីនធឺណិត", "OTHER": "ថ្លៃផ្សេងៗ"}
KINDS = {"ESCALATION": ("increase", "ឡើងថ្លៃ"), "PROMOTION": ("promotion", "ប្រូម៉ូសិន"), "RENT_FREE": ("rent-free", "មិនគិតថ្លៃ")}


def _day(d: Optional[date]) -> str:
    return f"{d:%d/%m/%Y}" if d else ""


def _address(a: Dict[str, Any], lang: str) -> str:
    part = (a or {}).get(lang.lower()) or {}
    return ", ".join(str(part[k]) for k in ("house_no", "street", "village", "commune", "district", "province") if part.get(k))


async def render_agreement(db: AsyncSession, a: RentalAgreement, language: str) -> tuple[bytes, str]:
    """Returns the PDF and the template used."""
    v = await ag.version_of(db, a)
    company, prop = await db.get(Company, a.company_id), await db.get(Property, a.property_id)
    branch = await db.get(Branch, prop.branch_id)
    units = {str(u.id): u for u in (await db.execute(select(RentableUnit).join(AgreementUnit, AgreementUnit.unit_id == RentableUnit.id).where(AgreementUnit.agreement_id == a.id).order_by(RentableUnit.code))).scalars()}
    parties = (await db.execute(select(AgreementTenant.role, Tenant).join(Tenant, Tenant.id == AgreementTenant.tenant_id).where(AgreementTenant.agreement_id == a.id))).all()
    primary = next((t for r, t in parties if r == "PRIMARY"), None)
    address = (await db.execute(select(TenantAddress.address).where(TenantAddress.tenant_id == primary.id).order_by(TenantAddress.created_at).limit(1))).scalar_one_or_none() if primary else None
    fees = {f.code: f for f in (await db.execute(select(FeeCode).where(FeeCode.company_id == company.id))).scalars()}
    template = (await db.execute(select(DocumentTemplate).where(DocumentTemplate.company_id == company.id, DocumentTemplate.template_type == "AGREEMENT", DocumentTemplate.language == language, DocumentTemplate.status == "ACTIVE"))).scalar_one_or_none()
    minor = await ag.minor_units(db, a.currency)
    langs = ["KM", "EN"] if language == "BILINGUAL" else [language]

    def both(fn) -> str:
        """The value in each language of the document, once if they are the same."""
        return " / ".join(dict.fromkeys(str(fn(x)) for x in langs if fn(x)))

    def named(obj: Any, field: str = "name") -> str:
        return both(lambda x: getattr(obj, f"{field}_{x.lower()}") or getattr(obj, f"{field}_en"))

    def word(key: str, **kw: Any) -> str:
        return both(lambda x: WORDS[x][key].format(**kw))

    def pick(pair: tuple[str, str]) -> str:
        return both(lambda x: pair[0] if x == "EN" else pair[1])

    def amount(value: Any) -> str:
        return f"{value:,.{minor}f} {a.currency}"

    def people(role: str) -> str:
        return "; ".join(named(t) for r, t in parties if r == role) or word("none")

    lines = await ag.lines_of(db, v, a.currency)
    rows: List[List[str]] = []
    for x in lines:
        name = both(lambda lang, c=x.charge_code: CHARGES_KM[c] if lang == "KM" and c in CHARGES_KM else ag.STANDARD_CHARGES[c] if c in ag.STANDARD_CHARGES else (fees[c].name_km if lang == "KM" and fees[c].name_km else fees[c].name_en) if c in fees else c)
        rows.append([name + (f" ({pick(KINDS[x.kind])})" if x.kind in KINDS else ""), units[x.unit_id].code if x.unit_id in units else word("all"), f"{amount(x.amount)} {pick(FREQUENCY[x.frequency])}", _day(x.start), _day(x.end) or word("open")])
    rule = v.late_fee_rule
    late = word("none")
    if rule:
        late = word("pct", v=rule["value"]) if rule["method"] == "PERCENT" else word("fixed", v=f"{rule['value']} {a.currency}")
        late += word("cap", v=f"{rule['cap']} {a.currency}") if rule.get("cap") else ""
    rents = [x for x in lines if x.charge_code == "RENT" and x.kind == "BASE" and x.start == min(y.start for y in lines)] if lines else []
    values = {
        "company_name": named(company, "legal_name"), "company_address": both(lambda x: _address(company.address, x)), "branch_name": named(branch),
        "tenant_name": named(primary) if primary else "", "tenant_code": primary.tenant_code if primary else "", "tenant_address": both(lambda x: _address(address, x)) if address else "",
        "co_tenants": people("CO_TENANT"), "guarantors": people("GUARANTOR"), "property_name": f"{prop.code} {named(prop)}",
        "unit_code": ", ".join(u.code for u in units.values()), "units": ", ".join(f"{u.code} ({u.size:g} {'m²' if u.size_unit == 'SQM' else 'ft²'})" for u in units.values()),
        "document_no": a.agreement_no or "________", "date": _day(date.today()), "agreement_type": pick(TYPES[v.agreement_type]), "start_date": _day(v.start_date), "end_date": _day(v.end_date) or word("open"),
        "period_start": _day(v.start_date), "period_end": _day(v.end_date) or word("open"), "rent_amount": "; ".join(amount(x.amount) for x in rents), "currency": a.currency, "deposit_amount": amount(v.deposit_required), "advance_rent": amount(v.advance_rent),
        "due_day": str(v.due_day), "grace_days": str(v.grace_days), "notice_days": str(v.notice_days), "late_fee": late,
        **{k: v.terms.get(k) or word("none") for k in ("renewal_terms", "escalation_terms", "utility_arrangements", "maintenance_responsibilities", "service_charges", "tax_treatment", "other_terms")},
    }
    blocks: List[tuple] = []
    for n, raw in enumerate((template.body if template else BUILT_IN[language]).split("\n")):
        line = raw.strip()
        if line == "{{lines}}":
            blocks.append(("table", [word(k) for k in ("charge", "unit", "amount", "from", "to")], rows))
        elif line == "{{signature_block}}":
            blocks.append(("signatures", [f"{word('landlord')}\n{word('name_date')}", f"{word('tenant')}: {values['tenant_name']}\n{word('name_date')}"]))
        elif line:
            text = re.sub(r"\{\{\s*([a-z_]+)\s*\}\}", lambda m: values.get(m.group(1), ""), line.removeprefix("# "))
            blocks.append(("title" if n == 0 else "heading" if line.startswith("# ") else "text", text))
    used = f"{template.name} v{template.version}"[:80] if template else "Built-in v1"
    footer = f"{a.agreement_no or ''}  {used}" + ("" if template else f" - {word('built_in')}")
    return render_blocks_pdf(blocks, footer.strip(), word("draft") if a.status in ("DRAFT", "PENDING_APPROVAL", "CANCELLED") else ""), used
