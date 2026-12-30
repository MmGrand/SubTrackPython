"""Version 1. Input is one owner's exact merchant/currency group of debits."""

from calendar import monthrange
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from statistics import median
from unicodedata import normalize

WINDOWS = {"week": (6, 8), "month": (25, 35), "year": (350, 380)}
PREFIXES = {"payment", "платёж", "платеж", "оплата"}


def merchant(description: str) -> str:
    words = normalize("NFKC", description).casefold().replace("\u200b", " ").split()
    if len(words) > 1 and words[0] in PREFIXES:
        words = words[1:]
    return " ".join(words)


def next_date(last: date, cycle: str) -> date:
    if cycle == "week":
        return last + timedelta(days=7)
    year, month = last.year, last.month
    if cycle == "year" or month == 12:
        year += 1
    if cycle == "month":
        month = month % 12 + 1
    return date(year, month, min(last.day, monthrange(year, month)[1]))


@dataclass(frozen=True)
class Pattern:
    cycle: str
    suggested_amount: Decimal
    suggested_anchor: date
    minimum: Decimal
    maximum: Decimal
    variable: bool
    intervals: int
    matches: int
    score: str


def detect(debits: Sequence[tuple[date, Decimal]]) -> Pattern | None:
    dates = sorted({day for day, _ in debits})
    if len(dates) < 2:
        return None
    gaps = [(right - left).days for left, right in pairwise(dates)]
    total = len(gaps)
    for cycle, (lower, upper) in WINDOWS.items():
        matches = sum(lower <= gap <= upper for gap in gaps)
        if (total == 1 and cycle != "year") or matches * 5 < total * 4:
            continue
        prices = [amount for _, amount in debits]
        typical = median(prices)
        low, high = min(prices), max(prices)
        variable = high - low > typical * Decimal("0.15")
        if total == 1 or matches * 10 < total * 9:
            score = "low"
        elif total >= 4 and matches == total and not variable:
            score = "high"
        else:
            score = "medium"
        return Pattern(
            cycle, typical, next_date(dates[-1], cycle), low, high, variable, total, matches, score
        )
    return None
