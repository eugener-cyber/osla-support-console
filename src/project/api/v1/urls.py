"""Версия API v1: схема OpenAPI. Маршруты доменного приложения добавляются здесь."""

from django.urls import path
from drf_spectacular.views import SpectacularAPIView

urlpatterns = [
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
]
