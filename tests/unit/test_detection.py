from datetime import date, timedelta
from decimal import Decimal

import pytest

from apps.imports.detection import detect, merchant, next_date


def test_exact_name() -> None:
    assert merchant("  PAYMENT\tＳＰＯＴＩＦＹ   23 ") == merchant("Оплата Spotify 23")
    assert merchant("платёж Test") == merchant("ПЛАТЕЖ test") == "test"
    assert merchant("Payment") == "payment"
    assert merchant("Studio 1") != merchant("Studio 2")
    assert merchant("Studio\u200b1") == "studio 1"
    assert merchant("Studio+") != merchant("Studio")
    assert merchant("Repayment Plus") == "repayment plus"


def series(*gaps: int) -> list[tuple[date, Decimal]]:
    rows = [(date(2020, 1, 1), Decimal("100"))]
    for gap in gaps:
        rows.append((rows[-1][0] + timedelta(days=gap), Decimal("100")))
    return rows


@pytest.mark.parametrize(
    ("gaps", "cycle", "score"),
    [
        ((6, 8), "week", "medium"),
        ((25, 35), "month", "medium"),
        ((350,), "year", "low"),
        ((380,), "year", "low"),
        ((7, 7, 9, 7, 7), "week", "low"),
        ((31, 30, 31, 30), "month", "high"),
        ((365, 366), "year", "medium"),
    ],
)
def test_windows(gaps: tuple[int, ...], cycle: str, score: str) -> None:
    result = detect(series(*gaps)[::-1])
    assert result and (result.cycle, result.score) == (cycle, score)


@pytest.mark.parametrize(
    "gaps",
    [
        (),
        (7,),
        (30,),
        (349,),
        (381,),
        (5, 7),
        (7, 9),
        (24, 30),
        (30, 36),
        (7, 7, 9, 7),
        (0, 7),
        (0, 0),
        (7, 14, 22),
    ],
)
def test_insufficient(gaps: tuple[int, ...]) -> None:
    assert detect(series(*gaps)) is None


def test_distinct_dates_and_decimal_median() -> None:
    rows = series(7, 7)
    result = detect([*rows, (rows[-1][0], Decimal(115))])
    assert result and not result.variable and result.intervals == 2
    result = detect([*rows, (rows[-1][0], Decimal("115.01"))])
    assert result and result.variable and result.maximum == Decimal("115.01")
    result = detect([rows[0], (date(2021, 1, 1), Decimal("100.01"))])
    assert result and result.suggested_amount == Decimal("100.005")


def test_clamp() -> None:
    assert next_date(date(2024, 1, 31), "month") == date(2024, 2, 29)
    assert next_date(date(2024, 2, 29), "year") == date(2025, 2, 28)
    assert next_date(date(2024, 12, 31), "month") == date(2025, 1, 31)
    assert next_date(date(2024, 12, 31), "week") == date(2025, 1, 7)
