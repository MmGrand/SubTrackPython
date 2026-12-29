from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.notifications.models import EmailDelivery, Notification, ReminderPreference
from apps.subscriptions import selectors, services
from apps.subscriptions.models import OccurrenceStatus, Subscription


def latest_slot(
    item: Subscription, preference: ReminderPreference, due: date, now: datetime
) -> tuple[int, datetime] | None:
    zone = ZoneInfo(item.owner.profile.timezone)
    if not preference.enabled_since or due <= now.astimezone(zone).date():
        return None
    # Shortest lead time first. Only the most recent elapsed slot survives a restart.
    for days in preference.offsets:
        local = datetime.combine(due - timedelta(days=days), time(9), zone)
        slot = local.astimezone(UTC)
        since = max(
            item.reminders_since, preference.enabled_since, getattr(preference, f"day_{days}")
        )
        if since < slot <= now:
            return days, slot
    return None


def reminder_kind(item: Subscription, due: date) -> str:
    terms = selectors.revisions(item.owner, item.pk).filter(effective_date__lte=due).last()
    return "trial" if terms and terms.trial_end == due else "payment"


@transaction.atomic
def schedule(owner: User, subscription_id: UUID) -> int:
    item = services.materialize(owner, subscription_id)
    if item is None or not owner.is_active or not owner.email_verified_at:
        return 0
    preference = ReminderPreference.for_owner(owner)
    if not preference.enabled_since or not preference.offsets:
        return 0
    now = timezone.now()
    today = timezone.localdate(now, ZoneInfo(owner.profile.timezone))
    upcoming = selectors.occurrences(owner, item.pk).filter(
        status=OccurrenceStatus.PENDING,
        due_date__gt=today,
        due_date__lte=today + timedelta(days=max(preference.offsets)),
    )
    created_count = 0
    for due in upcoming.values_list("due_date", flat=True):
        slot = latest_slot(item, preference, due, now)
        if slot is None:
            continue
        days, scheduled_at = slot
        # The trial and first payment share a single logical event.
        key = f"{item.pk}:{due}:{days}"
        notification, created = Notification.objects.get_or_create(
            owner=owner,
            event_key=key,
            defaults={
                "kind": partial(reminder_kind, item, due),
                "subscription": item,
                "due_date": due,
                "offset": days,
            },
        )
        if created:
            created_count += 1
            if preference.email_since and preference.email_since < scheduled_at:
                EmailDelivery.objects.create(notification=notification, next_attempt_at=now)
    return created_count
