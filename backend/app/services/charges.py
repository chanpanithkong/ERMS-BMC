"""Charge codes: what can be on an invoice, how it is named, and in which order it is paid (SRS 10.2, 10.6)."""
import uuid
from typing import Dict, Optional, Tuple
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.org import FeeCode

# code -> (English, Khmer, category). Company fee codes (Settings) come on top, in category SERVICE.
CHARGES: Dict[str, Tuple[str, str, str]] = {
    "RENT": ("Rent", "ថ្លៃជួល", "RENT"),
    "SERVICE": ("Service charge", "ថ្លៃសេវា", "SERVICE"),
    "PARKING": ("Parking", "ថ្លៃចំណត", "SERVICE"),
    "COMMON_AREA": ("Common area charge", "ថ្លៃទីតាំងរួម", "SERVICE"),
    "INTERNET": ("Internet", "អ៊ីនធឺណិត", "SERVICE"),
    "OTHER": ("Other charge", "ថ្លៃផ្សេងៗ", "SERVICE"),
    "ELECTRICITY": ("Electricity", "អគ្គិសនី", "UTILITY"),
    "WATER": ("Water", "ទឹក", "UTILITY"),
    "SHARED_COST": ("Shared cost", "ចំណាយរួម", "UTILITY"),
    "LATE_FEE": ("Late fee", "ថ្លៃបង់យឺត", "LATE_FEE"),
    "DAMAGE": ("Damage", "ការខូចខាត", "SERVICE"),
    "TERMINATION_FEE": ("Early termination fee", "ថ្លៃបញ្ចប់មុនកំណត់", "SERVICE"),
    "USAGE": ("Extra usage", "ការប្រើប្រាស់លើស", "SERVICE"),
    "LATE_RETURN": ("Late return", "ការប្រគល់យឺត", "SERVICE"),
    "FUEL": ("Fuel", "ប្រេងឥន្ធនៈ", "SERVICE"),
    "DEPOSIT": ("Security deposit", "ប្រាក់កក់", "DEPOSIT"),
    "ADVANCE_RENT": ("Advance rent", "ថ្លៃជួលបង់មុន", "ADVANCE"),
}
MANUAL_CODES = [c for c, v in CHARGES.items() if v[2] in ("RENT", "SERVICE", "UTILITY", "LATE_FEE")]
# BR-PAY-003 / D-04: within one due date.
PAY_ORDER = {"LATE_FEE": 0, "UTILITY": 1, "SERVICE": 2, "RENT": 3}


async def charge_names(db: AsyncSession, company_id: uuid.UUID) -> Dict[str, Tuple[str, str, str]]:
    fees = (await db.execute(select(FeeCode).where(FeeCode.company_id == company_id))).scalars()
    return {**{f.code: (f.name_en, f.name_km or f.name_en, "SERVICE") for f in fees}, **CHARGES}


def category(code: str) -> str:
    return CHARGES.get(code, ("", "", "SERVICE"))[2]


def invoice_type(codes: Optional[set[str]]) -> str:
    kinds = {category(c) for c in codes or set()}
    return {"RENT": "RENT", "UTILITY": "UTILITY", "SERVICE": "SERVICE", "LATE_FEE": "LATE_FEE", "DEPOSIT": "DEPOSIT_REQUEST", "ADVANCE": "ADVANCE_RENT"}[kinds.pop()] if len(kinds) == 1 else "MIXED"
