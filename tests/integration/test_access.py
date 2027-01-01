"""T10. Exercise the real URL configuration with verified, independent sessions."""

import json
import logging
from uuid import uuid4

import pytest
from django.http import Http404
from django.test import Client, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, resolve

from apps.imports.models import DetectionCandidate, ImportBatch
from apps.notifications.models import Notification
from apps.notifications.scheduler import schedule
from apps.subscriptions.models import BillingOccurrence, ScheduleRevision, Subscription
from tests.integration.test_candidates import confirm
from tests.integration.test_data import account, populate

pytestmark = pytest.mark.django_db

# Method policy for the application's own URL patterns. Dynamic paths below use real keys.
READ = (
    "/dashboard/",
    "/analytics/",
    "/calendar/",
    "/payments/",
    "/subscriptions/",
    "/settings/categories/",
    "/notifications/",
    "/imports/",
    "/imports/candidates/",
)
FORM = (
    "/settings/",
    "/settings/rates/",
    "/settings/categories/new/",
    "/subscriptions/new/",
    "/notifications/preferences/",
    "/accounts/delete/",
)
WRITE = (
    "/accounts/export/",
    "/notifications/read-all/",
    "/imports/headers/",
    "/imports/preview/",
)
PUBLIC = (
    "/",
    "/health/live",
    "/health/ready",
    "/accounts/verification-sent/",
    "/accounts/password-reset/sent/",
    "/accounts/reset/complete/",
)
AUTH = (
    "/accounts/signup/",
    "/accounts/resend/",
    "/accounts/login/",
    "/accounts/logout/",
    "/accounts/password-reset/",
    f"/accounts/verify/{uuid4()}/invalid/",
    "/accounts/reset/invalid/invalid/",
    "/i18n/setlang/",
    "/admin/login/",
)


def route_names(resolver: URLResolver, prefix: str = "") -> set[str]:
    names = set()
    for entry in resolver.url_patterns:
        if isinstance(entry, URLResolver):
            if entry.namespace != "admin":
                names.update(
                    route_names(
                        entry, prefix + entry.namespace + ":" if entry.namespace else prefix
                    )
                )
        elif isinstance(entry, URLPattern):
            names.add(prefix + str(entry.name))
    return names


@override_settings(SECURE_SSL_REDIRECT=True, ALLOWED_HOSTS=["testserver"])
def test_t01_origin_and_request_logs(client: Client) -> None:
    assert client.get("/health/live", HTTP_X_FORWARDED_PROTO="https").status_code == 301
    with override_settings(SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https")):
        assert client.get("/health/live", HTTP_X_FORWARDED_PROTO="https").status_code == 200
    assert client.get("/health/live", secure=True, HTTP_HOST="unknown.test").status_code == 400
    strict = Client(enforce_csrf_checks=True)
    response = strict.get("/accounts/login/", secure=True, HTTP_X_REQUEST_ID="fake")
    assert "script-src 'self'" in response["Content-Security-Policy"]
    assert response["X-Frame-Options"] == "DENY"
    fields = {"csrfmiddlewaretoken": strict.cookies["csrftoken"].value}
    denied = strict.post(
        "/accounts/login/", fields, secure=True, HTTP_ORIGIN="https://untrusted.test"
    )
    assert denied.status_code == 403
    assert denied["X-Request-ID"] != response["X-Request-ID"] != "fake"
    assert (
        strict.post(
            "/accounts/login/", fields, secure=True, HTTP_ORIGIN="https://testserver"
        ).status_code
        == 200
    )
    for name in ("django.server", "django.request", "django.security.csrf"):
        logger = logging.getLogger(name)
        record = logger.makeRecord(
            name,
            logging.WARNING,
            "",
            0,
            "GET /accounts/reset/private/token/?query=secret",
            (),
            None,
            extra={"status_code": 403, "request": denied.wsgi_request},
        )
        handler = (logger.handlers or logging.getLogger("django.security").handlers)[0]
        line = handler.format(record)
        assert "private" not in line and "secret" not in line and "token" not in line
        assert json.loads(line)["request_id"] == denied["X-Request-ID"]


def test_t10_routes(client: Client) -> None:
    owner = account("protected@example.test")
    item = populate(owner)
    Subscription.objects.filter(pk=item.pk).update(name="ExclusivePrivateLabel")
    batch = ImportBatch.objects.get(owner=owner)
    candidate = DetectionCandidate.objects.get(owner=owner)
    DetectionCandidate.objects.filter(pk=candidate.pk).update(
        status="pending", matched_subscription=None
    )
    note = Notification.objects.get(owner=owner)
    event = BillingOccurrence.objects.get(subscription=item)
    other = account("visitor@example.test")
    own = populate(other)
    own_event = BillingOccurrence.objects.get(subscription=own)
    mine = Client()
    mine.force_login(owner)
    client.force_login(other)
    guest = Client()
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(owner)
    subscription = f"/subscriptions/{item.pk}/"
    category = f"/settings/categories/{item.category_id}/"
    upload = f"/imports/{batch.pk}/"
    suggestion = f"/imports/candidates/{candidate.pk}/"
    details = [subscription, upload, suggestion]
    forms = [
        subscription + "edit/",
        category + "edit/",
        category + "archive/",
        upload + "delete/",
        suggestion + "new/",
        *(subscription + action + "/" for action in ("pause", "resume", "cancel", "archive")),
        *(f"/payments/{item.pk}/{event.pk}/{action}/" for action in ("pay", "skip")),
    ]
    actions = [
        f"/notifications/{note.pk}/read/",
        upload + "choices/",
        upload + "confirm/",
        suggestion + "reject/",
        suggestion + "link/",
    ]
    routes = (*READ, *FORM, *WRITE, *details, *forms, *actions)
    assert {resolve(path).view_name for path in (*routes, *PUBLIC, *AUTH)} - {
        "admin:login"
    } == route_names(get_resolver())
    for path in (*PUBLIC, *AUTH):
        assert b"ExclusivePrivateLabel" not in guest.get(path).content
        assert b"ExclusivePrivateLabel" not in client.get(path).content
    for path in PUBLIC:
        assert guest.post(path).status_code == 405, path
    for path in (*routes, *AUTH):
        assert strict.post(path).status_code == 403, path
    for path in routes:
        assert guest.get(path).status_code == 302, path
        assert guest.post(path).status_code == 302, path
    for path in (*READ, *FORM):
        assert mine.get(path).status_code == 200, path
        response = client.get(path)
        assert response.status_code == 200, path
        assert (
            b"ExclusivePrivateLabel" not in response.content
            and owner.email.encode() not in response.content
        ), path
    for path in (*details, *forms):
        assert client.get(path).status_code == 404, path
        assert mine.get(path).status_code in (200, 400), path
    for path in (*actions, *WRITE):
        assert mine.get(path).status_code == 405, path
    for path in (*READ, *details):
        assert mine.post(path).status_code == 405, path
    data = {"revision": "0", "subscription": str(own.pk), "delete": "confirmed"}
    for path in (*actions, *forms):
        assert client.post(path, data).status_code == 404, path
    for path in (
        f"/payments/{own.pk}/{event.pk}/skip/",
        f"/payments/{item.pk}/{own_event.pk}/pay/",
        f"/subscriptions/{own.pk}/edit/?revision={ScheduleRevision.objects.get(subscription=item).pk}",
    ):
        assert client.get(path).status_code == client.post(path, data).status_code == 404, path
    assert client.post("/notifications/read-all/", {"id": str(note.pk)}).status_code == 302
    with pytest.raises(Http404):
        schedule(other, item.pk)
    assert Notification.objects.get(pk=note.pk).read_at is None
    assert DetectionCandidate.objects.get(pk=candidate.pk).status == "pending"
    assert ImportBatch.objects.filter(pk=batch.pk, owner=owner).exists()
    assert Subscription.objects.get(pk=item.pk).archived_at is None
    assert BillingOccurrence.objects.get(pk=event.pk).status == "paid"
    assert client.get("/admin/").status_code == 302


def test_t10_admin_owner_filter(client: Client) -> None:
    staff = account("operator@example.test")
    staff.is_staff = staff.is_superuser = True
    staff.save()
    item = populate(account("private@example.test"))
    client.force_login(staff)
    for obj in (
        item,
        item.category,
        BillingOccurrence.objects.get(),
        ScheduleRevision.objects.get(),
    ):
        root = f"/admin/subscriptions/{obj._meta.model_name}/"
        assert client.get(root).status_code == 200
        assert str(obj.pk).encode() not in client.get(root).content
        assert client.get(f"{root}{obj.pk}/change/").status_code == 404
        assert client.post(f"{root}{obj.pk}/change/", {"name": "new"}).status_code == 404
    assert Subscription.objects.get().name == item.name


def test_t10_private_lists_and_bulk_updates(client: Client) -> None:
    owner = account("bank@example.test")
    batch = confirm(owner, source="PrivateSource")
    other = account("second@example.test")
    client.force_login(other)
    assert b"PrivateSource" not in client.get("/imports/").content
    assert b"spotify" not in client.get("/imports/candidates/").content.lower()
    assert client.post(f"/imports/{batch.pk}/delete/", {"delete": "confirmed"}).status_code == 404
    assert batch.operations.count() == 3
