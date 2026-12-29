from typing import cast

from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, connection
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from apps.accounts.models import User
from apps.subscriptions import analytics
from apps.subscriptions.payment_forms import AnalyticsFilters


@require_safe
def home(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return redirect("dashboard")
    # A self-contained, localized illustration for visitors, separate from account data.
    categories = {
        "health": {"label": _("Health"), "amount": "1 490"},
        "leisure": {"label": _("Entertainment"), "amount": "1 198"},
        "work": {"label": _("Work"), "amount": "989"},
        "education": {"label": _("Education"), "amount": "813"},
    }
    examples = [
        ("cinema", _("Cinema"), "leisure", 12, "799"),
        ("music", _("Music"), "leisure", 15, "399"),
        ("cloud", _("Cloud storage"), "work", 18, "299"),
        ("fitness", _("Fitness"), "health", 21, "1 490"),
        ("design", _("Design studio"), "work", 24, "690"),
        ("books", _("Library"), "education", 28, "813"),
    ]
    return render(
        request,
        "home.html",
        {
            "categories": [dict(key=key, **group) for key, group in categories.items()],
            "example": [
                {
                    "icon": icon,
                    "name": name,
                    "category": key,
                    "label": categories[key]["label"],
                    "day": day,
                    "amount": amount,
                }
                for icon, name, key, day, amount in examples
            ],
        },
    )


@never_cache
@login_required
@require_safe
def dashboard(request: HttpRequest) -> HttpResponse:
    context = analytics.overview(cast(User, request.user), timezone.localdate())
    return render(request, "dashboard.html", context)


@never_cache
@login_required
@require_safe
def analysis(request: HttpRequest) -> HttpResponse:
    owner = cast(User, request.user)
    today = timezone.localdate()
    params = request.GET.copy()
    params.setdefault("start", analytics.history_start(today).isoformat())
    params.setdefault("end", today.isoformat())
    form = AnalyticsFilters(owner, params)
    if not form.is_valid():
        return render(request, "analytics.html", {"form": form}, status=400)
    result = analytics.report(owner, today, **form.cleaned_data)
    return render(request, "analytics.html", {"form": form, "report": result})


def bad_request(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render(request, "errors/400.html", status=400)


def forbidden(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render(request, "errors/403.html", status=403)


def csrf_failure(request: HttpRequest, reason: str = "") -> HttpResponse:
    return render(request, "errors/403.html", status=403)


def not_found(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render(request, "errors/404.html", status=404)


def server_error(request: HttpRequest) -> HttpResponse:
    # Avoid auth context and database access while handling a server failure.
    return HttpResponse(render_to_string("errors/500.html"), status=500)


@require_safe
@never_cache
def live(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok"})


@require_safe
@never_cache
def ready(request: HttpRequest) -> JsonResponse:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})
