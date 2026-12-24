"""Company-wide choices with their defaults (SRS "configurable" items). Stored only when changed."""
from typing import Any, Dict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.utility import AppOption

DEFAULTS: Dict[str, Any] = {
    "reading_high_factor": "3",        # FR-UTIL-003: flagged above this multiple of the average
    "reading_average_periods": 6,
    "cost_overrun_pct": "10",          # BR-MNT: a higher actual cost needs approval again
    "emergency_approval_hours": 24,
    "renewal_alert_days": [90, 60, 30],
    "separate_utility_invoice": [],    # property ids that get utilities on their own invoice
    "credit_unused_rent": False,       # D-08
    "journal_export": {"delimiter": ",", "date_format": "%Y-%m-%d", "accounts": {}},  # accounts: own code -> code of the other system
    "portal_enabled": False,            # tenants can sign in at /portal
    "assets_enabled": False,           # D-12: vehicle and equipment rental
    "online_payment_bank_account": None,  # bank account that receives the money of the provider
    "over_budget": "WARN",             # WARN or ESCALATE
}


async def option(db: AsyncSession, key: str) -> Any:
    found = (await db.execute(select(AppOption).where(AppOption.key == key))).scalar_one_or_none()
    return DEFAULTS[key] if found is None else found.value


async def all_options(db: AsyncSession) -> Dict[str, Any]:
    return {**DEFAULTS, **{o.key: o.value for o in (await db.execute(select(AppOption))).scalars() if o.key in DEFAULTS}}


async def set_option(db: AsyncSession, key: str, value: Any, user_id: Any) -> None:
    found = (await db.execute(select(AppOption).where(AppOption.key == key).with_for_update())).scalar_one_or_none()
    if found is None:
        db.add(AppOption(key=key, value=value, created_by=user_id))
    else:
        found.value = value
