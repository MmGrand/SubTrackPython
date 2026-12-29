import logging
from datetime import timedelta
from uuid import uuid4

from django.core.mail import EmailMessage
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone, translation
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from apps.notifications.models import EmailDelivery, Notification, ReminderPreference
from apps.notifications.scheduler import latest_slot, reminder_kind
from apps.subscriptions import selectors
from apps.subscriptions.models import OccurrenceStatus, SubscriptionStatus

logger = logging.getLogger(__name__)
State = EmailDelivery.State
MAX_ATTEMPTS = 5


@transaction.atomic
def claim() -> EmailDelivery | None:
    now = timezone.now()
    ready = Q(state=State.PENDING, next_attempt_at__lte=now) | Q(
        state=State.SENDING, lease_until__lte=now
    )
    row = (
        EmailDelivery.objects.select_for_update(skip_locked=True)
        .filter(ready)
        .order_by("next_attempt_at", "pk")
        .first()
    )
    if row:
        row.state = State.SENDING
        row.lease_until = now + timedelta(seconds=60)
        row.lease_token = uuid4()
        row.save(update_fields=["state", "lease_until", "lease_token"])
    return row


def message_for(note: Notification) -> EmailMessage | None:
    owner = note.owner
    item = note.subscription
    if (
        item.owner_id != owner.pk
        or not owner.is_active
        or not owner.email_verified_at
        or item.status != SubscriptionStatus.ACTIVE
        or item.archived_at
    ):
        return None
    pref = ReminderPreference.for_owner(owner)
    slot = latest_slot(item, pref, note.due_date, timezone.now())
    if not slot or slot[0] != note.offset or not pref.email_since or pref.email_since >= slot[1]:
        return None
    if (
        not selectors.occurrences(owner, item.pk)
        .filter(due_date=note.due_date, status=OccurrenceStatus.PENDING)
        .exists()
        or reminder_kind(item, note.due_date) != note.kind
    ):
        return None
    with translation.override(owner.profile.locale):
        subject = _("SubTrack reminder")
        body = (
            _("Your trial ends on %(date)s.")
            if note.kind == "trial"
            else _("A payment is due on %(date)s.")
        ) % {"date": date_format(note.due_date, "DATE_FORMAT")}
        body += "\n\n" + _("Open Notifications in SubTrack for details.")
        return EmailMessage(
            subject, body, to=[owner.email], headers={"Message-ID": f"<{note.pk}@subtrack.local>"}
        )


def deliver(row: EmailDelivery) -> str:
    owned = EmailDelivery.objects.filter(
        pk=row.pk, state=State.SENDING, lease_token=row.lease_token
    )
    if row.attempts >= MAX_ATTEMPTS:
        owned.update(state=State.FAILED, lease_token=None, lease_until=None)
        return State.FAILED
    note = (
        Notification.objects.select_related("owner__profile", "subscription")
        .filter(pk=row.pk, subscription__owner_id=F("owner_id"))
        .first()
    )
    message = message_for(note) if note else None
    if message is None:
        owned.update(state=State.CANCELED, lease_token=None, lease_until=None)
        return State.CANCELED
    if not owned.filter(lease_until__gt=timezone.now()).update(attempts=row.attempts + 1):
        return "expired"
    try:
        sent = message.send() == 1
    except Exception:
        # SMTP and third-party backends can include the recipient in their exceptions.
        sent = False
    if sent:
        state = State.SENT
    else:
        state = State.FAILED if row.attempts + 1 >= MAX_ATTEMPTS else State.PENDING
        logger.warning("smtp_delivery_error attempt=%d state=%s", row.attempts + 1, state)
    owned.update(
        state=state,
        lease_token=None,
        lease_until=None,
        next_attempt_at=timezone.now() + timedelta(minutes=2**row.attempts),
        provider_message_id=message.extra_headers["Message-ID"] if sent else "",
    )
    return state
