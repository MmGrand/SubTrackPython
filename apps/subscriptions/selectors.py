from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db.models import Count, OuterRef, Prefetch, Q, QuerySet, Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.models import User
from apps.subscriptions.models import (
    BillingOccurrence,
    CatalogService,
    Category,
    FXRate,
    OccurrenceStatus,
    ScheduleRevision,
    Subscription,
)


def categories(owner: User) -> QuerySet[Category]:
    return Category.objects.filter(owner=owner).order_by("name")


def get_category(owner: User, category_id: UUID) -> Category:
    return get_object_or_404(categories(owner), pk=category_id)


def available_categories(owner: User) -> QuerySet[Category]:
    return categories(owner).filter(archived_at__isnull=True)


def active_services() -> QuerySet[CatalogService]:
    return CatalogService.objects.filter(is_active=True).order_by("name")


def subscriptions(owner: User) -> QuerySet[Subscription]:
    return Subscription.objects.filter(owner=owner).select_related("category", "catalog_service")


def get_subscription(owner: User, subscription_id: UUID) -> Subscription:
    return get_object_or_404(subscriptions(owner), pk=subscription_id)


def payment_subscriptions(owner: User) -> QuerySet[Subscription]:
    """Include archived subscriptions, which may still have payments."""
    return subscriptions(owner).select_related(None).only("name").order_by("name", "pk")


def subscription_list(
    owner: User,
    today: date,
    *,
    query: str = "",
    category: Category | None = None,
    status: str = "",
    sort: str = "",
) -> QuerySet[Subscription]:
    items = subscriptions(owner).filter(archived_at__isnull=status != "archived")
    if status and status != "archived":
        items = items.filter(status=status)
    if query:
        items = items.filter(name__icontains=query)
    if category:
        items = items.filter(category=category)

    terms = ScheduleRevision.objects.filter(
        subscription__owner=owner, effective_date__lte=today
    ).order_by("-effective_date")
    items = items.prefetch_related(
        Prefetch("schedulerevision_set", queryset=terms[:1], to_attr="current_revisions")
    )
    if sort:
        field = "amount" if sort.lstrip("-") == "amount" else "anchor_date"
        latest = terms.filter(subscription=OuterRef("pk")).values(field)[:1]
        items = items.alias(sort_value=Coalesce(latest, field))
        order = "-sort_value" if sort.startswith("-") else "sort_value"
        return items.order_by(order, "name", "pk")
    return items.order_by("name", "pk")


def revisions(owner: User, subscription_id: UUID) -> QuerySet[ScheduleRevision]:
    return ScheduleRevision.objects.filter(
        subscription__owner=owner, subscription_id=subscription_id
    ).order_by("effective_date")


def occurrences(owner: User, subscription_id: UUID) -> QuerySet[BillingOccurrence]:
    return (
        BillingOccurrence.objects.filter(subscription__owner=owner, subscription_id=subscription_id)
        .select_related("subscription__owner__profile")
        .order_by("due_date")
    )


def get_revision(owner: User, subscription_id: UUID, revision_id: UUID) -> ScheduleRevision:
    return get_object_or_404(revisions(owner, subscription_id), pk=revision_id)


def get_occurrence(owner: User, subscription_id: UUID, occurrence_id: UUID) -> BillingOccurrence:
    return get_object_or_404(occurrences(owner, subscription_id), pk=occurrence_id)


def payment_history(
    owner: User,
    start: date | None = None,
    end: date | None = None,
    *,
    status: str | None = None,
    by_payment: bool = False,
    subscription: Subscription | None = None,
) -> QuerySet[BillingOccurrence]:
    events = BillingOccurrence.objects.filter(subscription__owner=owner).select_related(
        "subscription__owner__profile"
    )
    if subscription:
        events = events.filter(subscription=subscription)
    if status == "overdue":
        today = timezone.localdate(timezone=ZoneInfo(owner.profile.timezone))
        events = events.filter(status=OccurrenceStatus.PENDING, due_date__lt=today)
    elif status:
        events = events.filter(status=status)
    if by_payment:
        zone = ZoneInfo(owner.profile.timezone)
        events = events.filter(status=OccurrenceStatus.PAID)
        if start:
            events = events.filter(
                paid_at__gte=datetime.combine(start, time.min, zone).astimezone(UTC)
            )
        if end:
            events = events.filter(
                paid_at__lt=datetime.combine(end, time.min, zone).astimezone(UTC)
            )
        return events.order_by("-paid_at", "pk")
    if start:
        events = events.filter(due_date__gte=start)
    if end:
        events = events.filter(due_date__lt=end)
    return events.order_by("-due_date", "pk")


def due_counts(events: QuerySet[BillingOccurrence]) -> dict[date, int]:
    return dict(events.order_by().values_list("due_date").annotate(total=Count("pk")))


def exchange_rates(owner: User) -> dict[str, FXRate]:
    rates = FXRate.objects.filter(owner=owner, base_currency=owner.profile.base_currency)
    return {entry.source_currency: entry for entry in rates}


def trial_prices(owner: User, today: date, ends: dict[UUID, date]) -> dict[UUID, ScheduleRevision]:
    """Look up scheduled prices at each trial boundary in one query."""
    if not ends:
        return {}
    revisions = ScheduleRevision.objects.filter(
        subscription__owner=owner,
        subscription_id__in=ends,
        effective_date__gt=today,
        effective_date__lte=max(ends.values()),
    ).order_by("effective_date")
    return {
        revision.subscription_id: revision
        for revision in revisions
        if revision.effective_date <= ends[revision.subscription_id]
    }


def paid_totals(
    owner: User, start: date, end: date, category: Category | None
) -> list[tuple[datetime, str, str, Decimal]]:
    events = payment_history(owner, start, end, by_payment=True)
    if category:
        events = events.filter(subscription__category=category)
    zone = ZoneInfo(owner.profile.timezone)
    return list(
        events.annotate(month=TruncMonth("paid_at", tzinfo=zone))
        .values_list("month", "subscription__category__name", "currency")
        .annotate(total=Sum("paid_amount"))
        .order_by("month", "subscription__category__name", "currency")
    )


def pending_totals(
    owner: User, today: date, end: date, category: Category | None
) -> list[tuple[str, Decimal | None, Decimal | None, Decimal | None]]:
    events = payment_history(owner, end=end, status=OccurrenceStatus.PENDING)
    if category:
        events = events.filter(subscription__category=category)
    return list(
        events.values_list("currency")
        .annotate(
            late=Sum("planned_amount", filter=Q(due_date__lt=today)),
            short=Sum(
                "planned_amount",
                filter=Q(due_date__gte=today, due_date__lt=today + timedelta(days=30)),
            ),
            annual=Sum("planned_amount", filter=Q(due_date__gte=today)),
        )
        .order_by("currency")
    )


def payment_totals(
    events: QuerySet[BillingOccurrence], today: date
) -> dict[str, dict[str, Decimal]]:
    pending = Q(status=OccurrenceStatus.PENDING)
    sums = (
        events.order_by()
        .filter(status__in=[OccurrenceStatus.PENDING, OccurrenceStatus.PAID])
        .values("currency")
        .annotate(
            upcoming=Sum("planned_amount", filter=pending & Q(due_date__gte=today)),
            past_due=Sum("planned_amount", filter=pending & Q(due_date__lt=today)),
            paid=Sum("paid_amount", filter=Q(status=OccurrenceStatus.PAID)),
        )
        .order_by("currency")
    )
    return {
        group: {row["currency"]: row[group] for row in sums if row[group] is not None}
        for group in ("upcoming", "past_due", "paid")
    }
