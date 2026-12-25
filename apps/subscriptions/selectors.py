from datetime import date
from uuid import UUID

from django.db.models import OuterRef, Prefetch, QuerySet
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404

from apps.accounts.models import User
from apps.subscriptions.models import (
    BillingOccurrence,
    CatalogService,
    Category,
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
