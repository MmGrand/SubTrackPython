from calendar import Calendar
from datetime import date, timedelta
from typing import Any, cast
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import QuerySet
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import get_format
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from apps.accounts.models import User
from apps.subscriptions import fx, payments, selectors
from apps.subscriptions.models import BillingOccurrence, OccurrenceStatus
from apps.subscriptions.payment_forms import HistoryFilters, MonthFilters, PaymentForm


def month_context(start: date, end: date, today: date, counts: dict[date, int]) -> dict[str, Any]:
    first_weekday = (int(get_format("FIRST_DAY_OF_WEEK")) + 6) % 7
    weeks = Calendar(first_weekday).monthdatescalendar(start.year, start.month)
    horizon = today + timedelta(days=366)
    previous = start - timedelta(days=1)

    return {
        "month": start,
        "previous": previous.isoformat()[:7] if previous.year >= 2 else None,
        "following": end.isoformat()[:7] if end <= horizon else None,
        "today": today,
        "horizon": horizon,
        "weekdays": weeks[0],
        "weeks": [[(day, counts.get(day, 0)) for day in week] for week in weeks],
    }


def estimates(owner: User, events: QuerySet[BillingOccurrence]) -> dict[str, fx.Estimate]:
    totals = selectors.payment_totals(events, timezone.localdate())
    rates = selectors.exchange_rates(owner)
    return {
        group: fx.estimate(amounts, owner.profile.base_currency, rates)
        for group, amounts in totals.items()
        if amounts
    }


@never_cache
@login_required
@require_safe
def calendar(request: HttpRequest) -> HttpResponse:
    owner = cast(User, request.user)
    form = MonthFilters(owner, request.GET)
    template = "payments/index.html"
    if not form.is_valid():
        return render(request, template, {"form": form, "calendar": True}, status=400)
    filters = form.cleaned_data
    month = filters["month"]
    end = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    events = selectors.payment_history(
        owner, month, end, status=filters["status"], subscription=filters["subscription"]
    )
    context = month_context(month, end, timezone.localdate(), selectors.due_counts(events))
    context["estimates"] = estimates(owner, events)
    page = Paginator(events.order_by("due_date", "pk"), 25).get_page(request.GET.get("page"))
    return render(request, template, {**context, "calendar": True, "form": form, "page": page})


@never_cache
@login_required
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    owner = cast(User, request.user)
    form = HistoryFilters(owner, request.GET)
    template = "payments/index.html"
    if not form.is_valid():
        return render(request, template, {"form": form}, status=400)
    filters = form.cleaned_data
    end = filters["end"]
    events = selectors.payment_history(
        owner,
        filters["start"],
        end + timedelta(days=1) if end else None,
        by_payment=filters["by"] == "payment",
        status=filters["status"],
        subscription=filters["subscription"],
    )
    page = Paginator(events, 25).get_page(request.GET.get("page"))
    return render(
        request, template, {"form": form, "page": page, "estimates": estimates(owner, events)}
    )


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def confirm(
    request: HttpRequest, subscription_id: UUID, occurrence_id: UUID, action: str
) -> HttpResponse:
    if action not in ("pay", "skip"):
        raise Http404
    owner = cast(User, request.user)
    event = selectors.get_occurrence(owner, subscription_id, occurrence_id)
    params = request.GET.copy()
    route = "calendar" if params.get("source") == "calendar" else "payments"
    params.pop("source", None)
    back = reverse(route, query=params)
    posting = request.method == "POST"
    form = PaymentForm(event, request.POST if posting else None) if action == "pay" else None
    unavailable = event.status != OccurrenceStatus.PENDING
    if posting and (form is None or form.is_valid()):
        try:
            if form is None:
                payments.skip(owner, subscription_id, occurrence_id)
                messages.success(request, _("Payment skipped."))
            else:
                data = form.cleaned_data
                payments.mark_paid(
                    owner, subscription_id, occurrence_id, data["amount"], data["paid_at"]
                )
                messages.success(request, _("Payment recorded."))
        except ValidationError as error:
            if form is None:
                unavailable = True
            else:
                form.add_error(None, error)
        else:
            return redirect(back)
    return render(
        request,
        "payments/confirm.html",
        {"event": event, "form": form, "back": back, "unavailable": unavailable},
        status=400 if posting or unavailable else 200,
    )
