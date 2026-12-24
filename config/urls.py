from django.contrib import admin
from django.urls import include, path

from apps.accounts.views import profile
from apps.core import views

urlpatterns = [
    path("", views.home, name="home"),
    path("accounts/", include("apps.accounts.urls")),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("settings/", profile, name="settings"),
    path("i18n/", include("django.conf.urls.i18n")),
    path("health/live", views.live, name="health-live"),
    path("health/ready", views.ready, name="health-ready"),
    path("admin/", admin.site.urls),
]

handler400 = "apps.core.views.bad_request"
handler403 = "apps.core.views.forbidden"
handler404 = "apps.core.views.not_found"
handler500 = "apps.core.views.server_error"
