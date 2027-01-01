from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch

import pytest

from apps.accounts.models import Profile, User
from apps.subscriptions import analytics
from apps.subscriptions.models import Subscription


@pytest.mark.parametrize(
    ("unit", "interval", "amount", "expected"),
    [
        ("year", 2, "120", "5"),
        ("week", 2, "168", "365.2425"),
        ("day", 3, "36", "365.2425"),
        ("month", 2, "0.01", "0.005"),
    ],
)
def test_monthly_cost(unit: str, interval: int, amount: str, expected: str) -> None:
    terms = Subscription(interval_unit=unit, interval_n=interval, amount=Decimal(amount))
    assert analytics.monthly_cost(terms) == Decimal(expected)


def test_t06_aggregate_before_rounding_and_separate_trials() -> None:
    owner = User()
    owner.profile = Profile(user=owner, base_currency="USD")
    today = date(2024, 2, 29)
    start = analytics.history_start(today)
    assert start == date(2023, 3, 1)
    assert analytics.history_start(date(2024, 12, 31)) == date(2024, 1, 1)
    active = [
        Subscription(interval_unit="month", interval_n=2, currency="USD", amount=Decimal("0.01"))
        for _ in range(2)
    ]
    trial = Subscription(
        interval_unit="month",
        interval_n=1,
        currency="USD",
        amount=Decimal("15"),
        trial_end=date(2024, 3, 1),
    )
    with patch.object(analytics, "selectors") as queries:
        queries.exchange_rates.return_value = {}
        queries.paid_totals.return_value = [
            (datetime(2024, 2, 1), "items", "USD", Decimal("5.01")),
            (datetime(2024, 2, 1), "Music", "USD", Decimal("1.11")),
        ]
        queries.pending_totals.return_value = [
            ("USD", Decimal("1"), Decimal("2"), Decimal("3")),
            ("EUR", None, None, Decimal("4")),
        ]
        queries.subscription_list.return_value = [*active, trial]
        queries.trial_prices.return_value = {}
        report = analytics.report(owner, today, start, today)
        queries.paid_totals.assert_called_once_with(owner, start, date(2024, 3, 1), None)
        queries.pending_totals.assert_called_once_with(owner, today, date(2025, 2, 28), None)
    assert report.monthly.total == Decimal("0.01")
    assert report.trials[0].cost.total == 15
    assert report.paid.total == report.months[date(2024, 2, 1)].total == Decimal("6.12")
    assert dict(report.category_rows)["items"].total == Decimal("5.01")
    assert report.overdue.total == 1 and report.forecast_30.total == 2
    assert report.forecast_year.total == 3 and report.forecast_year.missing == ["EUR"]
    assert report.through_year == date(2025, 2, 27)


def test_empty_overview() -> None:
    with patch.object(analytics, "selectors") as queries:
        queries.subscriptions.return_value.exists.return_value = False
        assert analytics.overview(User(), date(2024, 1, 1)) == {"has_subscriptions": False}
        queries.payment_history.assert_not_called()
