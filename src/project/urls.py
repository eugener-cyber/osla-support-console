"""Корневые маршруты: проверки работоспособности SDK и версионный API."""

from django.urls import include, path

urlpatterns = [
    # /health/ и /ready/ — без токена (ADR-0006).
    path("", include("asu_s_sdk.django.health.urls")),
    path("api/v1/", include(("project.api.v1.urls", "v1"), namespace="v1")),
    path("api/docs/", include("project.api.docs")),
]
