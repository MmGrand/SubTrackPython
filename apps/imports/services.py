from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.models import User
from apps.subscriptions.models import Subscription
from apps.subscriptions.services import lock_subscription, save_subscription

from .candidates import Group, refresh
from .detection import merchant
from .models import (
    Decision,
    DetectionCandidate,
    Direction,
    ImportBatch,
    ImportedTransaction,
    PreviewRow,
)
from .parser import digest


def accessible(owner: User) -> QuerySet[ImportBatch]:
    return ImportBatch.objects.filter(owner=owner).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
    )


def lock_owner(owner: User) -> None:
    User.objects.select_for_update().only("id").get(pk=owner.pk)


def previous(batch: ImportBatch) -> ImportBatch | None:
    return ImportBatch.objects.filter(
        owner_id=batch.owner_id,
        source_label=batch.source_label,
        fingerprint=batch.fingerprint,
        expires_at__isnull=True,
    ).first()


def conflicts(batch: ImportBatch) -> QuerySet[PreviewRow]:
    return batch.rows.filter(Q(repeated=True) | Q(existing=True))


def matches(batch: ImportBatch) -> QuerySet[ImportedTransaction]:
    return ImportedTransaction.objects.filter(
        owner_id=batch.owner_id, source_label=batch.source_label
    )


@transaction.atomic
def preview(owner: User, source: str, fingerprint: str, rows: list[PreviewRow]) -> ImportBatch:
    lock_owner(owner)
    batch = ImportBatch(owner=owner, source_label=source, fingerprint=fingerprint)
    done = previous(batch)
    if done:
        return done
    keys = {row.match_key for row in rows if not row.errors}
    known = set(matches(batch).filter(match_key__in=keys).values_list("match_key", flat=True))
    for row in rows:
        row.batch = batch
        row.existing = row.match_key in known
    batch.expires_at = batch.created_at + timedelta(hours=24)
    batch.total = len(rows)
    batch.invalid = sum(bool(row.errors) for row in rows)
    batch.conflicts = sum(row.disputed for row in rows)
    batch.save()
    PreviewRow.objects.bulk_create(rows, batch_size=1000)
    return batch


def locked(owner: User, pk: UUID) -> ImportBatch:
    lock_owner(owner)
    return get_object_or_404(accessible(owner).select_for_update(), pk=pk)


def revise(batch: ImportBatch) -> None:
    batch.revision += 1
    batch.save(update_fields=["decision", "revision", "conflicts"])


@transaction.atomic
def decide(owner: User, pk: UUID, revision: int, choice: str, overrides: dict[int, str]) -> bool:
    batch = locked(owner, pk)
    if batch.confirmed or batch.revision != revision:
        return False
    if choice not in ("", "keep", "skip") or not batch.conflicts:
        raise ValueError
    selected = list(conflicts(batch).filter(line__in=overrides))
    if len(selected) != len(overrides):
        raise Http404
    batch.decision = choice
    for row in selected:
        if overrides[row.line] not in ("", "keep", "skip"):
            raise ValueError
        row.decision = overrides[row.line]
    PreviewRow.objects.bulk_update(selected, ["decision"])
    revise(batch)
    return True


def unresolved(batch: ImportBatch) -> bool:
    return bool(
        batch.conflicts and not batch.decision and conflicts(batch).filter(decision="").exists()
    )


def skipped(batch: ImportBatch) -> int:
    if batch.confirmed:
        return batch.total - batch.imported
    choices = ["skip", ""] if batch.decision == "skip" else ["skip"]
    return batch.invalid + conflicts(batch).filter(decision__in=choices).count()


def operation(batch: ImportBatch, row: PreviewRow) -> ImportedTransaction:
    data = row.data
    description = data["raw_description"]
    return ImportedTransaction(
        owner_id=batch.owner_id,
        batch=batch,
        source_label=batch.source_label,
        line=row.line,
        match_key=row.match_key,
        dedup_key=digest("copy", batch.pk.hex, row.line) if row.disputed else row.dedup_key,
        normalized_merchant=merchant(description),
        transaction_date=data["transaction_date"],
        raw_description=description,
        amount=Decimal(data["amount"]),
        currency=data["currency"],
        direction=data["direction"],
        external_id=data["external_id"],
    )


def debit_groups(batch: ImportBatch) -> set[Group]:
    return set(
        batch.operations.filter(owner_id=batch.owner_id, direction=Direction.DEBIT)
        .values_list("normalized_merchant", "currency")
        .distinct()
    )


@transaction.atomic
def confirm(
    owner: User,
    pk: UUID,
    revision: int,
    accepted_skips: int,
    decision: str | None = None,
    overrides: dict[int, str] | None = None,
) -> ImportBatch | None:
    batch = locked(owner, pk)
    if batch.confirmed:
        return batch
    done = previous(batch)
    if done:
        batch.delete()
        return done
    if revision != batch.revision:
        return None
    if decision is not None and decision != batch.decision:
        return None
    if overrides:
        saved = conflicts(batch).filter(line__in=overrides).values_list("line", "decision")
        if dict(saved) != overrides:
            return None
    # Another file may have been confirmed or removed since preview.
    history = matches(batch).filter(match_key=OuterRef("match_key"))
    changed = batch.rows.exclude(existing=Exists(history))
    if changed.update(existing=Exists(history), decision=""):
        batch.conflicts = conflicts(batch).count()
        batch.decision = ""
        revise(batch)
        return None
    if unresolved(batch) or skipped(batch) != accepted_skips or accepted_skips >= batch.total:
        return None
    rows = batch.rows.order_by("line").iterator(chunk_size=1000)
    items = (
        operation(batch, row)
        for row in rows
        if not row.errors and (not row.disputed or (row.decision or batch.decision) == "keep")
    )
    ImportedTransaction.objects.bulk_create(items, batch_size=1000)
    batch.imported = batch.total - accepted_skips
    batch.expires_at = None
    batch.save(update_fields=["imported", "expires_at"])
    batch.rows.all().delete()
    refresh(owner.pk, debit_groups(batch), added=True)
    return batch


@transaction.atomic
def remove(owner: User, pk: UUID, confirmed: bool) -> None:
    batch = locked(owner, pk)
    if batch.confirmed != confirmed:
        raise Http404
    affected = debit_groups(batch) if confirmed else set()
    batch.delete()
    refresh(owner.pk, affected, added=False)


@transaction.atomic
def cleanup(cutoff: datetime, **kwargs: object) -> None:
    expired = ImportBatch.objects.select_for_update(skip_locked=True).filter(
        expires_at__isnull=False, created_at__lte=cutoff
    )
    ids = list(expired.values_list("pk", flat=True))
    ImportBatch.objects.filter(pk__in=ids, expires_at__isnull=False).delete()


class DecisionConflict(Exception):
    """The displayed evidence or decision is stale."""


@transaction.atomic
def resolve_candidate(
    owner: User,
    pk: UUID,
    revision: int,
    *,
    draft: Subscription | None = None,
    link: UUID | None = None,
) -> Subscription | None:
    lock_owner(owner)
    item = get_object_or_404(DetectionCandidate.objects.select_for_update(), owner=owner, pk=pk)
    if item.status == Decision.ACCEPTED:
        matched = item.matched_subscription_id
        if matched and (draft is not None or link == matched):
            return get_object_or_404(Subscription, owner=owner, pk=matched)
        raise DecisionConflict
    if item.status != Decision.PENDING or revision != item.revision:
        raise DecisionConflict

    subscription = None
    if draft is not None:
        if not draft._state.adding or draft.owner_id != owner.pk or link is not None:
            raise Http404
        subscription = save_subscription(owner, draft, timezone.localdate())
    elif link:
        subscription = lock_subscription(owner, link)
        if subscription.archived_at:
            raise Http404
    item.matched_subscription = subscription
    item.status = Decision.ACCEPTED if subscription else Decision.REJECTED
    item.revision += 1
    item.save(update_fields=["matched_subscription", "status", "revision"])
    return subscription
