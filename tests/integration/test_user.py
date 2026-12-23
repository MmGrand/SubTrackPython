import uuid

import pytest
from django.contrib.auth import authenticate
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import User


@pytest.mark.django_db
def test_user_creation_and_authentication() -> None:
    user = User.objects.create_user("  Example@EXAMPLE.test  ", "test-password-123")
    assert user.email == "example@example.test"
    assert isinstance(user.pk, uuid.UUID)
    assert user.password != "test-password-123"
    assert user.check_password("test-password-123")
    assert not user.is_staff
    assert user.email_verified_at is None
    assert user.profile.locale == "ru"
    assert authenticate(username="EXAMPLE@example.test", password="test-password-123") is None
    user.email_verified_at = timezone.now()
    user.save(update_fields=["email_verified_at"])
    assert authenticate(username="EXAMPLE@example.test", password="test-password-123") == user


@pytest.mark.django_db
def test_email_uniqueness_case_insensitive_in_database() -> None:
    User.objects.create_user("user@example.test", "password")
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create(email="USER@example.test")
    assert User.objects.count() == 1


@pytest.mark.django_db
def test_superuser() -> None:
    user = User.objects.create_superuser("admin@example.test", "test-password-123")
    assert user.is_staff and user.is_superuser
    assert user.email_verified_at is not None


def test_manager_rejects_invalid_input() -> None:
    with pytest.raises(ValueError):
        User.objects.create_user(" ")
    with pytest.raises(ValueError):
        User.objects.create_superuser("admin@example.test", "password", is_staff=False)
