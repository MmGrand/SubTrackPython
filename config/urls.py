from django.contrib import admin
from django.urls import include, path

from apps.accounts.views import profile
from apps.core import views
from apps.subscriptions import payment_views
from apps.subscriptions import views as subscriptions

urlpatterns = [
    path("imports/", include("apps.imports.urls")),
    path("", views.home, name="home"),
    path("accounts/", include("apps.accounts.urls")),
    path("analytics/", views.analysis, name="analytics"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("calendar/", payment_views.calendar, name="calendar"),
    path("payments/", payment_views.index, name="payments"),
    path(
        "payments/<uuid:subscription_id>/<uuid:occurrence_id>/<str:action>/",
        payment_views.confirm,
        name="payment-action",
    ),
    path("settings/", profile, name="settings"),
    path("notifications/", include("apps.notifications.urls")),
    path("settings/rates/", subscriptions.rates, name="rates"),
    path("subscriptions/", include("apps.subscriptions.urls")),
    path("settings/categories/", subscriptions.categories, name="categories"),
    path("settings/categories/new/", subscriptions.category_form, name="category-new"),
    path(
        "settings/categories/<uuid:category_id>/edit/",
        subscriptions.category_form,
        name="category-edit",
    ),
    path(
        "settings/categories/<uuid:category_id>/archive/",
        subscriptions.archive_category,
        name="category-archive",
    ),
    path("i18n/", include("django.conf.urls.i18n")),
    path("health/live", views.live, name="health-live"),
    path("health/ready", views.ready, name="health-ready"),
    path("admin/", admin.site.urls),
]

handler400 = "apps.core.views.bad_request"
handler403 = "apps.core.views.forbidden"
handler404 = "apps.core.views.not_found"
handler500 = "apps.core.views.server_error"
