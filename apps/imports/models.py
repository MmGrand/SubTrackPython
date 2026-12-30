from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import Currency, User
from apps.subscriptions.models import Entity, IntervalUnit, MoneyField, Subscription, valid_amount


class ImportBatch(Entity):
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    source_label = models.CharField(max_length=64)
    fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True, db_index=True)
    total = models.PositiveIntegerField()
    invalid = models.PositiveIntegerField()
    conflicts = models.PositiveIntegerField()
    imported = models.PositiveIntegerField(default=0)
    decision = models.CharField(max_length=4, blank=True)
    revision = models.PositiveIntegerField(default=0)

    @property
    def confirmed(self) -> bool:
        return self.expires_at is None

    @property
    def label(self) -> str:
        return str(_("Primary")) if self.source_label == "Primary" else self.source_label

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["id", "owner", "source_label"], name="import_batch_scope"
            ),
            models.UniqueConstraint(
                fields=["owner", "source_label", "fingerprint"],
                condition=models.Q(expires_at__isnull=True),
                name="import_file_once",
            ),
        ]


class PreviewRow(models.Model):
    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="rows")
    line = models.PositiveIntegerField()
    data = models.JSONField(default=dict)
    errors = models.JSONField(default=list)
    match_key = models.CharField(max_length=64)
    dedup_key = models.CharField(max_length=64)
    repeated = models.BooleanField()
    existing = models.BooleanField(default=False)
    decision = models.CharField(max_length=4, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["batch", "line"], name="preview_line_once")]

    def __str__(self) -> str:
        return f"{self.batch_id}/{self.line}"

    @property
    def disputed(self) -> bool:
        return self.repeated or self.existing


class Direction(models.TextChoices):
    DEBIT = "debit", _("Debit")
    CREDIT = "credit", _("Credit")


class Decision(models.TextChoices):
    PENDING = "pending", _("Awaiting review")
    ACCEPTED = "accepted", _("Linked")
    REJECTED = "rejected", _("Rejected")


class Score(models.TextChoices):
    LOW = "low", _("Low confidence")
    MEDIUM = "medium", _("Medium confidence")
    HIGH = "high", _("High confidence")


class DetectionCandidate(Entity):
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    merchant = models.TextField()
    currency = models.CharField(max_length=3, choices=Currency.choices)
    cycle = models.CharField(max_length=5, choices=IntervalUnit.choices)
    suggested_amount = models.DecimalField(max_digits=18, decimal_places=4)
    suggested_anchor = models.DateField()
    minimum = MoneyField(max_digits=18, decimal_places=4)
    maximum = MoneyField(max_digits=18, decimal_places=4)
    variable = models.BooleanField()
    intervals = models.PositiveIntegerField()
    matches = models.PositiveIntegerField()
    score = models.CharField(max_length=6, choices=Score.choices)
    status = models.CharField(max_length=8, choices=Decision.choices, default=Decision.PENDING)
    revision = models.PositiveIntegerField(default=0)
    matched_subscription = models.ForeignKey(Subscription, null=True, on_delete=models.SET_NULL)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "merchant", "currency"], name="candidate_once"
            ),
            models.UniqueConstraint(fields=["id", "owner", "currency"], name="candidate_scope"),
            models.CheckConstraint(
                condition=models.Q(status__in=Decision.values, score__in=Score.values)
                & (models.Q(status=Decision.ACCEPTED) | models.Q(matched_subscription=None)),
                name="candidate_decision",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    cycle__in=[IntervalUnit.WEEK, IntervalUnit.MONTH, IntervalUnit.YEAR],
                    intervals__gte=1,
                    matches__lte=models.F("intervals"),
                    minimum__gt=0,
                    suggested_amount__gte=models.F("minimum"),
                    suggested_amount__lte=models.F("maximum"),
                ),
                name="candidate_terms",
            ),
        ]


class ImportedTransaction(Entity):
    candidate = models.ForeignKey(
        DetectionCandidate, null=True, on_delete=models.SET_NULL, related_name="evidence"
    )
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="operations")
    source_label = models.CharField(max_length=64)
    line = models.PositiveIntegerField()
    transaction_date = models.DateField()
    raw_description = models.CharField(max_length=256)
    normalized_merchant = models.TextField()
    amount = MoneyField(max_digits=18, decimal_places=4)
    currency = models.CharField(max_length=3, choices=Currency.choices)
    direction = models.CharField(max_length=6, choices=Direction.choices)
    external_id = models.CharField(max_length=256, null=True)  # noqa: DJ001 -- optional bank ID (§3)
    match_key = models.CharField(max_length=64)
    dedup_key = models.CharField(max_length=64)

    class Meta:
        indexes = [models.Index(fields=["owner", "source_label", "match_key"], name="import_match")]
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "source_label", "dedup_key"], name="import_operation_once"
            ),
            models.CheckConstraint(condition=valid_amount("amount"), name="import_amount_valid"),
            models.CheckConstraint(
                condition=models.Q(direction__in=Direction.values), name="import_direction_valid"
            ),
        ]
