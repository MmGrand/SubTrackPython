from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import StringIO
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, models, transaction
from django.db.models.deletion import ProtectedError, RestrictedError
from django.http import Http404
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Currency, User
from apps.subscriptions import selectors
from apps.subscriptions.models import (
    BillingOccurrence,
    CatalogService,
    Category,
    IntervalUnit,
    OccurrenceStatus,
    ScheduleRevision,
    Subscription,
    validate_amount,
)

pytestmark = pytest.mark.django_db

ANCHOR = date(2026, 12, 31)
PRICE = Decimal("12.34")


@pytest.fixture
def owner() -> User:
    return User.objects.create_user("owner@example.test", email_verified_at=timezone.now())


@pytest.fixture
def other() -> User:
    return User.objects.create_user("other@example.test", email_verified_at=timezone.now())


@pytest.fixture
def category(owner: User) -> Category:
    return Category.objects.create(owner=owner, name="Music", color="#6042EF")


@pytest.fixture
def subscription(category: Category) -> Subscription:
    return Subscription.objects.create(
        owner=category.owner,
        category=category,
        name="Music lessons",
        amount=PRICE,
        currency=Currency.EUR,
        interval_unit=IntervalUnit.MONTH,
        anchor_date=ANCHOR,
    )


@pytest.fixture
def revision(subscription: Subscription) -> ScheduleRevision:
    return ScheduleRevision.objects.create(
        subscription=subscription,
        effective_date=ANCHOR,
        amount=PRICE,
        currency=Currency.EUR,
        interval_unit=IntervalUnit.MONTH,
        anchor_date=ANCHOR,
    )


@pytest.fixture
def occurrence(subscription: Subscription) -> BillingOccurrence:
    return BillingOccurrence.objects.create(
        subscription=subscription,
        due_date=ANCHOR,
        planned_amount=PRICE,
        currency=Currency.EUR,
    )


def test_valid_terms_and_payment(
    subscription: Subscription,
    revision: ScheduleRevision,
    occurrence: BillingOccurrence,
) -> None:
    for terms in (subscription, revision):
        terms.trial_end = ANCHOR
        terms.interval_n = 365
        terms.full_clean()
        terms.save()
        terms.refresh_from_db()
        assert terms.amount == Decimal("12.3400")
        assert terms.interval_n == 365
    occurrence.full_clean()
    occurrence.status = OccurrenceStatus.PAID
    occurrence.paid_amount = Decimal("12.31")
    occurrence.paid_at = timezone.now()
    occurrence.full_clean()
    occurrence.save()
    occurrence.refresh_from_db()
    assert occurrence.paid_amount == Decimal("12.31")
    assert occurrence.paid_at is not None


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity", "0.001", "100000000000000"])
def test_decimal_validator(value: str) -> None:
    with pytest.raises(ValidationError):
        validate_amount(Decimal(value), "EUR")


def test_input_precision(subscription: Subscription) -> None:
    validate_amount(Decimal("99999999999999.99"), "USD")
    validate_amount(Decimal("999.0000"), "JPY")
    with pytest.raises(ValidationError):
        validate_amount(PRICE, "JPY")
    with pytest.raises(ValidationError):
        validate_amount(PRICE, "XYZ")
    for value in (1.25, Decimal("1.00001"), Decimal("1.005"), Decimal("NaN")):
        with pytest.raises(ValidationError), transaction.atomic():
            Subscription.objects.filter(pk=subscription.pk).update(amount=value)
    subscription.refresh_from_db()
    assert subscription.amount == PRICE


def reject_update(obj: models.Model, **changes: Any) -> None:
    for field, value in changes.items():
        setattr(obj, field, value)
    with pytest.raises(ValidationError):
        obj.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        type(obj)._default_manager.filter(pk=obj.pk).update(**changes)
    obj.refresh_from_db()


@pytest.mark.parametrize("value", ["1.0001", "NaN"])
def test_postgres_rejects_invalid_amount(subscription: Subscription, value: str) -> None:
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE subscriptions_subscription SET amount = %s WHERE id = %s",
            [Decimal(value), subscription.pk],
        )


@pytest.mark.parametrize("value", [1.5, Decimal("1.5"), "1.5", True])
def test_interval_is_never_truncated(
    subscription: Subscription, revision: ScheduleRevision, value: Any
) -> None:
    for obj in (subscription, revision):
        obj.interval_n = value
        with pytest.raises(ValidationError):
            obj.full_clean()
        with pytest.raises(ValidationError), transaction.atomic():
            obj.save()
        obj.refresh_from_db()
        assert obj.interval_n == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": Decimal("0")},
        {"amount": Decimal("-0.01")},
        {"currency": "JPY"},
        {"currency": "XXX"},
        {"interval_n": 0},
        {"interval_n": 366},
        {"interval_unit": "hour"},
        {"trial_end": ANCHOR - timedelta(days=1)},
    ],
)
def test_invalid_terms(
    subscription: Subscription, revision: ScheduleRevision, changes: dict[str, Any]
) -> None:
    for obj in (subscription, revision):
        reject_update(obj, **changes)


def test_invalid_status_and_payment(
    subscription: Subscription, occurrence: BillingOccurrence
) -> None:
    reject_update(subscription, status="invalid")
    reject_update(occurrence, status="overdue")
    reject_update(occurrence, planned_amount=Decimal("0"))
    reject_update(occurrence, currency="JPY")
    reject_update(occurrence, status=OccurrenceStatus.PAID)
    reject_update(occurrence, paid_at=timezone.now(), paid_amount=PRICE)
    for value in (Decimal("0"), Decimal("-1"), Decimal("0.12")):
        reject_update(
            occurrence,
            currency="JPY",
            planned_amount=Decimal("2"),
            status=OccurrenceStatus.PAID,
            paid_amount=value,
            paid_at=timezone.now(),
        )


def test_overdue_uses_local_day(occurrence: BillingOccurrence, owner: User) -> None:
    owner.profile.timezone = "Pacific/Auckland"
    owner.profile.save()
    occurrence = selectors.get_occurrence(owner, occurrence.subscription_id, occurrence.pk)
    with patch("django.utils.timezone.now", return_value=datetime(2026, 12, 31, 15, tzinfo=UTC)):
        occurrence.due_date = date(2027, 1, 1)
        assert not occurrence.overdue
        occurrence.due_date -= timedelta(days=1)
        assert occurrence.overdue
        occurrence.status = OccurrenceStatus.SKIPPED
        assert not occurrence.overdue


def test_unique_per_subscription(revision: ScheduleRevision, occurrence: BillingOccurrence) -> None:
    for obj in (revision, occurrence):
        with pytest.raises(IntegrityError), transaction.atomic():
            obj.pk = None
            obj.save(force_insert=True)


def test_category_unique_per_account(owner: User, other: User, category: Category) -> None:
    Category.objects.create(owner=other, name=category.name, color=category.color)
    for name in (" Music ", "MUSIC", "   "):
        with pytest.raises(IntegrityError), transaction.atomic():
            Category.objects.create(owner=owner, name=name, color=category.color)


def test_cross_owner(
    owner: User,
    other: User,
    category: Category,
    subscription: Subscription,
    revision: ScheduleRevision,
    occurrence: BillingOccurrence,
) -> None:
    foreign = Category.objects.create(owner=other, name="Work", color="#223344")
    reject_update(subscription, category=foreign)
    reject_update(subscription, owner=other)
    with pytest.raises(IntegrityError), transaction.atomic():
        Category.objects.filter(pk=category.pk).update(owner=other)

    assert selectors.get_category(owner, category.pk) == category
    assert selectors.get_subscription(owner, subscription.pk) == subscription
    assert selectors.get_revision(owner, subscription.pk, revision.pk) == revision
    assert selectors.get_occurrence(owner, subscription.pk, occurrence.pk) == occurrence
    with pytest.raises(Http404):
        selectors.get_category(other, category.pk)
    with pytest.raises(Http404):
        selectors.get_subscription(other, subscription.pk)
    with pytest.raises(Http404):
        selectors.get_revision(other, subscription.pk, revision.pk)
    with pytest.raises(Http404):
        selectors.get_occurrence(other, subscription.pk, occurrence.pk)

    second = Subscription.objects.get(pk=subscription.pk)
    second.id = uuid4()
    second.save(force_insert=True)
    with pytest.raises(Http404):
        selectors.get_occurrence(owner, second.pk, occurrence.pk)
    with pytest.raises(Http404):
        selectors.get_revision(owner, second.pk, revision.pk)


def test_archive_and_cascade(
    owner: User,
    other: User,
    category: Category,
    subscription: Subscription,
    revision: ScheduleRevision,
    occurrence: BillingOccurrence,
) -> None:
    service = CatalogService.objects.create(name="Library", icon_key="books")
    subscription.catalog_service = service
    subscription.archived_at = timezone.now()
    subscription.save()
    category.archived_at = timezone.now()
    category.save()
    service.is_active = False
    service.save()
    assert not selectors.available_categories(owner).exists()
    assert not selectors.active_services().exists()
    history = selectors.get_subscription(owner, subscription.pk)
    assert history.category == category and history.catalog_service == service
    history.full_clean()
    new = Subscription(
        owner=owner,
        category=category,
        name="New",
        amount=PRICE,
        currency=Currency.EUR,
        interval_unit=IntervalUnit.MONTH,
        anchor_date=ANCHOR,
    )
    with pytest.raises(ValidationError, match="category"):
        new.full_clean()
    assert selectors.get_occurrence(owner, history.pk, occurrence.pk) == occurrence
    with pytest.raises(RestrictedError):
        category.delete()
    with pytest.raises(ProtectedError):
        service.delete()
    owner.delete()
    assert not Category.objects.exists() and not Subscription.objects.exists()
    assert not ScheduleRevision.objects.exists() and not BillingOccurrence.objects.exists()
    assert CatalogService.objects.exists() and User.objects.filter(pk=other.pk).exists()


def test_catalog_seed_is_repeatable() -> None:
    call_command("loaddata", "catalog_services", stdout=StringIO())
    initial = list(selectors.active_services())
    assert len(initial) == 10
    for service in initial:
        service.full_clean()
        assert service.icon_key in {"cinema", "music", "cloud", "fitness", "design", "books"}
    call_command("loaddata", "catalog_services", stdout=StringIO())
    assert list(selectors.active_services()) == initial
    assert CatalogService.objects.count() == 10
    assert not Subscription.objects.exists()


def test_admin_catalog_permissions(client: Client, owner: User) -> None:
    url = reverse("admin:subscriptions_catalogservice_add")
    assert client.get(url).status_code == 302
    client.force_login(owner)
    assert client.get(url).status_code == 302
    owner.is_staff = True
    owner.save()
    assert client.get(url).status_code == 403
    owner.user_permissions.add(Permission.objects.get(codename="add_catalogservice"))
    assert (
        client.post(url, {"name": "Library", "icon_key": "books", "is_active": "on"}).status_code
        == 302
    )
    assert CatalogService.objects.get().name == "Library"


def test_admin_scope(
    client: Client,
    owner: User,
    category: Category,
    subscription: Subscription,
    revision: ScheduleRevision,
    occurrence: BillingOccurrence,
) -> None:
    staff = User.objects.create_superuser("staff@example.test", "test-only-password")
    client.force_login(staff)
    objects = (category, subscription, revision, occurrence)
    for obj in objects:
        route = f"admin:subscriptions_{obj._meta.model_name}"
        assert client.get(reverse(f"{route}_add")).status_code == 403
        assert client.get(reverse(f"{route}_change", args=[obj.pk])).status_code == 404
        assert client.get(reverse(f"{route}_changelist")).context["cl"].result_count == 0

    owner.is_staff = True
    owner.save()
    owner.user_permissions.add(*Permission.objects.filter(content_type__app_label="subscriptions"))
    client.force_login(owner)
    for obj in objects:
        route = f"admin:subscriptions_{obj._meta.model_name}"
        url = reverse(f"{route}_change", args=[obj.pk])
        assert client.get(url).status_code == 200
        assert client.post(url, {"name": "Changed"}).status_code == 403
        assert client.post(reverse(f"{route}_delete", args=[obj.pk])).status_code == 403
    subscription.refresh_from_db()
    assert subscription.name == "Music lessons"
