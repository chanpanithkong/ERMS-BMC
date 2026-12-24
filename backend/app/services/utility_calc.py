"""Utility arithmetic (SRS section 12). Pure functions on Decimals; no database."""
from decimal import ROUND_DOWN, Decimal
from typing import Any, Dict, List, Sequence, Tuple

from app.services.billing import money

ZERO = Decimal("0")
SIX = Decimal("0.000001")


def plain(x: Decimal) -> str:
    text = f"{x:f}"
    return (text.rstrip("0").rstrip(".") or "0") if "." in text else text


def charge(method: str, price: Decimal, tiers: Sequence[Dict[str, Any]], minimum: Decimal, used: Decimal, units: int = 2) -> Tuple[Decimal, str]:
    """The amount and how it was worked out. The minimum also applies when nothing was used."""
    if method == "FIXED":
        return money(price, units), f"Fixed {plain(price)}"
    if method == "FLAT":
        raw, text = used * price, f"{plain(used)} x {plain(price)}"
    else:
        raw, below, parts = ZERO, ZERO, []
        for t in tiers:
            top = None if t.get("upto") in (None, "") else Decimal(str(t["upto"]))
            part = max((used if top is None else min(used, top)) - below, ZERO)
            if part > 0:
                raw += part * Decimal(str(t["price"]))
                parts.append(f"{plain(part)} x {plain(Decimal(str(t['price'])))}")
            if top is None or used <= top:
                break
            below = top
        text = " + ".join(parts) or "0"
    amount = money(raw, units)
    if amount < minimum:
        return money(minimum, units), f"{text} = {amount}, minimum {plain(minimum)}"
    return amount, f"{text} = {amount}"


def check_tiers(tiers: Sequence[Dict[str, Any]]) -> bool:
    """Limits rise, and only the last step is open."""
    tops = [t.get("upto") for t in tiers]
    if not tiers or tops[-1] is not None or any(x is None for x in tops[:-1]):
        return False
    numbers = [Decimal(str(x)) for x in tops[:-1]]
    return all(b > a for a, b in zip([ZERO, *numbers], numbers))


def split(amount: Decimal, weights: Sequence[Tuple[str, Decimal]], units: int = 2) -> List[Decimal]:
    """BR-UTIL-003: shares rounded down, the cents left go to the largest remainders, ties by unit code."""
    total = sum((w for _, w in weights), ZERO)
    if total <= 0:
        raise ValueError("no weights")
    step = Decimal(1).scaleb(-units)
    raw = [(amount * w / total).quantize(SIX) for _, w in weights]
    out = [x.quantize(step, ROUND_DOWN) for x in raw]
    left = int((amount - sum(out, ZERO)) / step)
    order = sorted(range(len(raw)), key=lambda i: (-(raw[i] - out[i]), weights[i][0], i))
    for n in range(left):
        out[order[n % len(order)]] += step
    return out
