from concurrent.futures import ThreadPoolExecutor
from copy import copy
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import StringIO
from threading import Barrier
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connections
from django.http import Http404
from django.utils import timezone

from apps.accounts.models import User
from apps.subscriptions import payments, selectors, services
from apps.subscriptions.models import BillingOccurrence, Category, Subscription

pytestmark = pytest.mark.django_db

NOW = datetime(2024, 1, 31, 12, tzinfo=UTC)
TODAY = NOW.date()
DAY = timedelta(days=1)
PRICE = Decimal("12.50")


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def owner() -> User:
    return User.objects.create_user("billing@example.test")


def create(owner: User, anchor: date = TODAY, unit: str = "month") -> Subscription:
    category, _ = Category.objects.get_or_create(
        owner=owner, name="Music", defaults={"color": "#223344"}
    )
    draft = Subscription(
        owner=owner,
        category=category,
        name="Lessons",
        amount=PRICE,
        currency="EUR",
        interval_unit=unit,
        interval_n=1,
        anchor_date=anchor,
        trial_end=anchor if anchor > TODAY else None,
    )
    today = timezone.localdate(timezone=ZoneInfo(owner.profile.timezone))
    return services.save_subscription(owner, draft, today)


def jobs() -> str:
    output = StringIO()
    call_command("run_jobs", stdout=output)
    return output.getvalue()


def test_trial_and_old_anchor(owner: User) -> None:
    old = create(owner, date(2000, 1, 31))
    events = selectors.occurrences(owner, old.pk)
    assert list(events.values_list("due_date", flat=True)[:3]) == [
        TODAY,
        date(2024, 2, 29),
        date(2024, 3, 31),
    ]
    trial = create(owner, TODAY + 14 * DAY, "week")
    assert selectors.occurrences(owner, trial.pk).earliest("due_date").due_date == TODAY + 14 * DAY


def test_worker_recovers_and_repeats(owner: User) -> None:
    item = create(owner, TODAY - 8 * DAY, "day")
    events = selectors.occurrences(owner, item.pk)
    assert events.count() == 367
    assert events.latest("due_date").due_date == TODAY + 366 * DAY
    original = list(events.values_list("pk", flat=True))
    with patch("django.utils.timezone.now", return_value=NOW + 400 * DAY):
        assert "processed: 1" in jobs()
        assert events.count() == 767
        assert events.get(due_date=TODAY + 399 * DAY).overdue
        assert not events.get(due_date=TODAY + 400 * DAY).overdue
        jobs()
        assert list(events.values_list("pk", flat=True)[:367]) == original
        assert events.count() == 767
        assert events.latest("due_date").due_date == TODAY + 766 * DAY


def test_outage_spanning_new_cycle_and_horizon(owner: User) -> None:
    item = create(owner, TODAY, "day")
    draft = copy(item)
    draft.amount = Decimal("25.75")
    draft.anchor_date = TODAY + 380 * DAY
    draft.interval_unit = "week"
    services.save_subscription(owner, draft, TODAY + 375 * DAY)
    events = selectors.occurrences(owner, item.pk)
    assert events.count() == 367
    with patch("django.utils.timezone.now", return_value=NOW + 400 * DAY):
        jobs()
        assert events.get(due_date=TODAY + 374 * DAY).planned_amount == PRICE
        assert not events.filter(
            due_date__gte=TODAY + 375 * DAY, due_date__lt=draft.anchor_date
        ).exists()
        assert events.get(due_date=draft.anchor_date).planned_amount == draft.amount
        assert events.get(due_date=draft.anchor_date + 7 * DAY).overdue


@pytest.mark.parametrize("operation", ["edit", "pause"])
def test_recover_before_user_change(owner: User, operation: str) -> None:
    item = create(owner, TODAY, "day")
    events = selectors.occurrences(owner, item.pk)
    with patch("django.utils.timezone.now", return_value=NOW + 400 * DAY):
        if operation == "pause":
            services.transition(owner, item.pk, operation)
            assert not events.filter(due_date__gte=TODAY + 400 * DAY).exists()
        else:
            draft = copy(item)
            draft.amount = Decimal("15.25")
            services.save_subscription(owner, draft, TODAY + 400 * DAY)
            assert events.get(due_date=TODAY + 400 * DAY).planned_amount == draft.amount
        assert events.get(due_date=TODAY + 399 * DAY).planned_amount == PRICE
        assert events.filter(due_date__lt=TODAY + 400 * DAY).count() == 400


def test_local_horizons_and_legacy(owner: User) -> None:
    other = User.objects.create_user("west@example.test")
    for user, zone, local in [
        (owner, "Pacific/Kiritimati", TODAY + DAY),
        (other, "Pacific/Pago_Pago", TODAY),
    ]:
        user.profile.timezone = zone
        user.profile.save()
        item = create(user, TODAY - DAY, "day")
        events = selectors.occurrences(user, item.pk)
        assert events.earliest("due_date").due_date == local
        assert events.latest("due_date").due_date == local + 366 * DAY
    legacy = Subscription.objects.create(
        owner=owner,
        category=Category.objects.get(owner=owner),
        name="Legacy",
        anchor_date=TODAY - 10 * DAY,
        interval_unit="day",
        amount=PRICE,
        currency="EUR",
    )
    assert "processed: 3" in jobs()
    assert selectors.revisions(owner, legacy.pk).get().effective_date == TODAY + DAY
    assert selectors.occurrences(owner, legacy.pk).count() == 367


def test_reconcile_tariff_and_cycle(owner: User) -> None:
    item = create(owner)
    events = selectors.occurrences(owner, item.pk)
    first, second, third, fourth = list(events[:4])
    payments.mark_paid(owner, item.pk, second.pk, Decimal("10.55"), NOW)
    payments.skip(owner, item.pk, third.pk)
    draft = copy(item)
    draft.amount = Decimal("20.30")
    draft.currency = "USD"
    services.save_subscription(owner, draft, TODAY + DAY)
    assert events.get(pk=first.pk).planned_amount == PRICE
    assert events.get(pk=fourth.pk).planned_amount == draft.amount
    draft.interval_unit = "week"
    draft.anchor_date = TODAY + DAY
    services.save_subscription(owner, draft, TODAY + DAY)
    jobs()
    assert events.get(pk=fourth.pk).status == "void"
    assert events.get(due_date=TODAY + DAY).currency == "USD"
    assert events.get(pk=second.pk).paid_amount == Decimal("10.55")
    assert events.get(pk=second.pk).currency == "EUR"
    assert events.get(pk=third.pk).status == "skipped"
    assert events.get(pk=third.pk).planned_amount == PRICE
    assert events.get(pk=first.pk).status == "pending"


@pytest.mark.parametrize("action", ["pause", "cancel", "archive"])
def test_stop_and_restart(owner: User, action: str) -> None:
    item = create(owner, TODAY, "day")
    events = selectors.occurrences(owner, item.pk)
    draft = copy(item)
    draft.amount = Decimal("33.33")
    services.save_subscription(owner, draft, TODAY + 12 * DAY)
    with patch("django.utils.timezone.now", return_value=NOW + DAY):
        services.transition(owner, item.pk, action)
        assert "processed: 0" in jobs()
        assert events.get(due_date=TODAY).overdue
        assert events.filter(status="void").count() == 366
    if action != "archive":
        with patch("django.utils.timezone.now", return_value=NOW + 6 * DAY):
            services.transition(owner, item.pk, "resume", TODAY + 8 * DAY)
            jobs()
            assert events.filter(status="pending", due_date__lt=TODAY + 8 * DAY).count() == 1
            assert events.get(due_date=TODAY + 8 * DAY).planned_amount == PRICE
            assert events.get(due_date=TODAY + 12 * DAY).planned_amount == draft.amount


def test_void_and_resume_after_long_pause(owner: User) -> None:
    item = create(owner, TODAY, "day")
    events = selectors.occurrences(owner, item.pk)
    services.transition(owner, item.pk, "pause")
    event = events[0]
    with pytest.raises(ValidationError):
        payments.mark_paid(owner, item.pk, event.pk, PRICE, NOW)
    with pytest.raises(ValidationError):
        payments.skip(owner, item.pk, event.pk)
    with patch("django.utils.timezone.now", return_value=NOW + 500 * DAY):
        services.transition(owner, item.pk, "resume", TODAY + 502 * DAY)
    with patch("django.utils.timezone.now", return_value=NOW + 510 * DAY):
        jobs()
        assert not events.filter(status="pending", due_date__lt=TODAY + 502 * DAY).exists()
        assert events.get(due_date=TODAY + 502 * DAY).overdue
        assert events.get(pk=event.pk).status == "void"


def test_confirm_skip_correct(owner: User) -> None:
    item = create(owner)
    first, second, third = list(selectors.occurrences(owner, item.pk)[:3])
    with patch("django.utils.timezone.now", return_value=NOW + DAY):
        assert first.overdue
        paid = payments.mark_paid(owner, item.pk, first.pk, PRICE, NOW + DAY)
        assert not paid.overdue
        assert payments.mark_paid(owner, item.pk, first.pk, Decimal(1), NOW).paid_amount == PRICE
        with pytest.raises(ValidationError):
            payments.skip(owner, item.pk, first.pk)
        with pytest.raises(ValidationError):
            payments.correct_payment(owner, item.pk, first.pk, Decimal(1), NOW, confirmed=False)
        fixed = payments.correct_payment(
            owner, item.pk, first.pk, Decimal("9.01"), NOW, confirmed=True
        )
        assert fixed.paid_amount == Decimal("9.01") and fixed.planned_amount == PRICE
        assert fixed.paid_at == NOW
        assert payments.skip(owner, item.pk, second.pk).status == "skipped"
        assert payments.skip(owner, item.pk, second.pk).status == "skipped"
        with pytest.raises(ValidationError):
            payments.mark_paid(owner, item.pk, second.pk, PRICE, NOW)
        with pytest.raises(ValidationError):
            payments.correct_payment(owner, item.pk, third.pk, PRICE, NOW, confirmed=True)


def test_manual_and_validation(owner: User) -> None:
    item = create(owner)
    events = selectors.occurrences(owner, item.pk)
    for invalid in [Decimal("NaN"), Decimal("0"), Decimal("0.001")]:
        with pytest.raises(ValidationError):
            payments.record_past_payment(owner, item.pk, TODAY - DAY, invalid, NOW)
    for invalid_time in [NOW.replace(tzinfo=None), NOW + DAY]:
        with pytest.raises(ValidationError):
            payments.record_past_payment(owner, item.pk, TODAY - DAY, PRICE, invalid_time)
    assert not events.filter(due_date__lt=TODAY).exists()
    with pytest.raises(ValidationError):
        payments.record_past_payment(owner, item.pk, TODAY, PRICE, NOW)
    event = payments.record_past_payment(owner, item.pk, TODAY - DAY, Decimal("9.90"), NOW)
    assert event.planned_amount == PRICE and event.paid_amount == Decimal("9.90")
    assert payments.record_past_payment(owner, item.pk, TODAY - DAY, PRICE, NOW).pk == event.pk
    draft = copy(item)
    draft.amount = Decimal(120)
    draft.currency = "JPY"
    services.save_subscription(owner, draft, TODAY + DAY)
    with patch("django.utils.timezone.now", return_value=NOW + 4 * DAY):
        with pytest.raises(ValidationError):
            payments.record_past_payment(owner, item.pk, TODAY + DAY, PRICE, NOW)
        past = payments.record_past_payment(owner, item.pk, TODAY + DAY, Decimal(100), NOW)
        assert past.currency == "JPY" and past.planned_amount == Decimal(120)
        due = events.get(due_date=TODAY)
        assert payments.record_past_payment(owner, item.pk, TODAY, PRICE, NOW).pk == due.pk


def test_owner_scope(owner: User) -> None:
    other = User.objects.create_user("other@example.test")
    item, another = create(owner), create(other)
    event = selectors.occurrences(owner, item.pk)[0]
    with pytest.raises(Http404):
        payments.mark_paid(other, item.pk, event.pk, PRICE, NOW)
    with pytest.raises(Http404):
        payments.skip(other, another.pk, event.pk)
    with pytest.raises(Http404):
        payments.record_past_payment(other, item.pk, TODAY - DAY, PRICE, NOW)
    with pytest.raises(Http404):
        services.materialize(other, item.pk)
    assert selectors.payment_history(other, TODAY, TODAY + DAY).get().subscription == another
    assert selectors.payment_history(owner, TODAY, TODAY + DAY, status="paid").count() == 0


@pytest.mark.parametrize("month,day,hours", [(3, 10, 23), (11, 3, 25)])
def test_actual_local_window(owner: User, month: int, day: int, hours: int) -> None:
    owner.profile.timezone = "America/New_York"
    owner.profile.save()
    start = date(2024, month, day)
    zone = ZoneInfo(owner.profile.timezone)
    midnight = datetime(2024, month, day, tzinfo=zone).astimezone(UTC)
    end = midnight + timedelta(hours=hours)
    item = create(owner, TODAY, "week")
    with patch("django.utils.timezone.now", return_value=end + DAY):
        for event, instant in zip(
            selectors.occurrences(owner, item.pk)[:4],
            [midnight - timedelta(seconds=1), midnight, end - timedelta(seconds=1), end],
            strict=True,
        ):
            payments.mark_paid(owner, item.pk, event.pk, Decimal("0.10"), instant)
    history = selectors.payment_history(owner, start, start + DAY, by_payment=True)
    assert list(history.values_list("paid_at", flat=True)) == [end - timedelta(seconds=1), midnight]
    assert sum(
        value for value in history.values_list("paid_amount", flat=True) if value is not None
    ) == Decimal("0.20")


@pytest.mark.django_db(transaction=True)
def test_parallel_worker_and_payment(owner: User) -> None:
    item = create(owner, TODAY, "day")
    events = selectors.occurrences(owner, item.pk)
    event = events[0]
    barrier = Barrier(4, timeout=15)

    def run(operation: str) -> None:
        try:
            connections["default"].ensure_connection()
            barrier.wait()
            if operation == "worker":
                jobs()
            else:
                payments.mark_paid(User.objects.get(pk=owner.pk), item.pk, event.pk, PRICE, NOW)
        finally:
            connections.close_all()

    with patch("django.utils.timezone.now", return_value=NOW + DAY):
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(run, ["worker", "worker", "payment", "payment"]))
    assert events.count() == 368
    assert BillingOccurrence.objects.get(status="paid").pk == event.pk
