from datetime import date, timedelta
from typing import Final
from uuid import UUID
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.models import User
from apps.subscriptions import selectors
from apps.subscriptions.models import (
    BillingOccurrence,
    OccurrenceStatus,
    ReplacedRevision,
    ScheduleRevision,
    ScheduleTerms,
    Subscription,
    SubscriptionStatus,
)
from apps.subscriptions.schedule import due_dates

TERM_FIELDS: Final = (
    "amount",
    "currency",
    "interval_n",
    "interval_unit",
    "anchor_date",
    "trial_end",
)


def copy_terms(source: ScheduleTerms, target: ScheduleTerms) -> None:
    for field in TERM_FIELDS:
        setattr(target, field, getattr(source, field))


def record_terms(subscription: Subscription, on: date, terms: ScheduleTerms) -> None:
    """The subscription lock serializes changes to every date, including missing rows."""
    revision, created = ScheduleRevision.objects.get_or_create(
        subscription=subscription,
        effective_date=on,
        defaults={field: getattr(terms, field) for field in TERM_FIELDS},
    )
    if not created:
        old = ReplacedRevision(revision=revision)
        copy_terms(revision, old)
        old.save()
        copy_terms(terms, revision)
        revision.save(update_fields=TERM_FIELDS)


def lock_subscription(owner: User, subscription_id: UUID) -> Subscription:
    return get_object_or_404(
        selectors.subscriptions(owner).select_for_update(of=("self",)), pk=subscription_id
    )


@transaction.atomic
def save_subscription(owner: User, draft: Subscription, effective_date: date) -> Subscription:
    today = timezone.localdate(timezone=ZoneInfo(owner.profile.timezone))
    if effective_date < today:
        raise ValidationError(_("Choose today or a later date."))
    creating = draft._state.adding
    if creating:
        item = draft
        item.reminders_since = timezone.now()
        item.owner = owner
        effective_date = today
    else:
        item = lock_subscription(owner, draft.pk)
        if item.archived_at:
            raise ValidationError(_("Archived subscriptions are read-only."))

    categories = selectors.categories(owner).select_for_update()
    category = get_object_or_404(categories, pk=draft.category_id)
    if category.archived_at and (creating or category.pk != item.category_id):
        raise ValidationError(_("Select an available category."))
    if draft.catalog_service_id and (
        creating or draft.catalog_service_id != item.catalog_service_id
    ):
        get_object_or_404(
            selectors.active_services().select_for_update(), pk=draft.catalog_service_id
        )

    item.name = draft.name
    item.category = category
    item.catalog_service = draft.catalog_service
    item.notes = draft.notes
    if creating:
        item.save()
        record_terms(item, today, item)
        _sync_schedule(item, today, today)
        return item

    schedule = selectors.revisions(owner, item.pk)
    current = schedule.filter(effective_date__lte=today).last()
    if current is None:
        record_terms(item, today, item)
    if effective_date == today:
        copy_terms(draft, item)
    elif current:
        copy_terms(current, item)
    item.save()
    previous = schedule.filter(effective_date__lte=effective_date).last()
    if previous is None or any(getattr(previous, f) != getattr(draft, f) for f in TERM_FIELDS):
        record_terms(item, effective_date, draft)
    _sync_schedule(item, today, _recovery_start(item, today))
    return item


def actions_for(item: Subscription) -> list[str]:
    if item.archived_at:
        return []
    match item.status:
        case SubscriptionStatus.ACTIVE:
            return ["pause", "cancel", "archive"]
        case SubscriptionStatus.PAUSED:
            return ["resume", "cancel", "archive"]
        case _:
            return ["resume", "archive"]


@transaction.atomic
def transition(
    owner: User, subscription_id: UUID, action: str, anchor_date: date | None = None
) -> None:
    item = lock_subscription(owner, subscription_id)
    if action not in actions_for(item):
        raise ValidationError(_("This action is unavailable. Reload the subscription."))
    today = timezone.localdate(timezone=ZoneInfo(owner.profile.timezone))
    if action != "resume" and item.status == SubscriptionStatus.ACTIVE:
        _sync_schedule(item, today, _recovery_start(item, today), end=today)
    if action == "resume":
        item.reminders_since = timezone.now()
        if anchor_date is None or anchor_date < today:
            raise ValidationError(_("Choose today or a later date."))
        schedule = selectors.revisions(owner, item.pk)
        current = schedule.filter(effective_date__lte=today).last()
        if current:
            copy_terms(current, item)
        previous_anchor = item.anchor_date
        item.status = SubscriptionStatus.ACTIVE
        item.pause_at = item.cancel_at = None
        item.anchor_date = anchor_date
        item.trial_end = None
        record_terms(item, today, item)
        # A scheduled price must not restore the old cycle or bill inside the pause.
        for future in schedule.filter(effective_date__gt=today):
            if future.anchor_date == previous_anchor or future.anchor_date < anchor_date:
                future.anchor_date = anchor_date
                future.trial_end = None
                record_terms(item, future.effective_date, future)
    else:
        if action == "pause":
            item.status = SubscriptionStatus.PAUSED
            item.pause_at = today
        elif action == "cancel":
            item.status = SubscriptionStatus.CANCELED
            item.cancel_at = today
            item.pause_at = None
        else:
            item.archived_at = timezone.now()
        selectors.occurrences(owner, item.pk).filter(
            status=OccurrenceStatus.PENDING, due_date__gte=today
        ).update(status=OccurrenceStatus.VOID)
    item.save()
    if action == "resume":
        _sync_schedule(item, today, today)


def _sync_schedule(
    item: Subscription, today: date, start: date, *, end: date | None = None
) -> None:
    """Reconcile a locked subscription, preserving confirmed and historical rows."""
    if item.archived_at or item.status != SubscriptionStatus.ACTIVE:
        return
    if end is None:
        end = today + timedelta(days=367)
    if start >= end:
        return
    revisions = list(selectors.revisions(item.owner, item.pk).filter(effective_date__lt=end))
    expected: dict[date, ScheduleRevision] = {}
    for index, terms in enumerate(revisions):
        stop = revisions[index + 1].effective_date if index + 1 < len(revisions) else end
        for due in due_dates(
            terms.anchor_date,
            terms.interval_unit,
            terms.interval_n,
            max(start, terms.effective_date),
            stop,
        ):
            expected[due] = terms

    existing = (
        selectors.occurrences(item.owner, item.pk)
        .filter(due_date__gte=start, due_date__lt=end)
        .select_related(None)
    )
    changed: list[BillingOccurrence] = []
    for event in existing:
        revision = expected.pop(event.due_date, None)
        if event.status in (OccurrenceStatus.PAID, OccurrenceStatus.SKIPPED):
            continue
        if revision is None:
            if event.status == OccurrenceStatus.PENDING and event.due_date >= today:
                event.status = OccurrenceStatus.VOID
                changed.append(event)
        elif event.due_date >= today and (
            event.status == OccurrenceStatus.VOID
            or event.planned_amount != revision.amount
            or event.currency != revision.currency
        ):
            event.status = OccurrenceStatus.PENDING
            event.planned_amount = revision.amount
            event.currency = revision.currency
            changed.append(event)
    if changed:
        BillingOccurrence.objects.bulk_update(changed, ["status", "planned_amount", "currency"])
    if expected:
        BillingOccurrence.objects.bulk_create(
            [
                BillingOccurrence(
                    subscription=item,
                    due_date=due,
                    planned_amount=terms.amount,
                    currency=terms.currency,
                )
                for due, terms in expected.items()
            ],
            batch_size=500,
        )


def _recovery_start(item: Subscription, today: date) -> date:
    """Find the uncovered part of the active cycle under the subscription lock."""
    revisions = selectors.revisions(item.owner, item.pk)
    initial = revisions.first()
    if initial is None:
        record_terms(item, today, item)
        return today
    # A manual fact can predate registration. Only a forecast proves coverage.
    events = selectors.occurrences(item.owner, item.pk)
    last_plan = (
        events.filter(status=OccurrenceStatus.PENDING).values_list("due_date", flat=True).last()
    )
    if last_plan is not None and last_plan >= today:
        return today
    start = initial.effective_date
    if last_plan is not None:
        start = max(start, last_plan + timedelta(days=1))
    # A resume resets the anchor. Exclude an earlier voided forecast across the pause.
    for revision in revisions.filter(effective_date__gt=start, effective_date__lte=today):
        if (
            revision.anchor_date >= revision.effective_date
            and events.filter(
                status=OccurrenceStatus.VOID,
                due_date__gte=start,
                due_date__lt=revision.effective_date,
            ).exists()
        ):
            start = revision.effective_date
    return start


@transaction.atomic
def materialize(owner: User, subscription_id: UUID) -> Subscription | None:
    item = lock_subscription(owner, subscription_id)
    if item.archived_at or item.status != SubscriptionStatus.ACTIVE:
        return None
    today = timezone.localdate(timezone=ZoneInfo(owner.profile.timezone))
    _sync_schedule(item, today, _recovery_start(item, today))
    return item
