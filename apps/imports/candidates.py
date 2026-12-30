from collections import defaultdict
from dataclasses import asdict, fields
from uuid import UUID

from .detection import Pattern, detect
from .models import Decision, DetectionCandidate, Direction, ImportedTransaction

type Group = tuple[str, str]


def refresh(
    owner_id: UUID,
    affected: set[Group],
    *,
    added: bool,
    operations: type[ImportedTransaction] = ImportedTransaction,
    candidates: type[DetectionCandidate] = DetectionCandidate,
) -> None:
    """Caller holds the owner lock. Model arguments allow ST-10 migration backfill."""
    if not affected:
        return
    merchants = {name for name, _ in affected}
    existing = {
        (item.merchant, item.currency): item
        for item in candidates.objects.filter(owner_id=owner_id, merchant__in=merchants)
    }
    history = operations.objects.filter(
        owner_id=owner_id,
        direction=Direction.DEBIT,
        normalized_merchant__in=merchants,
        batch__expires_at__isnull=True,
    ).only("normalized_merchant", "currency", "transaction_date", "amount", "candidate_id")
    groups: dict[Group, list[ImportedTransaction]] = defaultdict(list)
    for row in history.iterator():
        group = row.normalized_merchant, row.currency
        if group in affected:
            groups[group].append(row)

    created, changed, removed, evidence = [], [], [], []
    for key in affected:
        rows = groups[key]
        item = existing.get(key)
        debits = []
        for row in rows:
            assert row.amount is not None
            debits.append((row.transaction_date, row.amount))
        pattern = detect(debits)
        if pattern is None:
            if item:
                removed.append(item.pk)
            continue
        if not item:
            item = candidates(
                owner_id=owner_id, merchant=key[0], currency=key[1], **asdict(pattern)
            )
            created.append(item)
        else:
            for field in fields(pattern):
                setattr(item, field.name, getattr(pattern, field.name))
            if added and item.status == Decision.REJECTED:
                seen = {row.transaction_date for row in rows if row.candidate_id}
                if any(row.transaction_date not in seen for row in rows):
                    item.status = Decision.PENDING
            item.revision += 1
            changed.append(item)
        for row in rows:
            if row.candidate_id != item.pk:
                row.candidate = item
                evidence.append(row)

    candidates.objects.filter(owner_id=owner_id, pk__in=removed).delete()
    candidates.objects.bulk_create(created, batch_size=500)
    candidates.objects.bulk_update(
        changed, [field.name for field in fields(Pattern)] + ["revision", "status"], batch_size=500
    )
    operations.objects.bulk_update(evidence, ["candidate"], batch_size=500)
