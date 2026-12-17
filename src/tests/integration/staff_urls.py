"""Тестовый эндпоинт без явных классов доступа: проверяет запрет по умолчанию и 404 (ADR-0002)."""

from uuid import UUID

from django.urls import include, path
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from support.scope import ensure_visible, scope_for


@api_view(["GET"])
def company(request: Request, company_id: UUID) -> Response:
    ensure_visible(scope_for(request.user, timezone.now()), company_id)
    return Response({"id": str(company_id)})


urlpatterns = [
    path("", include("project.urls")),
    path("companies/<uuid:company_id>/", company),
]
