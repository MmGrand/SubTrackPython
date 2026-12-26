from calendar import monthrange
from collections.abc import Iterator
from datetime import date, timedelta

from apps.subscriptions.models import IntervalUnit


def due_dates(anchor: date, unit: str, count: int, start: date, end: date) -> Iterator[date]:
    """Yield the original cycle's dates in [start, end), jumping over old cycles."""
    if count <= 0 or unit not in IntervalUnit.values:
        raise ValueError("Invalid billing interval")
    start = max(start, anchor)
    if start >= end:
        return
    if unit in (IntervalUnit.DAY, IntervalUnit.WEEK):
        days = count * (7 if unit == IntervalUnit.WEEK else 1)
        offset = (start - anchor).days
        first = (offset + days - 1) // days * days
        for elapsed in range(first, (end - anchor).days, days):
            yield anchor + timedelta(days=elapsed)
        return

    months = count * (12 if unit == IntervalUnit.YEAR else 1)
    origin = anchor.year * 12 + anchor.month - 1
    elapsed = start.year * 12 + start.month - 1 - origin
    first_month = origin + elapsed // months * months
    for index in range(first_month, end.year * 12 + end.month, months):
        year, month = divmod(index, 12)
        day = min(anchor.day, monthrange(year, month + 1)[1])
        due = date(year, month + 1, day)
        if start <= due < end:
            yield due
