from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy
from django.views.generic import TemplateView

from apps.accounts import views
from apps.accounts.forms import ResetForm

app_name = "accounts"

urlpatterns = [
    path("export/", views.export_data, name="export"),
    path("delete/", views.delete_account, name="delete"),
    path("signup/", views.signup, name="signup"),
    path(
        "verification-sent/",
        TemplateView.as_view(template_name="accounts/verification_sent.html"),
        name="verification_sent",
    ),
    path("resend/", views.resend, name="resend"),
    path("verify/<uuid:user_id>/<str:token>/", views.verify, name="verify"),
    path("login/", auth_views.LoginView.as_view(redirect_authenticated_user=True), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "password-reset/",
        auth_views.PasswordResetView.as_view(
            form_class=ResetForm, success_url=reverse_lazy("accounts:password_reset_done")
        ),
        name="password_reset",
    ),
    path(
        "password-reset/sent/",
        auth_views.PasswordResetDoneView.as_view(),
        name="password_reset_done",
    ),
    path(
        "reset/<str:uidb64>/<str:token>/",
        views.LockedPasswordResetConfirmView.as_view(
            success_url=reverse_lazy("accounts:password_reset_complete")
        ),
        name="password_reset_confirm",
    ),
    path(
        "reset/complete/",
        auth_views.PasswordResetCompleteView.as_view(),
        name="password_reset_complete",
    ),
]
