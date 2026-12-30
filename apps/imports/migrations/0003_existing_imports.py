from unicodedata import normalize

from django.db import migrations

from apps.imports.candidates import refresh
from apps.imports.detection import merchant


def normalize_history(apps, reverse=False):
    operations = apps.get_model("imports", "ImportedTransaction")
    candidates = apps.get_model("imports", "DetectionCandidate")
    owners = operations.objects.order_by().values_list("owner_id", flat=True).distinct()
    for owner in owners.iterator():
        rows = operations.objects.filter(owner_id=owner, batch__expires_at__isnull=True)
        changed = []
        groups = set()
        for row in rows.only(
            "raw_description", "normalized_merchant", "direction", "currency"
        ).iterator():
            name = merchant(row.raw_description)
            if reverse:
                name = " ".join(normalize("NFKC", row.raw_description).casefold().split())
            if row.normalized_merchant != name:
                row.normalized_merchant = name
                changed.append(row)
            if row.direction == "debit":
                groups.add((name, row.currency))
        operations.objects.bulk_update(changed, ["normalized_merchant"], batch_size=500)
        if not reverse:
            refresh(owner, groups, added=True, operations=operations, candidates=candidates)


def forwards(apps, schema_editor):
    normalize_history(apps)


def backwards(apps, schema_editor):
    apps.get_model("imports", "DetectionCandidate").objects.all().delete()
    normalize_history(apps, reverse=True)


class Migration(migrations.Migration):
    dependencies = [("imports", "0002_detection")]
    operations = [migrations.RunPython(forwards, backwards)]
