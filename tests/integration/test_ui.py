from decimal import Decimal

import pytest
from django.test import Client, RequestFactory
from django.utils import timezone, translation

from apps.accounts.models import User
from apps.core.views import bad_request, server_error


def test_public_example_is_labelled_and_usable_without_scripts(client: Client) -> None:
    response = client.get("/", headers={"Accept-Language": "en"})
    assert response.status_code == 200
    assert b"Example" in response.content
    assert b"six fictional subscriptions" in response.content
    assert response.content.count(b"data-category=") == 6
    assert b'<a href="#subscriptions"' in response.content
    assert b'<a href="#categories"' in response.content
    assert b'<link rel="stylesheet" href="/static/css/base.css">' in response.content
    assert b'<script defer src="/static/js/ui.js">' in response.content
    for group in response.context["categories"]:
        amounts = [
            Decimal(row["amount"].replace("\u00a0", ""))
            for row in response.context["example"]
            if row["category"] == group["key"]
        ]
        assert amounts and sum(amounts) == Decimal(group["amount"].replace("\u00a0", ""))


@pytest.mark.django_db
def test_private_overview_only_uses_own_preferences(client: Client) -> None:
    user = User.objects.create_user("preview@example.test", email_verified_at=timezone.now())
    user.profile.timezone = "America/Argentina/Buenos_Aires"
    user.profile.base_currency = "PLN"
    user.profile.locale = "en"
    user.profile.save()
    client.force_login(user)
    assert client.get("/").headers["Location"] == "/dashboard/"
    overview = client.get("/dashboard/")
    assert b"No subscriptions yet" in overview.content
    assert b"PLN" in overview.content and b"America/Argentina/Buenos_Aires" in overview.content
    assert b"data-category=" not in overview.content
    settings = client.get("/settings/")
    assert settings.content.count(b"<select ") == 3
    assert b'<option value="PLN" selected>' in settings.content
    assert b'<label for="id_timezone">' in settings.content
    heading = settings.content.partition(b'<header class="page-heading">')[2].partition(
        b"</header>"
    )[0]
    profile = settings.content.partition(b'<section class="card account-panel">')[2].partition(
        b"</section>"
    )[0]
    assert b"/settings/categories/" in heading
    assert b"/settings/categories/" not in profile
    assert profile.strip().startswith(b"<h2>")
    assert b"/accounts/password-reset/" in profile


@pytest.mark.django_db
def test_invalid_form_renders_linked_errors(client: Client) -> None:
    response = client.post("/accounts/signup/", {"email": "invalid"})
    assert response.status_code == 200
    assert b'aria-invalid="true"' in response.content
    assert b'id="id_email_error"' in response.content
    assert b'class="errorlist"' in response.content


def test_server_error_uses_shared_styles_without_a_session() -> None:
    response = server_error(RequestFactory().get("/"))
    assert response.status_code == 500
    assert b"/static/css/base.css" in response.content
    assert b'name="csrfmiddlewaretoken"' not in response.content


@pytest.mark.parametrize("lang", ["ru", "en"])
def test_error_pages_announce_the_code_in_the_title(lang: str) -> None:
    request = RequestFactory().get("/")
    with translation.override(lang):
        for response in (bad_request(request, ValueError()), server_error(request)):
            html = response.content.decode()
            heading = html.partition("<h1>")[2].partition("</h1>")[0]
            assert heading.startswith(str(response.status_code))
            assert f"<title>{heading} · SubTrack</title>" in html
            assert f'<html lang="{lang}">' in html
            assert 'href="/"' in html
