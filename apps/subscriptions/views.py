from typing import Any, cast
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.formats import number_format
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from apps.accounts.models import Currency, User
from apps.imports.models import DetectionCandidate
from apps.subscriptions import fx, selectors, services
from apps.subscriptions.forms import (
    CategoryForm,
    FilterForm,
    RateForm,
    ResumeForm,
    SubscriptionForm,
)
from apps.subscriptions.models import Category, ReplacedRevision, ScheduleRevision, Subscription

ACTIONS = {
    "pause": gettext_lazy("Pause subscription"),
    "resume": gettext_lazy("Resume subscription"),
    "cancel": gettext_lazy("Cancel subscription"),
    "archive": gettext_lazy("Archive subscription"),
}


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def rates(request: HttpRequest) -> HttpResponse:
    owner = cast(User, request.user)
    base = owner.profile.base_currency
    posting = request.method == "POST"
    selected = request.POST.get("source_currency")
    if posting and (selected not in Currency.values or selected == base):
        messages.error(request, _("Check the currency pair and reload the page."))
    entries = selectors.exchange_rates(owner)
    rows = []
    for source in Currency.values:
        if source == base:
            continue
        entry = entries.get(source)
        form = RateForm(
            request.POST if selected == source else None,
            auto_id=f"id_{source}_%s",
            initial={
                "source_currency": source,
                "base_currency": base,
                "rate": number_format(entry.rate.normalize())
                if entry and entry.rate is not None
                else None,
            },
        )
        if form.is_bound and form.is_valid():
            data = form.cleaned_data
            try:
                fx.save_rate(owner, data["base_currency"], source, data["rate"])
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, _("Exchange rate saved."))
                return redirect("rates")
        rows.append((source, entry, form))
    return render(
        request,
        "subscriptions/rates.html",
        {"base": base, "rows": rows},
        status=400 if posting else 200,
    )


@never_cache
@login_required
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    owner = cast(User, request.user)
    form = FilterForm(owner, request.GET)
    if not form.is_valid():
        return render(request, "subscriptions/list.html", {"form": form}, status=400)
    filters = form.cleaned_data
    items = selectors.subscription_list(
        owner,
        timezone.localdate(),
        query=filters["q"],
        category=filters["category"],
        status=filters["status"],
        sort=filters["sort"],
    )
    page = Paginator(items, 25).get_page(request.GET.get("page"))
    return render(request, "subscriptions/list.html", {"form": form, "page": page})


@never_cache
@login_required
@require_safe
def detail(request: HttpRequest, subscription_id: UUID) -> HttpResponse:
    owner = cast(User, request.user)
    item = selectors.get_subscription(owner, subscription_id)
    today = timezone.localdate()
    schedule = selectors.revisions(owner, item.pk)
    current = schedule.filter(effective_date__lte=today).last()
    history = schedule.order_by("-effective_date").prefetch_related(
        Prefetch(
            "replacedrevision_set",
            queryset=ReplacedRevision.objects.filter(
                revision__subscription__owner=owner,
                revision__subscription=item,
            ).order_by("-replaced_at"),
        )
    )
    return render(
        request,
        "subscriptions/detail.html",
        {
            "item": item,
            "current": current or item,
            "today": today,
            "history": history,
            "actions": [(key, ACTIONS[key]) for key in services.actions_for(item)],
        },
    )


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def edit(request: HttpRequest, subscription_id: UUID | None = None) -> HttpResponse:
    owner = cast(User, request.user)
    today = timezone.localdate()
    initial: dict[str, Any] = {}
    if subscription_id:
        item = selectors.get_subscription(owner, subscription_id)
        if item.archived_at:
            raise Http404
        terms: ScheduleRevision | None
        if request.GET.get("revision"):
            try:
                revision_id = UUID(request.GET["revision"])
            except ValueError as exc:
                raise Http404 from exc
            terms = selectors.get_revision(owner, item.pk, revision_id)
            if terms.effective_date < today:
                raise Http404
            initial["effective_date"] = terms.effective_date
        else:
            terms = selectors.revisions(owner, item.pk).filter(effective_date__lte=today).last()
        if terms:
            initial.update({field: getattr(terms, field) for field in services.TERM_FIELDS})
    else:
        item = Subscription(owner=owner)
    form = SubscriptionForm(
        owner, request.POST if request.method == "POST" else None, instance=item, initial=initial
    )
    if form.is_valid():
        try:
            saved = services.save_subscription(
                owner, form.save(commit=False), form.cleaned_data.get("effective_date", today)
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, _("Subscription saved."))
            return redirect("subscriptions:detail", saved.pk)
    return render(
        request,
        "subscriptions/form.html",
        {
            "form": form,
            "editing": subscription_id,
            "has_categories": selectors.available_categories(owner).exists(),
        },
        status=400 if form.is_bound else 200,
    )


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def change_status(request: HttpRequest, subscription_id: UUID, action: str) -> HttpResponse:
    owner = cast(User, request.user)
    item = selectors.get_subscription(owner, subscription_id)
    if action not in ACTIONS:
        raise Http404
    form = (
        ResumeForm(request.POST if request.method == "POST" else None)
        if action == "resume"
        else None
    )
    unavailable = action not in services.actions_for(item)
    if not unavailable and request.method == "POST" and (form is None or form.is_valid()):
        try:
            services.transition(
                owner, item.pk, action, form.cleaned_data["anchor_date"] if form else None
            )
        except ValidationError:
            unavailable = True
        else:
            messages.success(request, _("Subscription status updated."))
            return redirect("subscriptions:detail", item.pk)
    return render(
        request,
        "subscriptions/confirm.html",
        {
            "item": item,
            "title": ACTIONS[action],
            "action": action,
            "form": form,
            "unavailable": unavailable,
        },
        status=400 if unavailable or request.method == "POST" else 200,
    )


@never_cache
@login_required
@require_safe
def categories(request: HttpRequest) -> HttpResponse:
    owner = cast(User, request.user)
    return render(
        request, "subscriptions/categories.html", {"categories": selectors.categories(owner)}
    )


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def category_form(request: HttpRequest, category_id: UUID | None = None) -> HttpResponse:
    owner = cast(User, request.user)
    candidate_id = None
    if not category_id and "candidate" in request.GET:
        try:
            candidate_id = UUID(request.GET["candidate"])
        except ValueError:
            raise Http404 from None
        get_object_or_404(DetectionCandidate.objects.only("pk"), owner=owner, pk=candidate_id)
    if category_id:
        category = get_object_or_404(
            selectors.available_categories(owner).select_for_update(), pk=category_id
        )
    else:
        category = Category(owner=owner, color="#6652ef")
    form = CategoryForm(request.POST if request.method == "POST" else None, instance=category)
    if form.is_valid():
        try:
            with transaction.atomic():
                form.save()
        except IntegrityError as error:
            if (
                getattr(getattr(error.__cause__, "diag", None), "constraint_name", "")
                != "category_owner_name"
            ):
                raise
            form.add_error("name", _("You already have a category with this name."))
        else:
            messages.success(request, _("Category saved."))
            if request.GET.get("next") == "new":
                return redirect("subscriptions:new")
            if candidate_id:
                return redirect("imports:create", pk=candidate_id)
            return redirect("categories")
    return render(
        request,
        "subscriptions/category_form.html",
        {
            "form": form,
            "editing": category_id,
        },
        status=400 if form.is_bound else 200,
    )


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def archive_category(request: HttpRequest, category_id: UUID) -> HttpResponse:
    owner = cast(User, request.user)
    category = get_object_or_404(
        selectors.available_categories(owner).select_for_update(), pk=category_id
    )
    if request.method == "POST":
        category.archived_at = timezone.now()
        category.save(update_fields=["archived_at"])
        messages.success(request, _("Category archived."))
        return redirect("categories")
    return render(
        request,
        "subscriptions/confirm.html",
        {
            "category": category,
            "title": _("Archive category"),
        },
    )
