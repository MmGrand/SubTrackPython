from typing import Any, cast
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordResetConfirmView
from django.db import transaction
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.shortcuts import redirect, render
from django.utils import translation
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from apps.accounts import services
from apps.accounts.forms import EmailForm, ProfileForm, SignupForm, VerifyForm
from apps.accounts.models import Locale, User


@sensitive_post_parameters("password1", "password2")
@never_cache
@require_http_methods(["GET", "POST"])
def signup(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = SignupForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        locale = translation.get_language() or Locale.RUSSIAN
        services.register(
            request, form.cleaned_data["email"], form.cleaned_data["password1"], locale
        )
        return redirect("accounts:verification_sent")
    return render(request, "accounts/signup.html", {"form": form})


@never_cache
@require_http_methods(["GET", "POST"])
def resend(request: HttpRequest) -> HttpResponse:
    form = EmailForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        services.resend_verification(request, form.cleaned_data["email"])
        return redirect("accounts:verification_sent")
    return render(request, "accounts/resend.html", {"form": form})


@sensitive_post_parameters("password")
@never_cache
@require_http_methods(["GET", "POST"])
def verify(request: HttpRequest, user_id: UUID, token: str) -> HttpResponse:
    form = VerifyForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        if services.verify_email(user_id, token, form.cleaned_data["password"]):
            messages.success(request, _("Email confirmed. You can now sign in."))
            return redirect("accounts:login")
        form.add_error(
            None,
            _(
                "This link or password is invalid, or the link has expired. "
                "Request a new link if needed."
            ),
        )
    return render(request, "accounts/verify.html", {"form": form})


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def profile(request: HttpRequest) -> HttpResponse:
    user = cast(User, request.user)
    instance = user.profile
    form = ProfileForm(request.POST if request.method == "POST" else None, instance=instance)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        with translation.override(saved.locale):
            messages.success(request, _("Settings saved."))
        response = redirect("settings")
        response.set_cookie(
            settings.LANGUAGE_COOKIE_NAME,
            saved.locale,
            samesite="Lax",
            secure=settings.SESSION_COOKIE_SECURE,
        )
        return response
    return render(request, "accounts/profile.html", {"form": form})


class LockedPasswordResetConfirmView(PasswordResetConfirmView):
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if request.method == "POST":
            with transaction.atomic():
                return super().dispatch(request, *args, **kwargs)
        return super().dispatch(request, *args, **kwargs)

    def get_user(self, uidb64: str) -> User | None:
        user = super().get_user(uidb64)
        if user is None:
            return None
        users = User.objects.filter(pk=user.pk, is_active=True)
        if self.request.method == "POST":
            users = users.select_for_update()
        return users.first()
