from django.urls import path

from . import candidate_views, views

app_name = "imports"
urlpatterns = [
    path("", views.index, name="index"),
    path("candidates/", candidate_views.index, name="candidates"),
    path("candidates/<uuid:pk>/", candidate_views.detail, name="candidate"),
    path("candidates/<uuid:pk>/new/", candidate_views.create, name="create"),
    path("candidates/<uuid:pk>/link/", candidate_views.link, name="link"),
    path("candidates/<uuid:pk>/reject/", candidate_views.reject, name="reject"),
    path("headers/", views.columns, name="headers"),
    path("preview/", views.columns, name="preview"),
    path("<uuid:pk>/", views.detail, name="detail"),
    path("<uuid:pk>/choices/", views.choices, name="choices"),
    path("<uuid:pk>/confirm/", views.confirm, name="confirm"),
    path("<uuid:pk>/delete/", views.delete, name="delete"),
]
