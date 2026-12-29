from typing import cast
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import User
from apps.notifications.forms import ReminderForm
from apps.notifications.models import Notification, ReminderPreference


def inbox(owner: User) -> QuerySet[Notification]:
    return Notification.objects.filter(owner=owner, subscription__owner=owner)


@login_required
@require_GET
def index(request: HttpRequest) -> HttpResponse:
    notes = inbox(cast(User, request.user))
    unread = request.GET.get("unread") == "1"
    if unread:
        notes = notes.filter(read_at__isnull=True)
    pages = Paginator(notes.select_related("subscription").order_by("-created_at", "-pk"), 25)
    return render(
        request,
        "notifications/index.html",
        {
            "page": pages.get_page(request.GET.get("page")),
            "unread": unread,
            "has_unread": notes.filter(read_at__isnull=True).exists(),
        },
    )


@login_required
@require_POST
def read(request: HttpRequest, notification_id: UUID) -> HttpResponse:
    notes = inbox(cast(User, request.user))
    note = get_object_or_404(notes, pk=notification_id)
    notes.filter(pk=note.pk, read_at__isnull=True).update(read_at=timezone.now())
    return redirect("notifications:index")


@login_required
@require_POST
def read_all(request: HttpRequest) -> HttpResponse:
    inbox(cast(User, request.user)).filter(read_at__isnull=True).update(read_at=timezone.now())
    return redirect("notifications:index")


@login_required
@require_http_methods(["GET", "POST"])
def preferences(request: HttpRequest) -> HttpResponse:
    owner = cast(User, request.user)
    current = ReminderPreference.for_owner(owner)
    form = ReminderForm(
        request.POST if request.method == "POST" else None,
        initial={
            "enabled": bool(current.enabled_since),
            "email_enabled": bool(current.email_since),
            "offsets": current.offsets,
        },
    )
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            User.objects.select_for_update().get(pk=owner.pk)
            current = ReminderPreference.for_owner(owner)
            current.configure(
                form.cleaned_data["enabled"],
                form.cleaned_data["email_enabled"],
                form.cleaned_data["offsets"],
            )
            current.save()
        messages.success(request, _("Settings saved."))
        return redirect("notifications:preferences")
    return render(
        request,
        "notifications/preferences.html",
        {"form": form},
        status=400 if form.errors else 200,
    )
