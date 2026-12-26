from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.models import User
from apps.subscriptions import selectors
from apps.subscriptions.models import BillingOccurrence, OccurrenceStatus, validate_amount
from apps.subscriptions.services import lock_subscription


def _lock_event(owner: User, subscription_id: UUID, occurrence_id: UUID) -> BillingOccurrence:
    lock_subscription(owner, subscription_id)
    events = selectors.occurrences(owner, subscription_id).select_for_update(of=("self",))
    return get_object_or_404(events, pk=occurrence_id)


def _save_payment(
    event: BillingOccurrence, amount: Decimal, paid_at: datetime
) -> BillingOccurrence:
    validate_amount(amount, event.currency)
    if timezone.is_naive(paid_at) or paid_at.astimezone(UTC) > timezone.now():
        raise ValidationError(_("Provide a payment time with a time zone up to now."))
    event.paid_at = paid_at.astimezone(UTC)
    event.paid_amount = amount
    event.status = OccurrenceStatus.PAID
    event.save(update_fields=["paid_at", "paid_amount", "status"])
    return event


def _confirm(event: BillingOccurrence, amount: Decimal, paid_at: datetime) -> BillingOccurrence:
    if event.status == OccurrenceStatus.PAID:
        return event
    if event.status != OccurrenceStatus.PENDING:
        raise ValidationError(_("Only pending payments can be confirmed."))
    return _save_payment(event, amount, paid_at)


@transaction.atomic
def mark_paid(
    owner: User, subscription_id: UUID, occurrence_id: UUID, amount: Decimal, paid_at: datetime
) -> BillingOccurrence:
    return _confirm(_lock_event(owner, subscription_id, occurrence_id), amount, paid_at)


@transaction.atomic
def skip(owner: User, subscription_id: UUID, occurrence_id: UUID) -> BillingOccurrence:
    event = _lock_event(owner, subscription_id, occurrence_id)
    if event.status == OccurrenceStatus.SKIPPED:
        return event
    if event.status != OccurrenceStatus.PENDING:
        raise ValidationError(_("Only pending payments can be skipped."))
    event.status = OccurrenceStatus.SKIPPED
    event.save(update_fields=["status"])
    return event


@transaction.atomic
def correct_payment(
    owner: User,
    subscription_id: UUID,
    occurrence_id: UUID,
    amount: Decimal,
    paid_at: datetime,
    *,
    confirmed: bool,
) -> BillingOccurrence:
    event = _lock_event(owner, subscription_id, occurrence_id)
    if event.status != OccurrenceStatus.PAID or confirmed is not True:
        raise ValidationError(_("Confirm the correction of a recorded payment."))
    return _save_payment(event, amount, paid_at)


@transaction.atomic
def record_past_payment(
    owner: User, subscription_id: UUID, due_date: date, amount: Decimal, paid_at: datetime
) -> BillingOccurrence:
    item = lock_subscription(owner, subscription_id)
    today = timezone.localdate(timezone=ZoneInfo(owner.profile.timezone))
    if due_date >= today:
        raise ValidationError(_("Choose a past due date."))
    events = selectors.occurrences(owner, subscription_id).select_for_update(of=("self",))
    event = events.filter(due_date=due_date).first()
    if event is None:
        revisions = selectors.revisions(owner, item.pk)
        terms = revisions.filter(effective_date__lte=due_date).last() or revisions.first() or item
        event = BillingOccurrence.objects.create(
            subscription=item,
            due_date=due_date,
            planned_amount=terms.amount,
            currency=terms.currency,
        )
    return _confirm(event, amount, paid_at)
