import uuid
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (
    DecimalValidator,
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
)
from django.db import models
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.models import F, Q
from django.db.models.functions import Lower, Round, Trim
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import Currency


class IntervalUnit(models.TextChoices):
    DAY = "day", _("Day")
    WEEK = "week", _("Week")
    MONTH = "month", _("Month")
    YEAR = "year", _("Year")


class SubscriptionStatus(models.TextChoices):
    ACTIVE = "active", _("Active")
    PAUSED = "paused", _("Paused")
    CANCELED = "canceled", _("Canceled")


class OccurrenceStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    PAID = "paid", _("Paid")
    SKIPPED = "skipped", _("Skipped")
    VOID = "void", _("Void")


def validate_amount(amount: Decimal, currency: str) -> None:
    if not isinstance(amount, Decimal) or not amount.is_finite() or amount <= 0:
        raise ValidationError(_("Enter a positive decimal amount."))
    if currency not in Currency.values:
        raise ValidationError(_("Select a supported currency."))
    places = 0 if currency == Currency.JPY else 2
    DecimalValidator(18, 4)(amount)
    if amount != round(amount, places):
        raise ValidationError(_("Too many decimal places for this currency."))


def valid_amount(field: str) -> Q:
    return (
        Q(currency__in=Currency.values)
        # PostgreSQL orders numeric NaN above all finite numbers.
        & Q(**{f"{field}__gt": 0, f"{field}__lte": Decimal("99999999999999.99")})
        & Q(**{field: Round(F(field), 2)})
        & (~Q(currency=Currency.JPY) | Q(**{field: Round(F(field), 0)}))
    )


if TYPE_CHECKING:
    DecimalField = models.DecimalField[Decimal | str | int | None, Decimal | None]
    SmallIntegerField = models.PositiveSmallIntegerField[int | str, int]
else:
    DecimalField = models.DecimalField
    SmallIntegerField = models.PositiveSmallIntegerField


class IntervalCountField(SmallIntegerField):
    def to_python(self, value: Any) -> int | None:
        # Django's default int(value) silently turns a fractional cycle into a shorter one.
        if value is not None and (isinstance(value, bool) or not isinstance(value, int | str)):
            raise ValidationError(_("Enter a whole number."))
        count: int | None = super().to_python(value)
        return count

    def get_prep_value(self, value: Any) -> int | None:
        return self.to_python(value)


class PreciseDecimalField(DecimalField):
    minor_places: int | None = None

    def to_python(self, value: Any) -> Decimal | None:
        if isinstance(value, float):
            raise ValidationError(_("Use a decimal amount."))
        amount: Decimal | None = super().to_python(value)
        return amount

    def get_db_prep_save(self, value: Any, connection: BaseDatabaseWrapper) -> Any:
        # PostgreSQL rounds to the column scale before evaluating CHECK constraints.
        if value is None or hasattr(value, "as_sql"):
            return value
        amount = self.to_python(value)
        if amount is not None:
            DecimalValidator(self.max_digits, self.decimal_places)(amount)
            if self.minor_places is not None and amount != round(amount, self.minor_places):
                raise ValidationError(_("Too many decimal places."))
        return super().get_db_prep_save(value, connection)


class MoneyField(PreciseDecimalField):
    minor_places = 2


class Entity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return str(self.pk)


class FXRate(Entity):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    base_currency = models.CharField(max_length=3, choices=Currency.choices)
    source_currency = models.CharField(max_length=3, choices=Currency.choices)
    rate = PreciseDecimalField(
        max_digits=18, decimal_places=8, validators=[MinValueValidator(Decimal("0.00000001"))]
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "base_currency", "source_currency"], name="fx_owner_pair"
            ),
            models.CheckConstraint(
                condition=Q(base_currency__in=Currency.values, source_currency__in=Currency.values)
                & ~Q(base_currency=F("source_currency")),
                name="fx_valid_pair",
            ),
            models.CheckConstraint(
                condition=Q(rate__gt=0, rate__lte=Decimal("9999999999.99999999")),
                name="fx_positive_finite",
            ),
        ]


class Category(Entity):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    color = models.CharField(max_length=7, validators=[RegexValidator(r"^#[0-9a-fA-F]{6}\Z")])
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = _("Categories")
        constraints = [
            models.UniqueConstraint(Lower(Trim("name")), "owner", name="category_owner_name"),
            models.CheckConstraint(condition=~Q(name__regex=r"^\s*$"), name="category_name_set"),
            models.UniqueConstraint(fields=["id", "owner"], name="category_id_owner"),
        ]

    def __str__(self) -> str:
        return self.name


class CatalogService(Entity):
    name = models.CharField(max_length=120, unique=True)
    category_hint = models.CharField(max_length=100, blank=True)
    website_url = models.URLField(blank=True)
    icon_key = models.SlugField()
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.name


class ScheduleTerms(Entity):
    amount = MoneyField(max_digits=18, decimal_places=4)
    currency = models.CharField(max_length=3, choices=Currency.choices)
    interval_unit = models.CharField(max_length=5, choices=IntervalUnit.choices)
    interval_n = IntervalCountField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(365)]
    )
    anchor_date = models.DateField()
    trial_end = models.DateField(null=True, blank=True)

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(condition=valid_amount("amount"), name="%(class)s_amount"),
            models.CheckConstraint(
                condition=Q(interval_n__range=(1, 365), interval_unit__in=IntervalUnit.values),
                name="%(class)s_cycle",
            ),
            models.CheckConstraint(
                condition=Q(trial_end__isnull=True) | Q(trial_end=F("anchor_date")),
                name="%(class)s_trial",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.amount is not None:
            validate_amount(self.amount, self.currency)


class Subscription(ScheduleTerms):
    reminders_since = models.DateTimeField(default=timezone.now, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    category = models.ForeignKey(Category, on_delete=models.RESTRICT)
    catalog_service = models.ForeignKey(
        CatalogService, null=True, blank=True, on_delete=models.PROTECT
    )
    name = models.CharField(max_length=160)
    status = models.CharField(
        max_length=8, choices=SubscriptionStatus.choices, default=SubscriptionStatus.ACTIVE
    )
    pause_at = models.DateField(null=True, blank=True)
    cancel_at = models.DateField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            *ScheduleTerms.Meta.constraints,
            models.CheckConstraint(
                condition=Q(status__in=SubscriptionStatus.values), name="subscription_status"
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        if self.category_id:
            choices = Category.objects.filter(pk=self.category_id, owner_id=self.owner_id)
            if self._state.adding:
                choices = choices.filter(archived_at__isnull=True)
            if not choices.exists():
                raise ValidationError({"category": _("Select an available category.")})


class ScheduleRevision(ScheduleTerms):
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE)
    effective_date = models.DateField()

    class Meta:
        constraints = [
            *ScheduleTerms.Meta.constraints,
            models.UniqueConstraint(
                fields=["subscription", "effective_date"], name="revision_subscription_date"
            ),
        ]


class ReplacedRevision(ScheduleTerms):
    revision = models.ForeignKey(ScheduleRevision, on_delete=models.CASCADE)
    replaced_at = models.DateTimeField(auto_now_add=True)


class BillingOccurrence(Entity):
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE)
    due_date = models.DateField()
    planned_amount = MoneyField(max_digits=18, decimal_places=4)
    currency = models.CharField(max_length=3, choices=Currency.choices)
    status = models.CharField(
        max_length=7, choices=OccurrenceStatus.choices, default=OccurrenceStatus.PENDING
    )
    paid_amount = MoneyField(max_digits=18, decimal_places=4, null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subscription", "due_date"], name="occurrence_subscription_date"
            ),
            models.CheckConstraint(
                condition=valid_amount("planned_amount"), name="occurrence_planned_amount"
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status=OccurrenceStatus.PAID,
                        paid_at__isnull=False,
                        paid_amount__isnull=False,
                    )
                    & valid_amount("paid_amount")
                )
                | Q(
                    status__in=[
                        OccurrenceStatus.PENDING,
                        OccurrenceStatus.SKIPPED,
                        OccurrenceStatus.VOID,
                    ],
                    paid_at__isnull=True,
                    paid_amount__isnull=True,
                ),
                name="occurrence_payment",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        for amount in (self.planned_amount, self.paid_amount):
            if amount is not None:
                validate_amount(amount, self.currency)

    @property
    def overdue(self) -> bool:
        if self.status != OccurrenceStatus.PENDING:
            return False
        zone = ZoneInfo(self.subscription.owner.profile.timezone)
        return self.due_date < timezone.localdate(timezone=zone)
