"""FR-ORG-005: configurable, gap-free document numbers.

Pattern tokens: {COMPANY} {BRANCH} {PROPERTY} {YYYY} {YY} {SEQ:n}. The counter restarts for every distinct
combination of the other tokens, and is shared by all pattern versions, so a number can never repeat.
"""
import re
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import conflict, unprocessable
from app.models.org import Branch, Company, DocumentSequence, SequenceCounter

DOC_TYPES = {
    "TENANT": "T-{SEQ:5}",
    "AGREEMENT": "AG-{SEQ:5}",
    "INVOICE": "INV-{BRANCH}-{YYYY}-{SEQ:5}",
    "CREDIT_NOTE": "CN-{BRANCH}-{YYYY}-{SEQ:5}",
    "RECEIPT": "RC-{BRANCH}-{YYYY}-{SEQ:5}",
    "PAYMENT": "PAY-{BRANCH}-{YYYY}-{SEQ:5}",
    "REFUND": "RF-{BRANCH}-{YYYY}-{SEQ:5}",
    "JOURNAL": "JE-{YYYY}-{SEQ:6}",
    "MAINTENANCE": "MR-{BRANCH}-{YYYY}-{SEQ:5}",
    "WORK_ORDER": "WO-{BRANCH}-{YYYY}-{SEQ:5}",
    "EXPENSE": "EX-{BRANCH}-{YYYY}-{SEQ:5}",
    "VENDOR": "VEN-{SEQ:3}",
    "BOOKING": "BK-{BRANCH}-{YYYY}-{SEQ:5}",
    "SESSION": "CS-{BRANCH}-{YYYY}-{SEQ:4}",
}
_TOKEN = re.compile(r"\{([A-Z]+)(?::(\d))?\}")


def validate_pattern(pattern: str) -> None:
    tokens = _TOKEN.findall(pattern)
    names = [t[0] for t in tokens]
    rest = _TOKEN.sub("", pattern)
    if (
        names.count("SEQ") != 1
        or set(names) - {"COMPANY", "BRANCH", "PROPERTY", "YYYY", "YY", "SEQ"}
        or not re.fullmatch(r"[A-Za-z0-9/_-]*", rest)
        or any(n == "SEQ" and not d for n, d in tokens)
    ):
        raise unprocessable("INVALID_PATTERN", "Use text plus {COMPANY} {BRANCH} {PROPERTY} {YYYY} {YY} and exactly one {SEQ:n}")


def render(pattern: str, values: dict[str, str], number: int) -> str:
    def sub(m: re.Match) -> str:
        return f"{number:0{m.group(2)}d}" if m.group(1) == "SEQ" else values[m.group(1)]

    return _TOKEN.sub(sub, pattern)


async def next_number(db: AsyncSession, doc_type: str, company: Company, branch: Optional[Branch] = None, property_code: str = "") -> str:
    seq = (
        await db.execute(
            select(DocumentSequence)
            .where(DocumentSequence.company_id == company.id, DocumentSequence.doc_type == doc_type, DocumentSequence.is_active.is_(True))
            .with_for_update()  # serialises numbering per document type
        )
    ).scalar_one_or_none()
    if seq is None:
        raise conflict("SEQUENCE_MISSING", f"No active numbering sequence for {doc_type}")
    now = datetime.now(ZoneInfo(get_settings().TZ))
    values = {"COMPANY": company.code, "BRANCH": branch.code if branch else "", "PROPERTY": property_code, "YYYY": f"{now:%Y}", "YY": f"{now:%y}"}
    scope_key = _TOKEN.sub(lambda m: "#" if m.group(1) == "SEQ" else values[m.group(1)], seq.pattern)
    counter = (
        await db.execute(select(SequenceCounter).where(
            SequenceCounter.company_id == company.id, SequenceCounter.doc_type == doc_type, SequenceCounter.scope_key == scope_key))
    ).scalar_one_or_none()
    if counter is None:
        counter = SequenceCounter(company_id=company.id, doc_type=doc_type, scope_key=scope_key, last_number=0)
        db.add(counter)
    counter.last_number += 1
    await db.flush()
    return render(seq.pattern, values, counter.last_number)


async def create_default_sequences(db: AsyncSession, company_id, user_id=None) -> None:
    """Also adds the document types that came with a later version."""
    have = set((await db.execute(select(DocumentSequence.doc_type).where(DocumentSequence.company_id == company_id))).scalars())
    for doc_type, pattern in DOC_TYPES.items():
        if doc_type not in have:
            db.add(DocumentSequence(company_id=company_id, doc_type=doc_type, pattern=pattern, created_by=user_id))
    await db.flush()
