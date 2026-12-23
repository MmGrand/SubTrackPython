import uuid
from typing import Any, ClassVar
from zoneinfo import available_timezones

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email: str | None) -> str:
        return super().normalize_email(email).strip().lower()

    def get_by_natural_key(self, username: str | None) -> User:
        return self.get(email__iexact=self.normalize_email(username))

    def _new_user(self, email: str, password: str | None, **extra_fields: Any) -> User:
        email = self.normalize_email(email)
        if not email:
            raise ValueError("An email address is required")
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields: Any) -> User:
        user = self._new_user(email, password, **extra_fields)
        with transaction.atomic(using=self._db):
            user.save(using=self._db)
            Profile.objects.using(self._db).create(user=user)
        return user

    def register_user(self, email: str, password: str, locale: str) -> User | None:
        user = self._new_user(email, password)
        with transaction.atomic(using=self._db):
            # Duplicate addresses are expected during signup. Avoid a database error
            # that could put conflicting account data in PostgreSQL's error log.
            self.bulk_create([user], ignore_conflicts=True)
            if not self.filter(pk=user.pk, email=user.email).exists():
                return None
            Profile.objects.using(self._db).create(user=user, locale=locale)
        return user

    def create_superuser(
        self, email: str, password: str | None = None, **extra_fields: Any
    ) -> User:
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields["is_staff"] is not True or extra_fields["is_superuser"] is not True:
            raise ValueError("Superuser must have is_staff=True and is_superuser=True")
        if not password:
            raise ValueError("A superuser password is required")
        extra_fields.setdefault("email_verified_at", timezone.now())
        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(_("email address"), unique=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    date_joined = models.DateTimeField(default=timezone.now)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = []
    objects = UserManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("email"), name="accounts_user_email_ci_unique"),
        ]

    def __str__(self) -> str:
        return self.email


class Locale(models.TextChoices):
    RUSSIAN = "ru", _("Russian")
    ENGLISH = "en", _("English")


class Currency(models.TextChoices):
    RUB = "RUB", "RUB"
    USD = "USD", "USD"
    EUR = "EUR", "EUR"
    GBP = "GBP", "GBP"
    SEK = "SEK", "SEK"
    BYN = "BYN", "BYN"
    KZT = "KZT", "KZT"
    UAH = "UAH", "UAH"
    PLN = "PLN", "PLN"
    JPY = "JPY", "JPY"


TIMEZONES = sorted(available_timezones())


def validate_timezone(value: str) -> None:
    if value not in TIMEZONES:
        raise ValidationError(_("Select a valid time zone."))


class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True)
    locale = models.CharField(
        _("Language"), max_length=2, choices=Locale.choices, default=Locale.RUSSIAN
    )
    timezone = models.CharField(
        _("Time zone"), max_length=64, default="UTC", validators=[validate_timezone]
    )
    base_currency = models.CharField(
        _("Base currency"), max_length=3, choices=Currency.choices, default=Currency.RUB
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(locale__in=Locale.values), name="accounts_profile_locale_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(base_currency__in=Currency.values),
                name="accounts_profile_currency_valid",
            ),
        ]

    def __str__(self) -> str:
        return str(self.pk)


class RateLimitBucket(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    expires_at = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return self.key
