from datetime import date
from decimal import Decimal
from hashlib import sha256
from typing import Any, cast
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.middleware import consume_attempt
from apps.accounts.models import User

from . import services
from .forms import MappingForm, UploadForm
from .models import Direction
from .parser import ERRORS, headers, parse
from .upload import StatementHandler


def history(
    request: HttpRequest, form: UploadForm, mapping: MappingForm | None = None, token: str = ""
) -> HttpResponse:
    batches = services.accessible(cast(User, request.user)).order_by("-created_at", "pk")
    return render(
        request,
        "imports/index.html",
        dict(
            form=form,
            mapping=mapping,
            token=token,
            page=Paginator(batches, 25).get_page(request.GET.get("page")),
        ),
    )


@login_required
@require_GET
def index(request: HttpRequest) -> HttpResponse:
    return history(request, UploadForm())


@login_required
@require_POST
@sensitive_post_parameters()
def columns(request: HttpRequest) -> HttpResponse:
    owner = cast(User, request.user)
    assert request.resolver_match
    step = request.resolver_match.url_name
    retry = consume_attempt(
        f"csv-{step}", request.META.get("REMOTE_ADDR", "unknown"), str(owner.pk)
    )
    if retry:
        response = render(request, "errors/429.html", status=429)
        response.headers["Retry-After"] = str(retry)
        return response
    form = UploadForm(request.POST, request.FILES)
    if any(isinstance(h, StatementHandler) and h.rejected for h in request.upload_handlers):
        form.add_error("statement", _("Choose a CSV file up to 5 MiB."))
    if sum(len(items) for _, items in request.FILES.lists()) != 1:
        form.add_error("statement", _("Choose exactly one CSV file."))
    if not form.is_valid():
        return history(request, form)
    data = form.cleaned_data
    content = data["statement"]
    encoding, delimiter = data["encoding"], data["delimiter"]
    fingerprint = sha256(content).hexdigest()
    proof = [str(owner.pk), fingerprint, encoding, delimiter]
    try:
        names = headers(content, encoding, delimiter)
        if step == "headers":
            return history(
                request, form, MappingForm(names), signing.dumps(proof, salt="imports.headers")
            )
        if signing.loads(data["token"], salt="imports.headers", max_age=86400) != proof:
            raise signing.BadSignature
        mapping = MappingForm(names, request.POST)
        if not mapping.is_valid():
            return history(request, form, mapping, data["token"])
        rows = parse(content, encoding, delimiter, mapping.mapping(), timezone.localdate())
    except signing.BadSignature:
        form.add_error(None, _("File or settings changed. Read the headers again."))
    except ValidationError as error:
        form.add_error("statement", error)
    else:
        batch = services.preview(owner, data["source_label"], fingerprint, rows)
        if batch.confirmed:
            messages.info(request, _("This file was already imported for this source."))
        return redirect("imports:detail", pk=batch.pk)
    return history(request, form)


@login_required
@require_GET
def detail(request: HttpRequest, pk: UUID) -> HttpResponse:
    owner = cast(User, request.user)
    batch = get_object_or_404(services.accessible(owner), pk=pk)
    skip = services.skipped(batch)
    context: dict[str, Any] = dict(
        batch=batch, skip=skip, ready=batch.total - skip, unresolved=services.unresolved(batch)
    )
    if batch.confirmed:
        operations = batch.operations.filter(owner=owner).order_by("line")
        context["page"] = Paginator(operations, 25).get_page(request.GET.get("page"))
    else:
        rows = batch.rows.order_by("line")
        if request.GET.get("filter") == "conflicts":
            rows = services.conflicts(batch).order_by("line")
        elif request.GET.get("filter") == "errors":
            rows = rows.exclude(errors=[])
        page = Paginator(rows, 25).get_page(request.GET.get("page"))
        for row in page:
            if row.errors:
                row.errors = [ERRORS[code] for code in row.errors]
            else:
                row.data["direction"] = Direction(row.data["direction"]).label
                row.data["transaction_date"] = date.fromisoformat(row.data["transaction_date"])
                row.data["amount"] = Decimal(row.data["amount"])
        context["page"] = page
    return render(request, "imports/detail.html", context)


def line_choices(request: HttpRequest) -> dict[int, str]:
    overrides = {
        int(key[4:]): str(value) for key, value in request.POST.items() if key.startswith("row_")
    }
    if len(overrides) > 25 or any(line < 2 or line > 2**31 - 1 for line in overrides):
        raise ValueError
    return overrides


@login_required
@require_POST
def choices(request: HttpRequest, pk: UUID) -> HttpResponse:
    try:
        saved = services.decide(
            cast(User, request.user),
            pk,
            int(request.POST.get("revision", "")),
            request.POST.get("decision", ""),
            line_choices(request),
        )
    except ValueError:
        return HttpResponseBadRequest()
    if not saved:
        messages.error(request, _("The preview changed. Review it again."))
    return redirect(reverse("imports:detail", kwargs={"pk": pk}, query=request.GET))


@login_required
@require_POST
def confirm(request: HttpRequest, pk: UUID) -> HttpResponse:
    try:
        overrides = line_choices(request)
        accepted = int(request.POST.get("skip", "0"))
        revision = int(request.POST.get("revision", ""))
    except ValueError:
        return HttpResponseBadRequest()
    batch = services.confirm(
        cast(User, request.user), pk, revision, accepted, request.POST.get("decision"), overrides
    )
    if batch is None:
        messages.error(
            request, _("Review the current matches and confirm the number of skipped rows.")
        )
    return redirect("imports:detail", pk=batch.pk if batch else pk)


@login_required
@require_http_methods(["GET", "POST"])
def delete(request: HttpRequest, pk: UUID) -> HttpResponse:
    owner = cast(User, request.user)
    batch = get_object_or_404(services.accessible(owner), pk=pk)
    if request.method == "POST":
        if request.POST.get("delete") != ("confirmed" if batch.confirmed else "preview"):
            return HttpResponseBadRequest()
        services.remove(owner, pk, batch.confirmed)
        return redirect("imports:index")
    return render(request, "imports/delete.html", {"batch": batch})
