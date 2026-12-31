import logging
from collections.abc import Iterable
from smtplib import SMTPException
from typing import TYPE_CHECKING, Any

from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import PasswordResetForm
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import TIMEZONES, Profile, User

logger = logging.getLogger(__name__)


class EmailForm(forms.Form):
    email = forms.EmailField(
        label=_("Email address"),
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )


class SignupForm(EmailForm):
    password1 = forms.CharField(
        label=_("Password"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text=password_validation.password_validators_help_text_html(),
    )
    password2 = forms.CharField(
        label=_("Password confirmation"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or self.cleaned_data
        email = cleaned.get("email")
        password = cleaned.get("password1")
        if password and email:
            try:
                password_validation.validate_password(password, User(email=email))
            except forms.ValidationError as exc:
                self.add_error("password1", exc)
        if password and cleaned.get("password2") and password != cleaned["password2"]:
            self.add_error("password2", _("The passwords do not match."))
        return cleaned


class VerifyForm(forms.Form):
    password = forms.CharField(
        label=_("Password"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class ExportForm(VerifyForm):
    format = forms.ChoiceField(
        label=_("File format"),
        widget=forms.RadioSelect,
        initial="json",
        choices=[
            ("json", _("All my data (JSON)")),
            ("subscriptions", _("Subscriptions (CSV)")),
            ("payments", _("Payments (CSV)")),
        ],
    )
    field_order = ["format", "password"]


class DeleteAccountForm(VerifyForm):
    confirm = forms.BooleanField(label=_("I understand that deletion is permanent."))


if TYPE_CHECKING:
    ProfileModelForm = forms.ModelForm[Profile]
else:
    ProfileModelForm = forms.ModelForm


class ProfileForm(ProfileModelForm):
    timezone = forms.ChoiceField(label=_("Time zone"), choices=[(zone, zone) for zone in TIMEZONES])

    class Meta:
        model = Profile
        fields = ["locale", "timezone", "base_currency"]


class ResetForm(PasswordResetForm):
    def get_users(self, email: str) -> Iterable[User]:
        # Unverified accounts can recover their password, then request confirmation again.
        return super().get_users(User.objects.normalize_email(email))

    def send_mail(
        self,
        subject_template_name: str,
        email_template_name: str,
        context: dict[str, Any],
        from_email: str | None,
        to_email: str,
        html_email_template_name: str | None = None,
    ) -> None:
        user: User = context["user"]
        locale = user.profile.locale if hasattr(user, "profile") else translation.get_language()
        with translation.override(locale):
            subject = "".join(render_to_string(subject_template_name, context).splitlines())
            body = render_to_string(email_template_name, context)
        try:
            send_mail(subject, body, from_email, [to_email])
        except OSError, SMTPException:
            logger.warning("Password reset delivery failed")
