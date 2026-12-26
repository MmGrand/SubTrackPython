from datetime import date, timedelta

import pytest

from apps.subscriptions.schedule import due_dates


@pytest.mark.parametrize(
    ("anchor", "unit", "count", "expected"),
    [
        ("2023-01-31", "month", 1, ["2023-02-28", "2023-03-31", "2023-04-30"]),
        ("2024-01-31", "month", 1, ["2024-02-29", "2024-03-31", "2024-04-30"]),
        ("2024-02-29", "year", 1, ["2025-02-28", "2026-02-28", "2027-02-28", "2028-02-29"]),
        ("2024-02-29", "year", 2, ["2026-02-28", "2028-02-29"]),
        ("2024-11-30", "month", 3, ["2025-02-28", "2025-05-30"]),
        ("2024-03-03", "week", 2, ["2024-03-17", "2024-03-31"]),
        ("2024-03-09", "day", 2, ["2024-03-11", "2024-03-13"]),
    ],
)
def test_original_anchor(anchor: str, unit: str, count: int, expected: list[str]) -> None:
    origin = date.fromisoformat(anchor)
    dates = list(map(date.fromisoformat, expected))
    assert (
        list(
            due_dates(
                origin, unit, count, origin + timedelta(days=1), dates[-1] + timedelta(days=1)
            )
        )
        == dates
    )


@pytest.mark.parametrize("unit", ["day", "week", "month", "year"])
@pytest.mark.parametrize("count", [1, 3, 17, 365])
def test_slicing_preserves_cycle(unit: str, count: int) -> None:
    origin = date(1996, 2, 29)
    start, end = date(2023, 12, 31), date(2032, 4, 1)
    whole = list(due_dates(origin, unit, count, origin, end))
    assert whole == sorted(set(whole))
    assert list(due_dates(origin, unit, count, start, end)) == [d for d in whole if d >= start]
    assert not list(due_dates(origin, unit, count, start, start))
    assert not list(due_dates(origin, unit, count, date.min, origin))


def test_calendar_limits() -> None:
    start = date(9999, 12, 30)
    for unit in ["day", "week", "month", "year"]:
        assert list(due_dates(start, unit, 365, start, date.max)) == [start]
    with pytest.raises(ValueError):
        list(due_dates(start, "month", 0, start, date.max))
