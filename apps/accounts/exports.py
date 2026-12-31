import csv
import json
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from io import StringIO
from itertools import batched
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.db.models import Case, Exists, F, OuterRef, QuerySet, When
from django.utils import timezone

from apps.accounts.models import Profile, User
from apps.imports.models import DetectionCandidate, ImportedTransaction, PreviewRow
from apps.imports.services import accessible
from apps.notifications.models import EmailDelivery, Notification, ReminderPreference
from apps.subscriptions.models import (
    BillingOccurrence,
    Category,
    FXRate,
    ReplacedRevision,
    ScheduleRevision,
    Subscription,
)

TERMS = ("amount", "currency", "interval_unit", "interval_n", "anchor_date", "trial_end")
SUBSCRIPTIONS = (
    "id",
    "category_id",
    "catalog_service_id",
    "name",
    "status",
    *TERMS,
    "pause_at",
    "cancel_at",
    "archived_at",
    "notes",
    "reminders_since",
)
PAYMENTS = (
    "id",
    "subscription_id",
    "due_date",
    "planned_amount",
    "currency",
    "status",
    "paid_amount",
    "paid_at",
)


def collections(owner: User) -> Iterator[tuple[str, QuerySet[Any], tuple[str, ...]]]:
    batches = accessible(owner)
    notes = Notification.objects.filter(owner=owner, subscription__owner=owner)
    yield "categories", Category.objects.filter(owner=owner), ("id", "name", "color", "archived_at")
    yield "subscriptions", Subscription.objects.filter(owner=owner), SUBSCRIPTIONS
    yield (
        "revisions",
        ScheduleRevision.objects.filter(subscription__owner=owner),
        (
            "id",
            "subscription_id",
            "effective_date",
            *TERMS,
        ),
    )
    yield (
        "replaced_revisions",
        ReplacedRevision.objects.filter(revision__subscription__owner=owner),
        (
            "id",
            "revision_id",
            "replaced_at",
            *TERMS,
        ),
    )
    yield "payments", BillingOccurrence.objects.filter(subscription__owner=owner), PAYMENTS
    yield (
        "rates",
        FXRate.objects.filter(owner=owner),
        (
            "id",
            "base_currency",
            "source_currency",
            "rate",
            "updated_at",
        ),
    )
    yield (
        "imports",
        batches,
        (
            "id",
            "source_label",
            "created_at",
            "expires_at",
            "total",
            "invalid",
            "conflicts",
            "imported",
            "decision",
            "revision",
        ),
    )
    yield (
        "preview_rows",
        PreviewRow.objects.filter(batch__in=batches),
        (
            "batch_id",
            "line",
            "data",
            "errors",
            "repeated",
            "existing",
            "decision",
        ),
    )
    yield (
        "transactions",
        ImportedTransaction.objects.filter(owner=owner, batch__owner=owner),
        (
            "id",
            "batch_id",
            "candidate_id",
            "source_label",
            "line",
            "transaction_date",
            "raw_description",
            "normalized_merchant",
            "amount",
            "currency",
            "direction",
            "external_id",
        ),
    )
    yield (
        "candidates",
        DetectionCandidate.objects.filter(owner=owner),
        (
            "id",
            "merchant",
            "currency",
            "cycle",
            "suggested_amount",
            "suggested_anchor",
            "minimum",
            "maximum",
            "variable",
            "intervals",
            "matches",
            "score",
            "status",
            "revision",
            "matched_subscription_id",
        ),
    )
    yield (
        "notifications",
        notes,
        (
            "id",
            "subscription_id",
            "kind",
            "due_date",
            "offset",
            "created_at",
            "read_at",
        ),
    )
    yield (
        "email_deliveries",
        EmailDelivery.objects.filter(notification__in=notes),
        (
            "notification_id",
            "state",
            "attempts",
            "next_attempt_at",
        ),
    )


def encode(value: object) -> str:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID | Decimal):
        return str(value)
    raise TypeError("Unsupported export value")


def snapshot(owner: User) -> Iterator[str]:
    # The response is consumed after the view returns. Keep all cursors in one snapshot.
    nested = connection.in_atomic_block
    with transaction.atomic():
        if not nested:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        account = User.objects.values(
            "id", "email", "date_joined", "email_verified_at", "last_login"
        ).get(pk=owner.pk)
        preferences = ReminderPreference.for_owner(owner)
        metadata = {
            "schema_version": 1,
            "exported_at": timezone.now(),
            "account": account,
            "profile": Profile.objects.filter(user=owner)
            .values("locale", "timezone", "base_currency")
            .first(),
            "reminders": {
                "enabled_since": preferences.enabled_since,
                "email_since": preferences.email_since,
                "day_1": preferences.day_1,
                "day_3": preferences.day_3,
                "day_7": preferences.day_7,
            },
        }
        yield "{"
        for index, (key, value) in enumerate(metadata.items()):
            if index:
                yield ","
            yield f'"{key}":' + json.dumps(value, default=encode, ensure_ascii=False)
        for name, records, fields in collections(owner):
            yield f',"{name}":['
            rows = records.order_by("pk").values(*fields).iterator()
            for index, group in enumerate(batched(rows, 256, strict=False)):
                yield ("," if index else "") + ",".join(
                    json.dumps(row, default=encode, ensure_ascii=False) for row in group
                )
            yield "]"
        yield "}"


def csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, str):
        prefix = value.lstrip()
        if prefix.startswith(("=", "+", "-", "@")) or any(
            char in "\t\r\n" for char in value[: len(value) - len(prefix)]
        ):
            return "'" + value
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def spreadsheet(owner: User, selection: str) -> Iterator[str]:
    fields: tuple[str, ...]
    records: QuerySet[Any]
    if selection == "subscriptions":
        fields = (*SUBSCRIPTIONS, "category__name", "catalog_service__name")
        # A scheduled price may already be effective before the next worker pass.
        today = timezone.localdate(timezone=ZoneInfo(owner.profile.timezone))
        latest = ScheduleRevision.objects.filter(
            subscription__owner=owner, subscription=OuterRef("pk"), effective_date__lte=today
        ).order_by("-effective_date")
        query = Subscription.objects.filter(owner=owner, category__owner=owner)
        actual = {
            f"current_{field}": Case(
                When(Exists(latest), then=latest.values(field)[:1]), default=F(field)
            )
            for field in TERMS
        }
        records = query.annotate(**actual).values_list(
            *(f"current_{field}" if field in TERMS else field for field in fields)
        )
    else:
        fields = (*PAYMENTS, "subscription__name")
        records = BillingOccurrence.objects.filter(subscription__owner=owner).values_list(*fields)
    buffer = StringIO()
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
    buffer.write("\ufeff")
    writer.writerow(fields)
    for row in records.order_by("pk").iterator():
        writer.writerow(csv_cell(cell) for cell in row)
        if buffer.tell() >= 65536:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
    yield buffer.getvalue()
