from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import User
from apps.subscriptions import analytics, fx, payments, services
from apps.subscriptions.models import BillingOccurrence, Category, Subscription

pytestmark = pytest.mark.django_db

NOW = datetime(2024, 1, 31, 12, tzinfo=UTC)
TODAY = NOW.date()


@pytest.fixture
def owner(client: Client, monkeypatch: pytest.MonkeyPatch) -> User:
    monkeypatch.setattr(timezone, "now", lambda: NOW)
    user = User.objects.create_user("report@example.test", email_verified_at=NOW)
    user.profile.timezone = "UTC"
    user.profile.locale = "en"
    user.profile.base_currency = "USD"
    user.profile.save()
    client.force_login(user)
    return user


def plan(
    user: User,
    unit: str = "month",
    amount: str = "10",
    *,
    currency: str = "USD",
    category: str = "Music",
    trial: date | None = None,
    interval: int = 1,
) -> Subscription:
    group, _ = Category.objects.get_or_create(
        owner=user, name=category, defaults={"color": "#223344"}
    )
    draft = Subscription(
        owner=user,
        category=group,
        name=category + " " + unit,
        amount=Decimal(amount),
        currency=currency,
        interval_unit=unit,
        interval_n=interval,
        anchor_date=trial or TODAY,
        trial_end=trial,
    )
    return services.save_subscription(user, draft, TODAY)


def test_t06_schedule_and_payment(client: Client, owner: User) -> None:
    monthly = plan(owner)
    annual = plan(owner, "year", "120", category="Games")
    page = client.get("/analytics/")
    assert page.status_code == 200
    report = page.context["report"]
    assert report.monthly.total == 20
    assert report.forecast_30.total == 140  # Jan 31 and Feb 29, inclusive.
    assert report.through_30 == date(2024, 2, 29)
    assert report.through_year == date(2025, 1, 30)
    assert report.forecast_year.total == 240
    assert report.paid.total is None
    assert report.start == date(2023, 2, 1)
    event = BillingOccurrence.objects.get(subscription=monthly, due_date=TODAY)
    payments.mark_paid(owner, monthly.pk, event.pk, Decimal("9.50"), NOW)
    page = client.get("/analytics/")
    report = page.context["report"]
    assert report.paid.total == Decimal("9.50")
    assert report.months[TODAY.replace(day=1)].total == Decimal("9.50")
    assert report.categories["Music"].total == Decimal("9.50")
    assert report.forecast_30.total == 130
    assert report.forecast_year.total == 230
    assert page.content.count(b"<table aria-labelledby=") == 2
    assert page.content.count(b"data-total=") == 2
    assert b"chart.umd.min.js" in page.content
    payments.skip(
        owner,
        monthly.pk,
        BillingOccurrence.objects.get(subscription=monthly, due_date=date(2024, 2, 29)).pk,
    )
    services.transition(owner, annual.pk, "cancel")
    report = client.get("/analytics/").context["report"]
    assert report.forecast_30.total is None
    assert report.forecast_year.total == 100
    assert report.monthly.total == 10
    services.transition(owner, monthly.pk, "archive")
    report = client.get("/dashboard/").context["report"]
    assert report.paid.total == Decimal("9.50")
    assert report.active == 0
    assert report.forecast_30.total is None


def test_trial_and_revisions(client: Client, owner: User) -> None:
    first = TODAY + timedelta(days=30)
    trial = plan(owner, "year", "120", trial=first)
    item = plan(owner)
    item.amount = Decimal("15")
    services.save_subscription(owner, item, TODAY + timedelta(days=1))
    page = client.get("/dashboard/")
    report = page.context["report"]
    assert report.active == 2
    assert report.trials[0].cost.total == 10
    assert report.monthly.total == 10
    assert report.forecast_30.total == 25
    assert report.forecast_year.total == 295
    assert trial.name.encode() in page.content
    after = analytics.report(owner, first, TODAY, first)
    assert after.monthly.total == 25
    assert not after.trials
    assert after.overdue.total == 25
    assert after.forecast_30.total == 120
    services.transition(owner, item.pk, "pause")
    assert client.get("/dashboard/").context["report"].monthly.total is None


def test_leap_boundaries(owner: User) -> None:
    item = plan(owner, "year", "2")
    BillingOccurrence.objects.filter(subscription=item).delete()
    start = date(2024, 2, 29)
    for offset in (-1, 0, 29, 30, 364, 365):
        BillingOccurrence.objects.create(
            subscription=item,
            due_date=start + timedelta(days=offset),
            planned_amount=Decimal("2"),
            currency="USD",
        )
    report = analytics.report(owner, start, start, start)
    assert report.overdue.total == 2
    assert report.forecast_30.total == 4
    assert report.forecast_year.total == 8
    assert report.through_year == date(2025, 2, 27)


def test_payment_dates_category_and_dst(client: Client, owner: User) -> None:
    owner.profile.timezone = "America/New_York"
    owner.profile.save()
    item = plan(owner)
    plan(owner, category="Other")
    # March 10 is 23 hours long. The due dates fall outside this reporting day.
    start = datetime(2024, 3, 10, 5, tzinfo=UTC)
    for n, hours in enumerate([-1, 0, 22, 23]):
        BillingOccurrence.objects.create(
            subscription=item,
            due_date=TODAY - timedelta(days=n + 1),
            status="paid",
            currency="USD",
            planned_amount=Decimal("90"),
            paid_amount=Decimal(n + 1),
            paid_at=start + timedelta(hours=hours),
        )
    filters = {"start": "2024-03-10", "end": "2024-03-10", "category": str(item.category_id)}
    page = client.get("/analytics/", filters)
    assert page.status_code == 200
    report = page.context["report"]
    assert report.paid.total == 5
    assert report.months[date(2024, 3, 1)].total == 5
    assert list(report.categories) == ["Music"]
    assert report.monthly.total == 10
    assert report.forecast_year.total == 120
    item.category.archived_at = NOW
    item.category.save()
    assert client.get("/analytics/", filters).context["report"].paid.total == 5


def test_missing_rates_and_currency_rounding(client: Client, owner: User) -> None:
    plan(owner)
    for _ in range(2):
        plan(owner, "year", "0.06", currency="EUR")
    plan(owner, currency="JPY")
    fx.save_rate(owner, "USD", "EUR", Decimal("0.5"))
    page = client.get("/analytics/")
    result = page.context["report"].monthly
    assert result.total == Decimal("10.01")
    assert result.missing == ["JPY"]
    assert b"Missing rates" in page.content and b"JPY" in page.content
    assert b"Known portion" in page.content
    assert b"1 EUR =" in page.content
    owner.profile.base_currency = "JPY"
    owner.profile.save()
    result = client.get("/dashboard/").context["report"].monthly
    assert result.total == 10 and set(result.missing) == {"USD", "EUR"}


def test_empty_and_scope(client: Client, owner: User) -> None:
    other = User.objects.create_user("other@example.test", email_verified_at=NOW)
    private = plan(other, category="Private")
    payments.mark_paid(
        other,
        private.pk,
        BillingOccurrence.objects.get(subscription=private, due_date=TODAY).pk,
        Decimal("54.32"),
        NOW,
    )
    for url in ("/dashboard/", "/analytics/"):
        assert Client().get(url).status_code == 302
        assert client.post(url).status_code == 405
        page = client.get(url)
        assert page.status_code == 200
        assert b"Private" not in page.content and b"54.32" not in page.content
    assert b"No subscriptions yet" in client.get("/dashboard/").content
    assert b"No payments in this period" in client.get("/analytics/").content
    assert client.get("/analytics/", {"category": str(private.category_id)}).status_code == 404
    assert client.get("/analytics/", {"category": str(uuid4())}).status_code == 404
    for invalid in [
        {"category": "bad"},
        {"start": "oops"},
        {"end": "2023-02-29"},
        {"start": "2024-01-30", "end": "2024-01-01"},
        {"end": "9999-12-31"},
    ]:
        response = client.get("/analytics/", invalid)
        assert response.status_code == 400
        assert response.context["form"].errors


def test_query_count(client: Client, owner: User) -> None:
    def counts() -> list[int]:
        result = []
        for url in ("/dashboard/", "/analytics/"):
            with CaptureQueriesContext(connection) as queries:
                assert client.get(url).status_code == 200
            result.append(len(queries))
        return result

    plan(owner)
    baseline = counts()
    for n in range(8):
        plan(owner, category=f"Company {n}")
    assert counts() == baseline


@pytest.mark.parametrize(
    ("unit", "amount", "interval", "expected"),
    [
        ("day", "24", 2, "365.2425"),
        ("week", "168", 2, "365.2425"),
        ("month", "30", 3, "10"),
        ("year", "240", 2, "10"),
    ],
)
def test_normalization(owner: User, unit: str, amount: str, interval: int, expected: str) -> None:
    item = plan(owner, unit, amount, interval=interval)
    assert analytics.monthly_cost(item) == Decimal(expected)


def test_trial_uses_scheduled_price_and_no_double_count(owner: User) -> None:
    first = TODAY + timedelta(days=3)
    trial = plan(owner, trial=first)
    trial.amount = Decimal("25")
    services.save_subscription(owner, trial, first)
    result = analytics.report(owner, TODAY, TODAY, TODAY)
    assert result.trials[0].cost.total == 25
    assert result.monthly.total is None
    assert result.forecast_30.total == 25
    assert analytics.report(owner, first, first, first).monthly.total == 25


def test_overdue_and_absent_rate_in_chart(client: Client, owner: User) -> None:
    item = plan(owner, currency="EUR")
    event = BillingOccurrence.objects.get(subscription=item, due_date=TODAY)
    payments.mark_paid(owner, item.pk, event.pk, Decimal("9.50"), NOW)
    BillingOccurrence.objects.create(
        subscription=item,
        due_date=TODAY - timedelta(days=1),
        currency="EUR",
        planned_amount=Decimal("3"),
    )
    page = client.get("/analytics/")
    assert page.context["report"].paid.total is None
    assert b"data-total=" not in page.content
    assert page.content.count(b"Missing rates") >= 3
    dashboard = client.get("/dashboard/")
    assert dashboard.context["report"].overdue.originals == {"EUR": Decimal("3")}
    assert b"status=overdue" in dashboard.content
    assert b"3.00 EUR" in dashboard.content


def test_history_default_and_monthly_rounding(owner: User) -> None:
    assert analytics.history_start(date(2024, 12, 31)) == date(2024, 1, 1)
    plan(owner)
    for _ in range(3):
        plan(owner, "year", "0.02")
    assert analytics.report(owner, TODAY, TODAY, TODAY).monthly.total == Decimal("10.01")


def test_category_name_collisions_and_fx_chart(client: Client, owner: User) -> None:
    for label, amount, code in [("items", "7", "USD"), ("<Music>", "12", "EUR")]:
        item = plan(owner, currency=code, category=label)
        event = BillingOccurrence.objects.get(subscription=item, due_date=TODAY)
        payments.mark_paid(owner, item.pk, event.pk, Decimal(amount), NOW)
    page = client.get("/analytics/")
    assert b"&lt;Music&gt;" in page.content
    assert b"items</th>" in page.content
    assert page.content.count(b"data-total=") == 1
    assert page.context["report"].paid.total == 7
    fx.save_rate(owner, "USD", "EUR", Decimal("1.5"))
    page = client.get("/analytics/")
    assert page.content.count(b"data-total=") == 3
    assert page.context["report"].paid.total == 25
    assert b"1 EUR =" in page.content
    assert page.context["report"].rates[0].rate == Decimal("1.5")
