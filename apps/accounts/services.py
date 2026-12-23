import logging
from smtplib import SMTPException
from uuid import UUID

from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.mail import send_mail
from django.db import transaction
from django.http import HttpRequest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone, translation

from apps.accounts.models import Locale, User

logger = logging.getLogger(__name__)


class VerificationTokenGenerator(PasswordResetTokenGenerator):
    key_salt = "apps.accounts.email_verification"

    def _make_hash_value(self, user: User, timestamp: int) -> str:
        return f"{super()._make_hash_value(user, timestamp)}{user.email_verified_at}"


verification_token = VerificationTokenGenerator()


def send_verification(request: HttpRequest, user: User, locale: str) -> None:
    url = request.build_absolute_uri(
        reverse("accounts:verify", args=[user.pk, verification_token.make_token(user)])
    )
    with translation.override(locale):
        subject = render_to_string("accounts/verify_subject.txt").strip()
        body = render_to_string("accounts/verify_email.txt", {"url": url})
    try:
        send_mail(subject, body, None, [user.email])
    except OSError, SMTPException:
        logger.warning("Email verification delivery failed")


def register(request: HttpRequest, email: str, password: str, locale: str) -> None:
    user = User.objects.register_user(email, password, locale)
    if user is not None:
        send_verification(request, user, locale)


def resend_verification(request: HttpRequest, email: str) -> None:
    user = (
        User.objects.filter(
            email__iexact=User.objects.normalize_email(email),
            is_active=True,
            email_verified_at__isnull=True,
        )
        .select_related("profile")
        .first()
    )
    if user is not None:
        locale = user.profile.locale if hasattr(user, "profile") else Locale.RUSSIAN
        send_verification(request, user, locale)


def verify_email(user_id: UUID, token: str, password: str) -> bool:
    with transaction.atomic():
        user = User.objects.select_for_update().filter(pk=user_id, is_active=True).first()
        if (
            user is None
            or user.email_verified_at is not None
            or not verification_token.check_token(user, token)
            or not user.check_password(password)
        ):
            return False
        user.email_verified_at = timezone.now()
        user.save(update_fields=["email_verified_at"])
        return True
