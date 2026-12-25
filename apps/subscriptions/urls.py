from django.urls import path

from apps.subscriptions import views

app_name = "subscriptions"

urlpatterns = [
    path("", views.index, name="list"),
    path("new/", views.edit, name="new"),
    path("<uuid:subscription_id>/", views.detail, name="detail"),
    path("<uuid:subscription_id>/edit/", views.edit, name="edit"),
    path("<uuid:subscription_id>/<str:action>/", views.change_status, name="action"),
]
