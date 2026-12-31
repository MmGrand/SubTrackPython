from collections.abc import Callable
from datetime import UTC, datetime
from math import ceil
from typing import Any
from zoneinfo import ZoneInfo

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone, translation
from django.utils.crypto import salted_hmac

from apps.accounts.models import RateLimitBucket, User


class ProfileMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.path_info in ("/health/live", "/health/ready"):
            return self.get_response(request)
        if isinstance(request.user, User) and hasattr(request.user, "profile"):
            profile = request.user.profile
            with (
                translation.override(profile.locale),
                timezone.override(ZoneInfo(profile.timezone)),
            ):
                request.LANGUAGE_CODE = profile.locale
                response = self.get_response(request)
                # Rendered views and redirects must describe the authenticated language.
                response.headers.setdefault("Content-Language", profile.locale)
                return response
        return self.get_response(request)


WINDOW_SECONDS = 15 * 60
LIMITED_ROUTES = {
    "accounts:signup": ("signup", "email"),
    "accounts:resend": ("resend", "email"),
    "accounts:login": ("login", "username"),
    "admin:login": ("login", "username"),
    "accounts:password_reset": ("password_reset", "email"),
    "accounts:verify": ("verify", None),
    "accounts:password_reset_confirm": ("reset_confirm", None),
}


def consume_attempt(action: str, ip: str, identity: str) -> int:
    now = timezone.now()
    window = int(now.timestamp()) // WINDOW_SECONDS
    expires_at = datetime.fromtimestamp((window + 1) * WINDOW_SECONDS, UTC)
    retry_after = ceil((expires_at - now).total_seconds())
    RateLimitBucket.objects.filter(expires_at__lte=now).delete()
    with transaction.atomic():
        identity_scope = (
            f"owner:{identity}"
            if action.startswith("csv-") or action == "reauth"
            else f"identity:{ip}:{identity}"
        )
        for scope, limit in [(f"ip:{ip}", 30), (identity_scope, 5)]:
            key = salted_hmac(
                "accounts.rate_limit", f"{action}:{window}:{scope}", algorithm="sha256"
            ).hexdigest()
            bucket, _ = RateLimitBucket.objects.select_for_update().get_or_create(
                key=key, defaults={"expires_at": expires_at}
            )
            if bucket.count >= limit:
                return retry_after
            bucket.count += 1
            bucket.save(update_fields=["count"])
    return 0


class AuthRateLimitMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_view(
        self,
        request: HttpRequest,
        view_func: Callable[..., HttpResponse],
        view_args: list[Any],
        view_kwargs: dict[str, Any],
    ) -> HttpResponse | None:
        if request.method != "POST" or request.resolver_match is None:
            return None
        policy = LIMITED_ROUTES.get(request.resolver_match.view_name)
        if policy is None:
            return None
        action, identity_field = policy
        if identity_field is None:
            identity = str(view_kwargs.get("user_id", view_kwargs.get("uidb64", "")))
        else:
            identity = User.objects.normalize_email(request.POST.get(identity_field, ""))
        retry_after = consume_attempt(action, request.META.get("REMOTE_ADDR", "unknown"), identity)
        if retry_after:
            response = render(request, "errors/429.html", status=429)
            response.headers["Retry-After"] = str(retry_after)
            return response
        return None
