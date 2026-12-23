import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from smtplib import SMTPException
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest
from django.contrib.auth import authenticate
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.db import (
    IntegrityError,
    OperationalError,
    close_old_connections,
    connection,
    transaction,
)
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.accounts.middleware import ProfileMiddleware, consume_attempt
from apps.accounts.models import Profile, RateLimitBucket, User
from apps.accounts.services import verification_token, verify_email

PASSWORD = "a-long-synthetic-password!42"
NEW_PASSWORD = "another-synthetic-password!93"
EMAIL = "first@example.test"


def signup(client: Client, email: str = EMAIL) -> HttpResponseBase:
    return client.post(
        reverse("accounts:signup"),
        {"email": email, "password1": PASSWORD, "password2": PASSWORD},
    )


def signed_up_user(email: str = EMAIL, *, confirmed: bool = True) -> User:
    return User.objects.create_user(
        email, PASSWORD, email_verified_at=timezone.now() if confirmed else None
    )


def mail_link() -> str:
    assert mail.outbox
    match = re.search(r"https?://[^\s]+", str(mail.outbox[-1].body))
    assert match is not None
    return urlsplit(match.group()).path


def verification_link(user: User) -> str:
    return reverse("accounts:verify", args=[user.pk, verification_token.make_token(user)])


def reset_link(user: User) -> str:
    return reverse(
        "accounts:password_reset_confirm",
        args=[
            urlsafe_base64_encode(force_bytes(user.pk)),
            default_token_generator.make_token(user),
        ],
    )


@pytest.mark.django_db
def test_signup_verify_login_logout(client: Client) -> None:
    client.cookies["django_language"] = "en"
    response = signup(client, "First@Example.test")
    assert response.status_code == 302
    assert response.headers["Location"] == reverse("accounts:verification_sent")
    user = User.objects.get(email=EMAIL)
    assert user.profile.locale == "en"
    assert user.profile.timezone == "UTC" and user.profile.base_currency == "RUB"
    assert user.email_verified_at is None and user.check_password(PASSWORD)
    assert mail.outbox[-1].to == [EMAIL]
    assert "Confirm your SubTrack email" in mail.outbox[-1].subject
    link = mail_link()

    assert client.get("/dashboard/").status_code == 302
    assert client.get("/settings/").status_code == 302
    assert not client.login(username=EMAIL, password=PASSWORD)
    assert client.get(link).status_code == 200
    user.refresh_from_db()
    assert user.email_verified_at is None
    assert client.post(link, {"password": "wrong"}).status_code == 200
    assert client.post(link, {"password": PASSWORD}).status_code == 302
    user.refresh_from_db()
    verified_at = user.email_verified_at
    assert verified_at is not None
    assert client.post(link, {"password": PASSWORD}).status_code == 200
    user.refresh_from_db()
    assert user.email_verified_at == verified_at

    response = client.post(reverse("accounts:login"), {"username": EMAIL, "password": PASSWORD})
    assert response.status_code == 302 and response.headers["Location"] == "/dashboard/"
    assert b"No subscriptions yet" in client.get("/dashboard/").content
    assert client.get(reverse("accounts:logout")).status_code == 405
    assert client.post(reverse("accounts:logout")).status_code == 302
    assert client.get("/dashboard/").status_code == 302


@pytest.mark.django_db
def test_duplicate_and_invalid_signup(client: Client) -> None:
    response = client.post(
        reverse("accounts:signup"), {"email": EMAIL, "password1": "123", "password2": "321"}
    )
    assert response.status_code == 200
    assert not User.objects.exists()
    assert signup(client).status_code == 302
    duplicate = signup(client, EMAIL.upper())
    assert duplicate.status_code == 302 and duplicate.headers["Location"] == reverse(
        "accounts:verification_sent"
    )
    assert User.objects.count() == Profile.objects.count() == 1
    assert len(mail.outbox) == 1


@pytest.mark.django_db
def test_expired_link_resend_and_wrong_user(client: Client) -> None:
    user = signed_up_user(confirmed=False)
    other = signed_up_user("other@example.test", confirmed=False)
    with patch.object(verification_token, "_now", return_value=datetime.now() - timedelta(hours=2)):
        expired = verification_link(user)
    assert client.post(expired, {"password": PASSWORD}).status_code == 200
    user.refresh_from_db()
    assert user.email_verified_at is None
    wrong_user = reverse("accounts:verify", args=[other.pk, verification_token.make_token(user)])
    assert client.post(wrong_user, {"password": PASSWORD}).status_code == 200
    other.refresh_from_db()
    assert other.email_verified_at is None
    response = client.post(reverse("accounts:resend"), {"email": EMAIL})
    assert response.status_code == 302
    assert client.post(mail_link(), {"password": PASSWORD}).status_code == 302
    client.post(reverse("accounts:resend"), {"email": EMAIL})
    client.post(reverse("accounts:resend"), {"email": "missing@example.test"})
    assert len(mail.outbox) == 1


@pytest.mark.django_db
def test_email_failure_keeps_recoverable_account(client: Client) -> None:
    with patch("apps.accounts.services.send_mail", side_effect=SMTPException("private")):
        assert signup(client).status_code == 302
    user = User.objects.get(email=EMAIL)
    assert user.email_verified_at is None
    assert client.post(reverse("accounts:resend"), {"email": EMAIL}).status_code == 302
    assert client.post(mail_link(), {"password": PASSWORD}).status_code == 302


@pytest.mark.django_db
def test_reset_email_failure_is_generic(client: Client, caplog: pytest.LogCaptureFixture) -> None:
    signed_up_user()
    with patch("apps.accounts.forms.send_mail", side_effect=SMTPException("private")):
        response = client.post(reverse("accounts:password_reset"), {"email": EMAIL})
    assert response.status_code == 302
    assert response.headers["Location"] == reverse("accounts:password_reset_done")
    assert "Password reset delivery failed" in caplog.text
    assert EMAIL not in caplog.text and "private" not in caplog.text


@pytest.mark.django_db
def test_password_reset_and_session_invalidation(client: Client) -> None:
    user = signed_up_user()
    existing_session = Client()
    assert existing_session.login(username=EMAIL, password=PASSWORD)
    result = client.post(reverse("accounts:password_reset"), {"email": EMAIL.upper()})
    assert result.status_code == 302
    link = mail_link()
    other = Client()
    redirect = other.get(link)
    assert redirect.status_code == 302
    confirm_url = redirect.headers["Location"]
    assert "set-password" in confirm_url
    assert client.get(link).headers["Location"] == confirm_url
    response = client.post(
        confirm_url, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}
    )
    assert response.status_code == 302 and response.headers["Location"] == reverse(
        "accounts:password_reset_complete"
    )
    assert authenticate(username=EMAIL, password=PASSWORD) is None
    assert authenticate(username=EMAIL, password=NEW_PASSWORD) == user
    assert existing_session.get("/dashboard/").status_code == 302
    assert (
        other.post(confirm_url, {"new_password1": PASSWORD, "new_password2": PASSWORD}).status_code
        == 200
    )
    assert client.get(link).status_code == 200
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    response = client.post(reverse("accounts:password_reset"), {"email": "missing@example.test"})
    assert (
        response.status_code == 302
        and response.headers["Location"] == result.headers["Location"]
        and len(mail.outbox) == 1
    )


@pytest.mark.django_db
def test_reset_expiry_and_unverified_recovery(client: Client) -> None:
    user = signed_up_user(confirmed=False)
    with patch.object(
        default_token_generator, "_now", return_value=datetime.now() - timedelta(hours=2)
    ):
        expired = reset_link(user)
    assert client.get(expired).status_code == 200
    client.post(reverse("accounts:password_reset"), {"email": EMAIL})
    url = client.get(mail_link()).headers["Location"]
    assert (
        client.post(url, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}).status_code
        == 302
    )
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD) and user.email_verified_at is None
    assert not client.login(username=EMAIL, password=NEW_PASSWORD)
    client.post(reverse("accounts:resend"), {"email": EMAIL})
    assert client.post(mail_link(), {"password": NEW_PASSWORD}).status_code == 302


@pytest.mark.django_db
def test_profile_isolation_and_validation(client: Client) -> None:
    user = signed_up_user()
    other = signed_up_user("other@example.test")
    other_client = Client()
    assert client.login(username=EMAIL, password=PASSWORD)
    assert other_client.login(username=other.email, password=PASSWORD)
    result = client.post(
        "/settings/",
        {"locale": "en", "timezone": "Asia/Tokyo", "base_currency": "JPY", "user": str(other.pk)},
    )
    assert result.status_code == 302
    user.profile.refresh_from_db()
    other.profile.refresh_from_db()
    assert (user.profile.locale, user.profile.timezone, user.profile.base_currency) == (
        "en",
        "Asia/Tokyo",
        "JPY",
    )
    assert (other.profile.locale, other.profile.timezone, other.profile.base_currency) == (
        "ru",
        "UTC",
        "RUB",
    )
    response = client.get("/settings/", headers={"Accept-Language": "ru"})
    assert b'lang="en"' in response.content and response.headers["Content-Language"] == "en"
    assert other.email.encode() not in response.content
    response = other_client.get("/settings/")
    assert b'lang="ru"' in response.content and EMAIL.encode() not in response.content
    invalid = client.post(
        "/settings/", {"locale": "xx", "timezone": "Mars/Olympus", "base_currency": "XXX"}
    )
    assert invalid.status_code == 200
    user.profile.refresh_from_db()
    assert user.profile.base_currency == "JPY"
    with pytest.raises(IntegrityError), transaction.atomic():
        Profile.objects.filter(user=user).update(base_currency="XXX")


@pytest.mark.django_db
def test_profile_middleware_activates_and_restores_context() -> None:
    user = signed_up_user()
    user.profile.locale = "en"
    user.profile.timezone = "Pacific/Auckland"
    user.profile.save()
    request = RequestFactory().get("/dashboard/")
    request.user = user

    def view(request: HttpRequest) -> HttpResponse:
        assert translation.get_language() == "en"
        assert timezone.get_current_timezone_name() == "Pacific/Auckland"
        return HttpResponse()

    original_locale = translation.get_language()
    original_zone = timezone.get_current_timezone_name()
    ProfileMiddleware(view)(request)
    assert translation.get_language() == original_locale
    assert timezone.get_current_timezone_name() == original_zone


@pytest.mark.django_db
def test_health_endpoints_do_not_load_profile_or_session(client: Client) -> None:
    signed_up_user()
    assert client.login(username=EMAIL, password=PASSWORD)
    with patch(
        "django.contrib.sessions.backends.db.SessionStore.load", side_effect=OperationalError
    ):
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 200


@pytest.mark.django_db
def test_csrf_logout_and_protected_profile() -> None:
    client = Client(enforce_csrf_checks=True)
    assert signup(client).status_code == 403
    user = signed_up_user(confirmed=False)
    assert client.post(verification_link(user), {"password": PASSWORD}).status_code == 403
    assert client.post(reverse("accounts:resend"), {"email": EMAIL}).status_code == 403
    assert client.post(reverse("accounts:password_reset"), {"email": EMAIL}).status_code == 403
    assert (
        client.post(
            reverse("accounts:login"), {"username": EMAIL, "password": PASSWORD}
        ).status_code
        == 403
    )
    user.email_verified_at = timezone.now()
    user.save(update_fields=["email_verified_at"])
    assert client.login(username=EMAIL, password=PASSWORD)
    assert client.post("/settings/", {"locale": "en"}).status_code == 403
    assert client.post(reverse("accounts:logout")).status_code == 403
    assert client.get("/dashboard/").status_code == 200
    token = client.cookies["csrftoken"].value
    assert (
        client.post(reverse("accounts:logout"), {"csrfmiddlewaretoken": token}).status_code == 302
    )
    assert client.get("/dashboard/").status_code == 302


@pytest.mark.django_db
@pytest.mark.parametrize(
    "route, data",
    [
        ("accounts:login", {"username": EMAIL, "password": "wrong"}),
        ("accounts:signup", {"email": EMAIL}),
        ("accounts:resend", {"email": EMAIL}),
        ("accounts:password_reset", {"email": EMAIL}),
        ("admin:login", {"username": EMAIL, "password": "wrong"}),
    ],
)
def test_rate_limit(client: Client, route: str, data: dict[str, str]) -> None:
    url = reverse(route)
    with patch(
        "apps.accounts.middleware.timezone.now",
        return_value=datetime(2026, 12, 23, 12, 0, tzinfo=UTC),
    ):
        for _ in range(5):
            assert client.post(url, data).status_code != 429
        response = Client().post(url, data)
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert all(EMAIL not in key for key in RateLimitBucket.objects.values_list("key", flat=True))


@pytest.mark.django_db
def test_ip_limit_and_expired_buckets() -> None:
    now = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    with patch("apps.accounts.middleware.timezone.now", return_value=now):
        for i in range(30):
            assert consume_attempt("login", "127.0.0.1", str(i)) == 0
        assert consume_attempt("login", "127.0.0.1", "new") > 0
    with patch("apps.accounts.middleware.timezone.now", return_value=now + timedelta(minutes=15)):
        assert consume_attempt("login", "127.0.0.1", "new") == 0
    assert RateLimitBucket.objects.count() == 2


@pytest.mark.django_db
def test_confirmation_limits_and_csrf(client: Client) -> None:
    user = signed_up_user(confirmed=False)
    verify_url = verification_link(user)
    reset_url = client.get(reset_link(user)).headers["Location"]
    with patch(
        "apps.accounts.middleware.timezone.now",
        return_value=datetime(2026, 12, 23, 12, 0, tzinfo=UTC),
    ):
        for _ in range(5):
            assert client.post(verify_url, {"password": "wrong"}).status_code == 200
            assert (
                client.post(reset_url, {"new_password1": "1", "new_password2": "2"}).status_code
                == 200
            )
        assert client.post(verify_url, {"password": PASSWORD}).status_code == 429
        assert (
            client.post(
                reset_url, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}
            ).status_code
            == 429
        )
    csrf_client = Client(enforce_csrf_checks=True)
    url = csrf_client.get(reset_link(user)).headers["Location"]
    assert (
        csrf_client.post(
            url, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}
        ).status_code
        == 403
    )
    user.refresh_from_db()
    assert user.email_verified_at is None and user.check_password(PASSWORD)


@pytest.mark.django_db
def test_login_redirect_and_disabled_account(client: Client) -> None:
    user = signed_up_user()
    response = client.post(
        reverse("accounts:login"),
        {"username": EMAIL, "password": PASSWORD, "next": "https://external.example.test/"},
    )
    assert response.status_code == 302 and response.headers["Location"] == "/dashboard/"
    user.is_active = False
    user.save(update_fields=["is_active"])
    assert client.get("/dashboard/").status_code == 302
    assert not client.login(username=EMAIL, password=PASSWORD)


@pytest.mark.django_db(transaction=True)
def test_concurrent_verification_and_rate_limit() -> None:
    user = signed_up_user(confirmed=False)
    token = verification_token.make_token(user)

    def verify() -> bool:
        try:
            return verify_email(user.pk, token, PASSWORD)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(lambda _: verify(), range(2))) == [False, True]

    def consume(_: int) -> int:
        try:
            return consume_attempt("login", "127.0.0.1", EMAIL)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=6) as executor:
        assert sum(result == 0 for result in executor.map(consume, range(6))) == 5


@pytest.mark.django_db(transaction=True)
def test_concurrent_signup_creates_one_user_and_profile() -> None:
    def register(email: str) -> User | None:
        try:
            return User.objects.register_user(email, PASSWORD, "en")
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        created = list(executor.map(register, [EMAIL, EMAIL.upper()]))
    assert sum(user is not None for user in created) == 1
    assert User.objects.count() == Profile.objects.count() == 1
    assert User.objects.get(email=EMAIL).profile.locale == "en"


@pytest.mark.django_db(transaction=True)
def test_migration_backfills_existing_users() -> None:
    before = [("accounts", "0001_initial")]
    after = [("accounts", "0002_ratelimitbucket_profile")]
    executor = MigrationExecutor(connection)
    executor.migrate(before)
    try:
        old_user = executor.loader.project_state(before).apps.get_model("accounts", "User")
        legacy = old_user.objects.create(email="legacy@example.test", password="!")
    finally:
        MigrationExecutor(connection).migrate(after)
    profile = Profile.objects.get(user_id=legacy.pk)
    assert (profile.locale, profile.timezone, profile.base_currency) == ("ru", "UTC", "RUB")
    assert profile.user.email_verified_at is None


def test_localized_error_page_and_csp(client: Client) -> None:
    response = client.get("/missing/", headers={"Accept-Language": "en"})
    assert response.status_code == 404
    assert b"Page not found" in response.content
    assert "form-action 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["Referrer-Policy"] == "same-origin"
