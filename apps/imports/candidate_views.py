from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import cast
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import Currency, User
from apps.subscriptions import selectors
from apps.subscriptions.models import Subscription
from apps.subscriptions.schedule import due_dates

from . import services
from .detection import WINDOWS
from .forms import CandidateSubscriptionForm
from .models import Decision, DetectionCandidate


@never_cache
@login_required
@require_GET
def index(request: HttpRequest) -> HttpResponse:
    state = request.GET.get("status", Decision.PENDING)
    if state not in Decision.values:
        return HttpResponseBadRequest()
    items = DetectionCandidate.objects.filter(
        owner=cast(User, request.user), status=state
    ).order_by("-suggested_anchor", "merchant", "pk")
    return render(
        request,
        "imports/candidates.html",
        {
            "page": Paginator(items, 25).get_page(request.GET.get("page")),
            "states": Decision.choices,
            "state": state,
        },
    )


@never_cache
@login_required
@require_GET
def detail(request: HttpRequest, pk: UUID) -> HttpResponse:
    owner = cast(User, request.user)
    item = get_object_or_404(DetectionCandidate, pk=pk, owner=owner)
    rows = (
        item.evidence.filter(owner=owner, batch__owner=owner, batch__expires_at__isnull=True)
        .select_related("batch")
        .order_by("-transaction_date", "pk")
    )
    return render(
        request,
        "imports/candidate.html",
        {
            "candidate": item,
            "window": WINDOWS[item.cycle],
            "today": timezone.localdate(),
            "page": Paginator(rows, 25).get_page(request.GET.get("page")),
            "subscriptions": selectors.subscriptions(owner)
            .filter(archived_at__isnull=True)
            .order_by("name", "pk"),
        },
    )


def conflict(request: HttpRequest, pk: UUID) -> HttpResponse:
    messages.error(request, _("The charges or decision changed. Review the current result."))
    return redirect("imports:candidate", pk=pk)


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
def create(request: HttpRequest, pk: UUID) -> HttpResponse:
    owner = cast(User, request.user)
    item = get_object_or_404(DetectionCandidate, pk=pk, owner=owner)
    if item.status == Decision.ACCEPTED and item.matched_subscription_id:
        saved = selectors.get_subscription(owner, item.matched_subscription_id)
        return redirect("subscriptions:detail", saved.pk)
    if item.status != Decision.PENDING:
        return conflict(request, pk)
    posting = request.method == "POST"
    if posting and request.POST.get("revision") != str(item.revision):
        return conflict(request, pk)

    today = timezone.localdate()
    anchor = next(
        due_dates(item.suggested_anchor, item.cycle, 1, today, today + timedelta(days=367))
    )
    unit = Decimal(1) if item.currency == Currency.JPY else Decimal("0.01")
    amount = item.suggested_amount.quantize(unit, rounding=ROUND_HALF_UP)
    form = CandidateSubscriptionForm(
        owner,
        request.POST if posting else None,
        instance=Subscription(owner=owner),
        initial=dict(
            name=item.merchant[:160],
            currency=item.currency,
            interval_unit=item.cycle,
            amount=amount,
            anchor_date=anchor,
        ),
    )
    if form.is_valid():
        try:
            subscription = services.resolve_candidate(
                owner, pk, item.revision, draft=form.save(commit=False)
            )
        except services.DecisionConflict:
            return conflict(request, pk)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            assert subscription is not None
            messages.success(request, _("Subscription saved."))
            return redirect("subscriptions:detail", subscription.pk)
    return render(
        request,
        "subscriptions/form.html",
        {
            "candidate": item,
            "overdue": item.suggested_anchor < today,
            "form": form,
            "has_categories": selectors.available_categories(owner).exists(),
        },
        status=400 if posting else 200,
    )


@login_required
@require_POST
def link(request: HttpRequest, pk: UUID) -> HttpResponse:
    try:
        subscription_id = UUID(request.POST.get("subscription", ""))
        revision = int(request.POST.get("revision", ""))
    except ValueError:
        return HttpResponseBadRequest()
    try:
        services.resolve_candidate(cast(User, request.user), pk, revision, link=subscription_id)
    except services.DecisionConflict:
        return conflict(request, pk)
    return redirect("subscriptions:detail", subscription_id)


@login_required
@require_POST
def reject(request: HttpRequest, pk: UUID) -> HttpResponse:
    try:
        revision = int(request.POST.get("revision", ""))
    except ValueError:
        return HttpResponseBadRequest()
    try:
        services.resolve_candidate(cast(User, request.user), pk, revision)
    except services.DecisionConflict:
        return conflict(request, pk)
    messages.success(request, _("Suggestion dismissed until another debit date appears."))
    return redirect("imports:candidates")
