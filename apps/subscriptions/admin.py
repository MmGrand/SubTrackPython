from typing import TYPE_CHECKING, Any

from django.contrib import admin
from django.db import models
from django.http import Http404, HttpRequest

from apps.subscriptions.models import (
    BillingOccurrence,
    CatalogService,
    Category,
    ScheduleRevision,
    Subscription,
)

if TYPE_CHECKING:
    BaseAdmin = admin.ModelAdmin[Any]
else:
    BaseAdmin = admin.ModelAdmin


class RestrictedAdmin(BaseAdmin):
    actions = None

    def has_delete_permission(self, request: HttpRequest, obj: models.Model | None = None) -> bool:
        return False


@admin.register(CatalogService)
class CatalogServiceAdmin(RestrictedAdmin):
    formfield_overrides = {models.URLField: {"assume_scheme": "https"}}
    list_display = ("name", "category_hint", "icon_key", "is_active")
    search_fields = ("name",)
    list_filter = ("is_active",)


class OwnerReadOnlyAdmin(RestrictedAdmin):
    owner_lookup = "owner"

    def get_queryset(self, request: HttpRequest) -> models.QuerySet[Any]:
        return super().get_queryset(request).filter(**{self.owner_lookup: request.user.pk})

    def get_object(
        self, request: HttpRequest, object_id: str, from_field: str | None = None
    ) -> models.Model:
        obj: models.Model | None = super().get_object(request, object_id, from_field)
        if obj is None:
            raise Http404
        return obj

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: models.Model | None = None) -> bool:
        return False


@admin.register(Category)
class CategoryAdmin(OwnerReadOnlyAdmin):
    list_display = ("name", "color", "archived_at")


@admin.register(Subscription)
class SubscriptionAdmin(OwnerReadOnlyAdmin):
    list_display = ("name", "category", "status", "archived_at")
    list_select_related = ("category",)


class SubscriptionHistoryAdmin(OwnerReadOnlyAdmin):
    owner_lookup = "subscription__owner"
    list_select_related = ("subscription",)


@admin.register(ScheduleRevision)
class RevisionAdmin(SubscriptionHistoryAdmin):
    list_display = ("subscription", "effective_date")


@admin.register(BillingOccurrence)
class OccurrenceAdmin(SubscriptionHistoryAdmin):
    list_display = ("subscription", "due_date", "status")
