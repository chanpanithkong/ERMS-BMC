"""Rental schedule arithmetic (SRS sections 10.2-10.4). Pure functions on dates and Decimals; no database.

Days are counted inclusive of the first and the last day (D-03). Short-term rentals count nights: the caller ends
the lines on the last night, so the check-out day is free for the next guest.
"""
import calendar
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

FREQUENCIES = ("DAILY", "WEEKLY", "MONTHLY", "QUARTERLY", "ANNUAL")
CUSTOM = {f"MONTHS_{n}": n for n in range(2, 61) if n not in (3, 12)}  # custom contractual periods (FR-PRC-001)
MONTHS = {"MONTHLY": 1, "QUARTERLY": 3, "ANNUAL": 12, **CUSTOM}
PER_YEAR = {"DAILY": Decimal(365), "WEEKLY": Decimal(365) / 7, "MONTHLY": Decimal(12), "QUARTERLY": Decimal(4), "ANNUAL": Decimal(1),
            **{k: Decimal(12) / n for k, n in CUSTOM.items()}}
ONE_DAY = timedelta(days=1)


def money(value: Decimal, minor_units: int = 2) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-minor_units), rounding=ROUND_HALF_UP)


def on_day(year: int, month: int, day: int) -> date:
    """BR-PRC-003: a day that the month does not have becomes its last day."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def add_months(d: date, months: int, day: Optional[int] = None) -> date:
    index = d.year * 12 + d.month - 1 + months
    return on_day(index // 12, index % 12 + 1, day or d.day)


@dataclass
class Line:
    unit_id: Optional[str]
    charge_code: str
    amount: Decimal
    frequency: str
    start: date
    end: Optional[date] = None
    kind: str = "BASE"
    description: str = ""
    daily_rate: Optional[Decimal] = None
    tax_code_id: Optional[str] = None


@dataclass
class Item:
    line: Line
    period_start: date
    period_end: date
    amount: Decimal
    days: int
    prorated: bool


@dataclass
class Bill:
    """What one invoice will hold: the items of one billing period with the same due date."""

    period_start: date
    period_end: date
    due_date: date
    items: List[Item] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return sum((i.amount for i in self.items), Decimal("0"))


# --------------------------------------------------------------------------- periods
def periods(frequency: str, anchor: str, agreement_start: date, first_day: date) -> Iterator[Tuple[date, date]]:
    """Billing periods from the one that contains first_day. Daily and weekly charges are billed by the month."""
    months = MONTHS.get(frequency, 1)
    if anchor == "ANNIVERSARY":
        base = agreement_start
    else:
        base = date(agreement_start.year, (agreement_start.month - 1) // months * months + 1, 1)
    k = ((first_day.year - base.year) * 12 + first_day.month - base.month) // months
    while add_months(base, k * months) > first_day:
        k -= 1
    while add_months(base, (k + 1) * months) <= first_day:
        k += 1
    while True:
        # Counted from the base each time, so 31 Jan gives 29 Feb and then 31 Mar again.
        yield add_months(base, k * months), add_months(base, (k + 1) * months) - ONE_DAY
        k += 1


def due_date(period_start: date, first_day: date, due_day: int) -> date:
    """The due day in the first month of the period, never before the charge begins."""
    return max(on_day(period_start.year, period_start.month, due_day), first_day)


def charge(line: Line, start: date, end: date, period: Tuple[date, date], method: str, minor_units: int, used_30: int = 0, closes: bool = False) -> Decimal:
    """The amount for start..end inside one period. used_30/closes let the parts of a full month add up to 30 days."""
    days = (end - start).days + 1
    if line.frequency == "DAILY":
        return money(line.amount * days, minor_units)
    if line.frequency == "WEEKLY":
        return money(line.amount * days / 7, minor_units)
    length = (period[1] - period[0]).days + 1
    if days == length:
        return money(line.amount, minor_units)
    if method == "DAILY_RATE" and line.daily_rate is not None:
        return money(line.daily_rate * days, minor_units)
    if method == "DAYS_30":
        basis = 30 * MONTHS[line.frequency]
        left = max(basis - used_30, 0)
        counted = left if closes else min(days, left)
        return money(line.amount * counted / basis, minor_units)
    return money(line.amount * days / length, minor_units)


def bills(lines: Sequence[Line], *, agreement_start: date, anchor: str, method: str, due_days: Sequence[Tuple[date, int]], minor_units: int = 2,
          from_date: Optional[date] = None, count: int = 12) -> List[Bill]:
    """The next `count` billing periods. due_days: (effective from, due day), oldest first."""
    groups: Dict[Tuple[Optional[str], str, str], List[Line]] = {}
    for ln in sorted(lines, key=lambda x: x.start):
        groups.setdefault((ln.unit_id, ln.charge_code, ln.frequency), []).append(ln)
    out: Dict[Tuple[date, date], Bill] = {}
    for (_, _, frequency), group in groups.items():
        first = max(group[0].start, from_date or group[0].start)
        last = None if any(x.end is None for x in group) else max(x.end for x in group)  # type: ignore[type-var]
        made = 0
        for period in periods(frequency, anchor, agreement_start, first):
            if made >= count or (last and period[0] > last):
                break
            parts = [(x, max(x.start, period[0]), min(x.end or period[1], period[1])) for x in group if x.start <= period[1] and (x.end is None or x.end >= period[0])]
            made += 1
            if not parts:
                continue
            covered = sum((e - s).days + 1 for _, s, e in parts)
            full = covered == (period[1] - period[0]).days + 1
            begin, used = parts[0][1], 0
            day = next(d for since, d in reversed(due_days) if since <= max(period[0], due_days[0][0]))
            due = due_date(period[0], begin, day)
            bill = out.setdefault((due, period[1]), Bill(begin, period[1], due))
            bill.period_start = min(bill.period_start, begin)
            for i, (x, s, e) in enumerate(parts):
                days = (e - s).days + 1
                amount = charge(x, s, e, period, method, minor_units, used, full and i == len(parts) - 1 and len(parts) > 1)
                used += days
                bill.items.append(Item(x, s, e, amount, days, frequency in MONTHS and (not full or len(parts) > 1)))
    return [out[k] for k in sorted(out)][:count]


# --------------------------------------------------------------------------- schedule lines
def _adjusted(amount: Decimal, method: str, value: Decimal, minor_units: int, down: bool) -> Decimal:
    if method == "NEW_AMOUNT":
        return money(value, minor_units)
    change = amount * value / 100 if method == "PERCENT" else value
    return money(max(amount - change if down else amount + change, Decimal("0")), minor_units)


def _matches(rule: Dict[str, Any], line: Line) -> bool:
    return rule.get("charge_code", "RENT") == line.charge_code and rule.get("unit_id") in (None, line.unit_id)


def build_lines(pricing: Dict[str, Any], minor_units: int = 2) -> List[Line]:
    """Turn charges, escalations, promotions and rent-free periods into dated lines without overlaps (FR-PRC-004/005)."""
    out: List[Line] = []
    for c in pricing.get("charges", []):
        base = Line(c.get("unit_id"), c["charge_code"], Decimal(c["amount"]), c["frequency"], date.fromisoformat(c["start"]),
                    date.fromisoformat(c["end"]) if c.get("end") else None, "BASE", c.get("description") or "",
                    Decimal(c["daily_rate"]) if c.get("daily_rate") else None, c.get("tax_code_id"))
        segments = [base]
        for e in sorted((e for e in pricing.get("escalations", []) if _matches(e, base)), key=lambda e: e["effective_from"]):
            at, tail = date.fromisoformat(e["effective_from"]), segments[-1]
            if at <= tail.start or (tail.end and at > tail.end):
                continue
            amount = _adjusted(tail.amount, e["method"], Decimal(e["value"]), minor_units, down=False)
            segments[-1] = replace(tail, end=at - ONE_DAY)
            segments.append(replace(tail, start=at, amount=amount, kind="ESCALATION", description=f"Escalation {at.year}"))
        for kind, rules in (("PROMOTION", pricing.get("promotions", [])), ("RENT_FREE", pricing.get("rent_free", []))):
            for r in (r for r in rules if _matches(r, base)):
                since, until, cut = date.fromisoformat(r["start"]), date.fromisoformat(r["end"]), []
                for s in segments:
                    if s.kind == "RENT_FREE" or until < s.start or (s.end and since > s.end):
                        cut.append(s)
                        continue
                    if s.start < since:
                        cut.append(replace(s, end=since - ONE_DAY))
                    amount = Decimal("0") if kind == "RENT_FREE" else _adjusted(s.amount, r["method"], Decimal(r["value"]), minor_units, down=True)
                    cut.append(replace(s, start=max(s.start, since), end=min(until, s.end) if s.end else until, amount=amount, kind=kind,
                                       daily_rate=Decimal("0") if kind == "RENT_FREE" else None if s.daily_rate is None else money(s.daily_rate * amount / s.amount, minor_units) if s.amount else s.daily_rate,
                                       description=r.get("description") or ("Rent-free period" if kind == "RENT_FREE" else "Promotion")))
                    if s.end is None or s.end > until:
                        cut.append(replace(s, start=until + ONE_DAY))
                segments = cut
        out += segments
    return sorted(out, key=lambda x: (x.unit_id or "", x.charge_code, x.start))


def overlapping(lines: Iterable[Line]) -> bool:
    """PRC validation: one charge of one unit never has two amounts for the same day."""
    last: Dict[Tuple[Optional[str], str], Line] = {}
    for x in sorted(lines, key=lambda x: x.start):
        before = last.get((x.unit_id, x.charge_code))
        if before and (before.end is None or before.end >= x.start):
            return True
        last[(x.unit_id, x.charge_code)] = x
    return False


def yearly(amount: Decimal, frequency: str) -> Decimal:
    return (amount * PER_YEAR[frequency]).quantize(Decimal("0.0001"))
