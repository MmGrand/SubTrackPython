from unittest.mock import patch

import pytest
from django.conf import settings
from django.db import OperationalError, connection
from django.test import Client


def test_liveness_without_database(client: Client) -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "no-cache" in response.headers["Cache-Control"]


@pytest.mark.django_db
def test_readiness_with_postgresql(client: Client) -> None:
    assert connection.vendor == "postgresql"
    assert settings.EMAIL_BACKEND == "django.core.mail.backends.locmem.EmailBackend"
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_database_unavailable(client: Client) -> None:
    with patch("apps.core.views.connection.cursor", side_effect=OperationalError("private")):
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert b"private" not in response.content


def test_health_rejects_post(client: Client) -> None:
    assert client.post("/health/live").status_code == 405
    assert client.post("/health/ready").status_code == 405


def test_home_localized(client: Client) -> None:
    response = client.get("/", headers={"Accept-Language": "en"})
    assert response.status_code == 200
    assert b'lang="en"' in response.content
    assert b"Track recurring payments" in response.content
    response = client.get("/", headers={"Accept-Language": "ru"})
    assert response.status_code == 200
    assert b'lang="ru"' in response.content
    assert "Учёт регулярных платежей".encode() in response.content
