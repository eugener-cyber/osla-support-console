"""Версия API v1: схема OpenAPI. Маршруты доменного приложения добавляются здесь."""

from django.urls import path
from drf_spectacular.views import SpectacularAPIView

from support.api.audit import AuditEntriesView

urlpatterns = [
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("audit/entries/", AuditEntriesView.as_view(), name="audit-entries"),
]
