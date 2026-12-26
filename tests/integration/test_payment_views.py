from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.subscriptions import services
from apps.subscriptions.models import BillingOccurrence, Category, Subscription

pytestmark = pytest.mark.django_db

NOW = datetime(2024, 1, 31, 12, tzinfo=UTC)
FACT = {"amount": "9.50", "paid_date": "2024-01-31", "paid_time": "11:00"}


@pytest.fixture
def owner(client: Client, monkeypatch: pytest.MonkeyPatch) -> User:
    monkeypatch.setattr(timezone, "now", lambda: NOW)
    user = User.objects.create_user("month@example.test", email_verified_at=NOW)
    user.profile.timezone = "Europe/Moscow"
    user.profile.locale = "en"
    user.profile.save()
    client.force_login(user)
    return user


def subscription(user: User, name: str = "Monthly lessons") -> Subscription:
    group, _ = Category.objects.get_or_create(
        owner=user, name="Arts", defaults={"color": "#223344"}
    )
    draft = Subscription(
        owner=user,
        category=group,
        name=name,
        amount=Decimal("12.50"),
        currency="EUR",
        interval_unit="month",
        interval_n=1,
        anchor_date=NOW.date(),
    )
    return services.save_subscription(user, draft, NOW.date())


@pytest.fixture
def event(owner: User) -> BillingOccurrence:
    return BillingOccurrence.objects.get(subscription=subscription(owner), due_date=NOW.date())


def url(event: BillingOccurrence, action: str) -> str:
    return reverse("payment-action", args=(event.subscription_id, event.pk, action))


def test_calendar_months_and_read_only(client: Client, event: BillingOccurrence) -> None:
    for month, due in [("2024-01", 31), ("2024-02", 29), ("2024-03", 31)]:
        response = client.get(
            "/calendar/", {"month": month, "subscription": str(event.subscription_id)}
        )
        assert response.status_code == 200
        assert response.context["page"][0].due_date.isoformat() == f"{month}-{due}"
        assert f"start={month}-{due}" in response.content.decode()
        assert sum(count for week in response.context["weeks"] for _, count in week) == 1
        assert b"12.50 EUR" in response.content
    assert client.get("/calendar/").context["month"] == date(2024, 1, 1)
    assert b'rel="next"' not in client.get("/calendar/?month=2025-01").content
    assert client.get("/calendar/?month=2025-02").status_code == 400
    assert client.get(url(event, "pay")).status_code == 200
    assert client.get(url(event, "skip")).status_code == 200
    assert BillingOccurrence.objects.exclude(status="pending").count() == 0


def test_pay_history_local_boundaries_and_repeat(client: Client, event: BillingOccurrence) -> None:
    pay = url(event, "pay") + "?source=calendar&month=2024-01&status=pending"
    response = client.post(pay, FACT)
    assert response.status_code == 302
    assert response.headers["Location"] == "/calendar/?month=2024-01&status=pending"
    assert client.post(pay, {**FACT, "amount": "18"}).status_code == 302
    event.refresh_from_db()
    assert event.paid_at == datetime(2024, 1, 31, 8, tzinfo=UTC)
    assert event.paid_amount == Decimal("9.50")
    assert client.post(url(event, "skip")).status_code == 400
    assert client.get(url(event, "pay")).status_code == 400
    feb = BillingOccurrence.objects.get(subscription=event.subscription, due_date=date(2024, 2, 29))
    assert client.post(url(feb, "pay"), {**FACT, "paid_time": "00:00"}).status_code == 302
    response = client.get("/payments/?by=payment&start=2024-01-31&end=2024-01-31")
    assert list(response.context["page"]) == [event, feb]
    assert b"9.50 EUR" in response.content and b"12.50 EUR" in response.content
    assert b"Mark paid" not in response.content
    assert not client.get("/payments/?by=payment&end=2024-01-30").context["page"]
    assert list(client.get("/payments/?status=paid&end=2024-01-31").context["page"]) == [event]


def test_skip_changed_status_and_csrf(
    client: Client, owner: User, event: BillingOccurrence
) -> None:
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(owner)
    skip = url(event, "skip")
    assert strict.get(skip).status_code == 200
    assert strict.post(skip).status_code == 403
    assert (
        strict.post(skip, {"csrfmiddlewaretoken": strict.cookies["csrftoken"].value}).status_code
        == 302
    )
    assert client.post(skip).status_code == 302
    assert client.post(url(event, "pay"), FACT).status_code == 400
    event.refresh_from_db()
    assert event.status == "skipped" and event.paid_amount is None
    feb = BillingOccurrence.objects.get(subscription=event.subscription, due_date=date(2024, 2, 29))
    assert client.get(url(feb, "pay")).status_code == 200
    services.transition(owner, event.subscription_id, "pause")
    assert client.post(url(feb, "pay"), FACT).status_code == 400
    assert client.get("/payments/?status=void").context["page"]
    assert not client.get("/payments/?by=payment").context["page"]


def test_owner_scope(client: Client, owner: User, event: BillingOccurrence) -> None:
    other = User.objects.create_user("private@example.test", email_verified_at=NOW)
    foreign = subscription(other, "Hidden name")
    private = BillingOccurrence.objects.filter(subscription=foreign).earliest("due_date")
    for route in ["/payments/", "/calendar/"]:
        assert b"Hidden name" not in client.get(route).content
        assert client.get(route, {"subscription": str(foreign.pk)}).status_code == 404
        assert client.get(route, {"subscription": "broken"}).status_code == 400
        assert Client().get(route).status_code == 302
    for action in ("pay", "skip"):
        for parent, child in [
            (foreign.pk, private.pk),
            (event.subscription_id, private.pk),
            (foreign.pk, event.pk),
            (uuid4(), event.pk),
        ]:
            path = reverse("payment-action", args=(parent, child, action))
            assert client.get(path).status_code == client.post(path, FACT).status_code == 404
        assert Client().post(url(event, action), FACT).status_code == 302
    assert client.get(url(event, "other")).status_code == 404
    assert client.put(url(event, "pay")).status_code == 405
    assert not BillingOccurrence.objects.exclude(status="pending").exists()


@pytest.mark.parametrize(
    "query",
    [
        "/calendar/?month=2024-1",
        "/calendar/?month=2024-13",
        "/calendar/?month=0000-01",
        "/payments/?start=2024-02-31",
        "/payments/?start=2024-03-01&end=2024-02-01",
        "/payments/?status=skipped&by=payment",
        "/payments/?end=9999-12-31",
        "/payments/?status=unknown",
    ],
)
def test_bad_filters(client: Client, owner: User, query: str) -> None:
    response = client.get(query)
    assert response.status_code == 400 and response.context["form"].errors


@pytest.mark.parametrize(
    "overrides",
    [
        {"amount": "0"},
        {"amount": "1.234"},
        {"amount": "NaN"},
        {"paid_date": "2024-02-01"},
        {"paid_time": ""},
        {"paid_time": "16:01"},
        {"paid_date": "9999-01-01"},
    ],
)
def test_invalid_payment(
    client: Client, event: BillingOccurrence, overrides: dict[str, str]
) -> None:
    response = client.post(url(event, "pay"), {**FACT, **overrides})
    assert response.status_code == 400 and response.context["form"].errors
    event.refresh_from_db()
    assert event.status == "pending" and event.paid_at is None


def test_dst_and_yen(client: Client, owner: User, event: BillingOccurrence) -> None:
    owner.profile.timezone = "America/New_York"
    owner.profile.save()
    event.currency = "JPY"
    event.planned_amount = Decimal("1200")
    event.save()
    path = url(event, "pay")
    assert client.post(path, FACT).status_code == 400
    for day, clock in [("2023-03-12", "02:30"), ("2023-11-05", "01:30")]:
        response = client.post(path, {"amount": "100", "paid_date": day, "paid_time": clock})
        assert response.status_code == 400 and "paid_time" in response.context["form"].errors
    assert client.post(path, {**FACT, "amount": "1100", "paid_time": "06:59"}).status_code == 302


def test_local_month_overdue_and_archive(
    client: Client, owner: User, event: BillingOccurrence, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(timezone, "now", lambda: NOW + timedelta(hours=10))
    assert client.get("/calendar/").context["month"] == date(2024, 2, 1)
    assert list(client.get("/payments/?status=overdue").context["page"]) == [event]
    services.transition(owner, event.subscription_id, "archive")
    assert client.post(url(event, "pay"), FACT).status_code == 302
    assert list(client.get("/payments/?by=payment").context["page"]) == [event]


def test_empty_and_pagination(client: Client, owner: User) -> None:
    assert b"No matching payments" in client.get("/calendar/").content
    assert b"No matching payments" in client.get("/payments/").content
    item = subscription(owner)
    BillingOccurrence.objects.bulk_create(
        [
            BillingOccurrence(
                subscription=item,
                due_date=NOW.date() - timedelta(days=n),
                planned_amount=Decimal("1"),
                currency="EUR",
            )
            for n in range(1, 31)
        ]
    )
    response = client.get("/calendar/?status=pending&month=2024-01&page=2")
    assert response.context["page"].paginator.count == 31
    assert len(response.context["page"]) == 6
    assert b"status=pending&amp;month=2024-01&amp;page=1" in response.content


def test_query_count_does_not_grow_with_events(client: Client, owner: User) -> None:
    subscription(owner)
    with CaptureQueriesContext(connection) as single:
        client.get("/calendar/")
    for n in range(5):
        subscription(owner, f"Workshop {n}")
    with CaptureQueriesContext(connection) as several:
        response = client.get("/calendar/")
    assert response.context["page"].paginator.count == 6
    assert len(several) == len(single)


def test_russian_payment_and_history(client: Client, owner: User, event: BillingOccurrence) -> None:
    owner.profile.locale = "ru"
    owner.profile.save()
    path = url(event, "pay")
    assert 'value="12,50"' in client.get(path).content.decode()
    assert client.post(path, {**FACT, "amount": "8,75"}).status_code == 302
    history = client.get("/payments/?by=payment")
    assert "История оплат" in history.content.decode()
    assert "8,75 EUR" in history.content.decode()
    assert b"2024-01-31" in history.content


def test_form_after_schedule_change(client: Client, owner: User, event: BillingOccurrence) -> None:
    path = url(event, "skip")
    assert client.get(path).status_code == 200
    services.transition(owner, event.subscription_id, "pause")
    assert client.post(path).status_code == 400
    event.refresh_from_db()
    assert event.status == "void"
