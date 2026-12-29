from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.core.management.commands.run_jobs import cleanup_expired
from apps.notifications.delivery import claim, deliver
from apps.notifications.models import EmailDelivery, JobRun, Notification, ReminderPreference
from apps.notifications.scheduler import schedule
from apps.subscriptions import payments, services
from apps.subscriptions.models import BillingOccurrence, Category, Subscription

pytestmark = pytest.mark.django_db
START = datetime(2026, 3, 26, 8, tzinfo=UTC)
DAY = timedelta(days=1)
SLOT = START + timedelta(hours=1)
PREF = "/notifications/preferences/"


@pytest.fixture
def owner() -> User:
    return User.objects.create_user(
        "reminders@example.test", email_verified_at=START, date_joined=START
    )


def create(owner: User, days: int = 1, *, trial: bool = False) -> Subscription:
    category, _ = Category.objects.get_or_create(
        owner=owner, name="Music", defaults={"color": "#223344"}
    )
    today = START.astimezone(ZoneInfo(owner.profile.timezone)).date()
    due = today + days * DAY
    draft = Subscription(
        owner=owner,
        category=category,
        name="Private service",
        amount=Decimal("98.76"),
        currency="EUR",
        interval_unit="month",
        interval_n=1,
        anchor_date=due,
        trial_end=due if trial else None,
    )
    with patch("django.utils.timezone.now", return_value=START):
        return services.save_subscription(owner, draft, today)


def configure(
    owner: User,
    *,
    at: datetime = START,
    email: bool = True,
    enabled: bool = True,
    offsets: tuple[int, ...] = (1,),
) -> None:
    with patch("django.utils.timezone.now", return_value=at):
        preference = ReminderPreference.for_owner(owner)
        preference.configure(enabled, email, list(offsets))
        preference.save()


def run(at: datetime) -> None:
    with patch("django.utils.timezone.now", return_value=at):
        call_command("run_jobs", stdout=StringIO())


def test_default_and_no_retroactive_activation(owner: User) -> None:
    create(owner)
    run(SLOT - timedelta(seconds=1))
    assert not Notification.objects.exists()
    run(SLOT)
    run(SLOT)
    assert Notification.objects.get().offset == 1
    assert not EmailDelivery.objects.exists()
    configure(owner, at=SLOT + timedelta(minutes=5))
    run(SLOT + timedelta(minutes=6))
    assert not EmailDelivery.objects.exists()


def test_late_creation_enabling_and_new_offsets(owner: User) -> None:
    late = SLOT + timedelta(minutes=1)
    item = create(owner)
    Subscription.objects.filter(pk=item.pk).update(reminders_since=late)
    run(late)
    assert not Notification.objects.exists()
    configure(owner, enabled=False)
    create(owner)
    run(SLOT)
    configure(owner, at=late)
    run(late)
    assert not Notification.objects.exists()
    create(owner, 3)
    configure(owner, at=late, offsets=(1, 3))
    run(late)
    assert not Notification.objects.exists()
    run(SLOT + 2 * DAY)
    assert Notification.objects.get().offset == 1


@pytest.mark.parametrize("zone", ["Europe/Berlin", "America/New_York", "Pacific/Kiritimati"])
def test_local_calendar_and_dst(owner: User, zone: str) -> None:
    owner.profile.timezone = zone
    owner.profile.save()
    item = create(owner, 7)
    configure(owner, offsets=(1, 3, 7), email=False)
    for days in (3, 1):
        instant = datetime.combine(
            item.anchor_date - days * DAY, datetime.min.time(), ZoneInfo(zone)
        )
        instant = instant.replace(hour=9).astimezone(UTC)
        run(instant - timedelta(seconds=1))
        assert not Notification.objects.filter(offset=days).exists()
        run(instant)
        assert Notification.objects.filter(offset=days).count() == 1


def test_seven_days_and_channel_activation(owner: User) -> None:
    create(owner, 7)
    configure(owner, offsets=(1, 3, 7), email=False)
    configure(owner, at=SLOT + timedelta(seconds=1), offsets=(1, 3, 7))
    run(SLOT + timedelta(minutes=10))
    assert Notification.objects.get().offset == 7
    assert not EmailDelivery.objects.exists()
    run(SLOT + 4 * DAY)
    assert EmailDelivery.objects.get().notification.offset == 3
    run(SLOT + 6 * DAY)
    assert Notification.objects.count() == 3
    assert EmailDelivery.objects.count() == 2


def test_resume_and_disabled_intervals_do_not_backfill(owner: User) -> None:
    item = create(owner)
    configure(owner, offsets=(1, 3))
    with patch("django.utils.timezone.now", return_value=START):
        services.transition(owner, item.pk, "pause")
    late = SLOT + timedelta(minutes=1)
    with patch("django.utils.timezone.now", return_value=late):
        services.transition(owner, item.pk, "resume", item.anchor_date)
    run(late)
    assert not Notification.objects.exists()
    create(owner, 3)
    configure(owner, at=late, offsets=(1,))
    configure(owner, at=late, offsets=(1, 3))
    run(late)
    assert not Notification.objects.exists()


def test_cleanup_cutoff_and_sanitized_failure() -> None:
    cutoffs: list[datetime] = []

    def receive(sender: type[JobRun], cutoff: datetime, **kwargs: object) -> None:
        assert sender is JobRun
        cutoffs.append(cutoff)

    cleanup_expired.connect(receive)
    try:
        run(SLOT)
    finally:
        cleanup_expired.disconnect(receive)
    assert cutoffs == [SLOT - DAY]


def test_trial_catch_up_and_following_slots(
    owner: User, mailoutbox: list[mail.EmailMessage]
) -> None:
    create(owner, 7, trial=True)
    create(owner, 7)
    configure(owner, offsets=(1, 3, 7))
    run(SLOT + 4 * DAY)
    run(SLOT + 4 * DAY)
    assert set(Notification.objects.values_list("kind", "offset")) == {("trial", 3), ("payment", 3)}
    assert len(mailoutbox) == 2
    for message in mailoutbox:
        assert message.to == [owner.email]
        assert "Private service" not in message.body and "98.76" not in message.body
    run(SLOT + 6 * DAY)
    assert Notification.objects.filter(offset=1).count() == 2
    run(SLOT + 7 * DAY)
    assert len(mailoutbox) == 4


def test_paid_skipped_paused_past_and_disabled(owner: User) -> None:
    paid, skipped, paused = create(owner), create(owner), create(owner)
    with patch("django.utils.timezone.now", return_value=START):
        payments.mark_paid(
            owner,
            paid.pk,
            BillingOccurrence.objects.filter(subscription=paid).earliest("due_date").pk,
            Decimal("10"),
            START,
        )
        payments.skip(
            owner,
            skipped.pk,
            BillingOccurrence.objects.filter(subscription=skipped).earliest("due_date").pk,
        )
        services.transition(owner, paused.pk, "pause")
    run(SLOT)
    create(owner)
    run(SLOT + DAY)
    configure(owner, enabled=False)
    create(owner, 3)
    run(SLOT + 2 * DAY)
    assert not Notification.objects.exists()


def test_atomic_rollback_and_recovery(owner: User) -> None:
    item = create(owner)
    configure(owner)
    with patch("django.utils.timezone.now", return_value=SLOT):
        with patch.object(EmailDelivery.objects, "create", side_effect=RuntimeError("private")):
            with pytest.raises(RuntimeError):
                schedule(owner, item.pk)
        assert not Notification.objects.exists()
        assert schedule(owner, item.pk) == 1
        leased = claim()
        assert leased and claim() is None
    with patch("django.utils.timezone.now", return_value=SLOT + timedelta(seconds=61)):
        new = claim()
        assert new and new.lease_token != leased.lease_token
        assert deliver(leased) == "expired"
        assert deliver(new) == "sent"


def test_retry_limit_and_isolation(owner: User, caplog: pytest.LogCaptureFixture) -> None:
    configure(owner)
    create(owner)
    create(owner)
    with patch("django.core.mail.EmailMessage.send", side_effect=[OSError("private"), 1]):
        run(SLOT)
    assert EmailDelivery.objects.filter(state="sent").count() == 1
    row = EmailDelivery.objects.get(state="pending")
    assert row.attempts == 1 and row.next_attempt_at == SLOT + timedelta(minutes=1)
    with patch("django.core.mail.EmailMessage.send", return_value=0) as send:
        for minute in [1, 3, 7, 15, 31]:
            run(SLOT + timedelta(minutes=minute))
        assert send.call_count == 4
    row.refresh_from_db()
    assert row.state == "failed" and row.attempts == 5
    assert "private" not in caplog.text and owner.email not in caplog.text


@pytest.mark.parametrize("change", ["paid", "disabled", "past", "success"])
def test_retry_rechecks_and_stable_id(
    owner: User, change: str, mailoutbox: list[mail.EmailMessage]
) -> None:
    item = create(owner)
    configure(owner)
    with patch("django.core.mail.EmailMessage.send", autospec=True, side_effect=OSError) as send:
        run(SLOT)
    message_id = send.call_args.args[0].extra_headers["Message-ID"]
    if change == "disabled":
        configure(owner, at=SLOT, email=False)
    if change == "paid":
        with patch("django.utils.timezone.now", return_value=SLOT):
            payments.mark_paid(
                owner,
                item.pk,
                BillingOccurrence.objects.filter(subscription=item).earliest("due_date").pk,
                Decimal("10"),
                SLOT,
            )
    run(SLOT + (DAY if change == "past" else timedelta(minutes=1)))
    row = EmailDelivery.objects.get()
    if change == "success":
        assert row.state == "sent" and row.attempts == 2
        assert row.provider_message_id == message_id == mailoutbox[0].extra_headers["Message-ID"]
    else:
        assert row.state == "canceled" and not mailoutbox


def test_preferences_and_inbox(client: Client, owner: User) -> None:
    assert client.get("/notifications/").status_code == 302
    client.force_login(owner)
    assert client.get(PREF).context["form"].initial["offsets"] == [1]
    assert client.post(PREF, {"enabled": "on"}).status_code == 400
    assert client.post(PREF, {"enabled": "on", "offsets": ["5"]}).status_code == 400
    assert client.post(PREF, {"email_enabled": "on"}).status_code == 400
    with patch("django.utils.timezone.now", return_value=START):
        assert client.post(PREF, {"enabled": "on", "offsets": ["1", "7"]}).status_code == 302
    create(owner)
    run(SLOT)
    note = Notification.objects.get()
    url = f"/notifications/{note.pk}/read/"
    assert client.get(url).status_code == 405
    assert b"Private service" in client.get("/notifications/?unread=1").content
    other = User.objects.create_user("other@example.test", email_verified_at=timezone.now())
    client.force_login(other)
    assert b"Private service" not in client.get("/notifications/").content
    assert client.post(url).status_code == 404
    assert client.post("/notifications/read-all/").status_code == 302
    note.refresh_from_db()
    assert note.read_at is None
    assert client.post(PREF, {}).status_code == 302
    assert ReminderPreference.objects.get(owner=owner).offsets == [1, 7]
    client.force_login(owner)
    for path in [url, "/notifications/read-all/", PREF]:
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(owner)
        assert csrf.post(path).status_code == 403
    assert client.post(url).status_code == 302
    note.refresh_from_db()
    first = note.read_at
    assert first and b"Private service" not in client.get("/notifications/?unread=1").content
    client.post(url)
    note.refresh_from_db()
    assert first == note.read_at


def test_worker_health_and_interrupted_run() -> None:
    with pytest.raises(CommandError):
        call_command("check_worker")
    old = JobRun.objects.create()
    run(SLOT)
    old.refresh_from_db()
    assert old.status == "interrupted"
    with patch("django.utils.timezone.now", return_value=SLOT):
        call_command("check_worker")
    with patch("django.utils.timezone.now", return_value=SLOT + timedelta(minutes=4)):
        with pytest.raises(CommandError):
            call_command("check_worker")
    with patch("apps.core.management.commands.run_jobs.process", side_effect=ValueError("private")):
        with pytest.raises(CommandError, match="Job failed"):
            call_command("run_jobs")
    with pytest.raises(CommandError):
        call_command("check_worker")


@pytest.mark.django_db(transaction=True)
def test_concurrent_jobs(owner: User) -> None:
    create(owner)
    configure(owner)

    def worker(_: int) -> None:
        try:
            call_command("run_jobs", stdout=StringIO())
        finally:
            connections.close_all()

    with patch("django.utils.timezone.now", return_value=SLOT), ThreadPoolExecutor(2) as pool:
        list(pool.map(worker, range(2)))
    assert Notification.objects.count() == EmailDelivery.objects.count() == 1
