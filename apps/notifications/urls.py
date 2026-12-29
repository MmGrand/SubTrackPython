from django.urls import path

from apps.notifications import views

app_name = "notifications"

urlpatterns = [
    path("", views.index, name="index"),
    path("preferences/", views.preferences, name="preferences"),
    path("read-all/", views.read_all, name="read-all"),
    path("<uuid:notification_id>/read/", views.read, name="read"),
]
