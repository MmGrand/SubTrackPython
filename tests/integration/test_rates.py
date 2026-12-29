from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.subscriptions import fx, selectors
from apps.subscriptions.models import BillingOccurrence, Category, FXRate, Subscription

pytestmark = pytest.mark.django_db

URL = "/settings/rates/"
PAIR = {"source_currency": "EUR", "base_currency": "RUB", "rate": "1.23456789"}


@pytest.fixture
def owner(client: Client) -> User:
    user = User.objects.create_user("fx@example.test", email_verified_at=timezone.now())
    user.profile.locale = "en"
    user.profile.save()
    client.force_login(user)
    return user


def test_settings_edit_and_base_change(client: Client, owner: User) -> None:
    assert URL.encode() in client.get("/settings/").content
    assert client.get(URL).content.count(b'name="rate"') == 9
    assert client.post(URL, PAIR).status_code == 302
    entry = FXRate.objects.get(owner=owner)
    assert entry.rate == Decimal("1.23456789")
    assert b"1.23456789" in client.get(URL).content
    old = entry.updated_at
    assert client.post(URL, {**PAIR, "rate": "10"}).status_code == 302
    entry.refresh_from_db()
    assert entry.rate == 10 and entry.updated_at >= old
    assert b'value="10"' in client.get(URL).content
    assert client.post(URL, {**PAIR, "rate": "0.00000001"}).status_code == 302
    assert b'value="0.00000001"' in client.get(URL).content
    assert client.post(URL, {**PAIR, "rate": "10"}).status_code == 302
    owner.profile.base_currency = "JPY"
    owner.profile.save()
    assert client.post(URL, PAIR).status_code == 400
    assert not selectors.exchange_rates(owner)
    assert client.post(URL, {**PAIR, "base_currency": "JPY", "rate": "15"}).status_code == 302
    assert selectors.exchange_rates(owner)["EUR"].rate == 15
    owner.profile.base_currency = "RUB"
    owner.profile.save()
    assert selectors.exchange_rates(owner)["EUR"].rate == 10
    assert FXRate.objects.count() == 2


def test_scope_and_csrf(client: Client, owner: User) -> None:
    assert Client().get(URL).status_code == 302
    assert Client().post(URL, PAIR).status_code == 302
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(owner)
    assert strict.post(URL, PAIR).status_code == 403
    assert client.put(URL).status_code == 405
    other = User.objects.create_user("other@example.test", email_verified_at=timezone.now())
    fx.save_rate(other, "RUB", "EUR", Decimal("7.456"))
    assert b"7.456" not in client.get(URL).content
    assert client.post(URL, {**PAIR, "owner": str(other.pk)}).status_code == 302
    assert selectors.exchange_rates(other)["EUR"].rate == Decimal("7.456")
    assert selectors.exchange_rates(owner)["EUR"].rate == Decimal(PAIR["rate"])
    owner.delete()
    assert FXRate.objects.get().owner == other


@pytest.mark.parametrize(
    "value", ["-3", "0", "NaN", "Infinity", "0.123456789", "10000000000", "abc", ""]
)
def test_invalid_input(client: Client, owner: User, value: str) -> None:
    assert client.post(URL, {**PAIR, "rate": value}).status_code == 400
    assert not FXRate.objects.exists()


@pytest.mark.parametrize(
    ("base", "source"), [("USD", "USD"), ("XXX", "EUR"), ("RUB", "XXX"), ("RUB", "RUB")]
)
def test_bad_pair(client: Client, owner: User, base: str, source: str) -> None:
    data = {**PAIR, "base_currency": base, "source_currency": source}
    assert client.post(URL, data).status_code == 400
    with pytest.raises(IntegrityError), transaction.atomic():
        FXRate.objects.create(owner=owner, **data)


def test_constraints(owner: User) -> None:
    fx.save_rate(owner, "RUB", "EUR", Decimal("0.00000001"))
    with pytest.raises(IntegrityError), transaction.atomic():
        FXRate.objects.create(owner=owner, **PAIR)
    for invalid in [Decimal(0), Decimal("-0.1")]:
        with pytest.raises(IntegrityError), transaction.atomic():
            FXRate.objects.update(rate=invalid)
    for mistake in [0.1, Decimal("0.000000019"), Decimal("NaN")]:
        with pytest.raises(ValidationError):
            FXRate.objects.update(rate=mistake)


def test_local_input(client: Client, owner: User) -> None:
    owner.profile.locale = "ru"
    owner.profile.save()
    assert client.post(URL, {**PAIR, "rate": "12,3456"}).status_code == 302
    page = client.get(URL).content.decode()
    assert "Курсы валют" in page and 'value="12,3456"' in page


def test_filtered_totals_across_pages(client: Client, owner: User) -> None:
    today = timezone.localdate()
    group = Category.objects.create(owner=owner, name="Synthetic", color="#112233")
    item = Subscription.objects.create(
        owner=owner,
        category=group,
        name="Art",
        currency="EUR",
        amount=Decimal("1"),
        interval_unit="month",
        interval_n=1,
        anchor_date=today,
    )
    BillingOccurrence.objects.bulk_create(
        [
            BillingOccurrence(
                subscription=item,
                due_date=today + timedelta(days=n),
                currency="EUR",
                planned_amount=Decimal("1"),
            )
            for n in range(-1, 27)
        ]
    )
    BillingOccurrence.objects.create(
        subscription=item,
        due_date=today + timedelta(days=27),
        currency="JPY",
        planned_amount=Decimal(300),
    )
    BillingOccurrence.objects.create(
        subscription=item,
        due_date=today + timedelta(days=28),
        currency="RUB",
        planned_amount=Decimal(20),
        status="paid",
        paid_at=timezone.now(),
        paid_amount=Decimal("9.50"),
    )
    for n, status in enumerate(["skipped", "void"], start=29):
        BillingOccurrence.objects.create(
            subscription=item,
            due_date=today + timedelta(days=n),
            currency="USD",
            planned_amount=Decimal(78),
            status=status,
        )
    other = User.objects.create_user("other@example.test")
    fx.save_rate(other, "RUB", "EUR", Decimal("9.123"))
    page = client.get("/payments/")
    assert page.context["estimates"]["upcoming"].total is None
    assert b"No rates available" in page.content
    assert b"9.123" not in page.content
    fx.save_rate(owner, "RUB", "EUR", Decimal("0.005"))
    response = client.get("/payments/?page=2")
    totals = response.context["estimates"]
    assert totals["upcoming"].originals == {"EUR": Decimal(27), "JPY": Decimal(300)}
    assert totals["upcoming"].total == Decimal("0.14")
    assert totals["past_due"].total == Decimal("0.01")
    assert totals["paid"].total == Decimal("9.50")
    assert b"Known portion" in response.content and b"300 JPY" in response.content
    assert b"0.14 RUB" in response.content and b"#pair-JPY" in response.content
    paid = client.get("/payments/?by=payment")
    assert list(paid.context["estimates"]) == ["paid"]
    assert not client.get("/payments/?status=skipped").context["estimates"]
    month = client.get("/calendar/", {"month": today.strftime("%Y-%m"), "status": "pending"})
    next_month = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    remaining = (next_month - today).days
    assert month.context["estimates"]["upcoming"].originals["EUR"] == min(27, remaining)
    fx.save_rate(owner, "RUB", "JPY", Decimal("0.5"))
    assert client.get("/payments/").context["estimates"]["upcoming"].total == Decimal("150.14")
    owner.profile.base_currency = "JPY"
    owner.profile.save()
    changed = client.get("/payments/").context["estimates"]
    assert changed["upcoming"].total == 300
    assert changed["upcoming"].missing == ["EUR"]
    assert changed["paid"].total is None
    fx.save_rate(owner, "JPY", "RUB", Decimal(3))
    assert client.get("/payments/?by=payment").context["estimates"]["paid"].total == 29
    fx.save_rate(owner, "JPY", "RUB", Decimal(4))
    assert client.get("/payments/?by=payment").context["estimates"]["paid"].total == 38
    assert BillingOccurrence.objects.get(status="paid").paid_amount == Decimal("9.50")
