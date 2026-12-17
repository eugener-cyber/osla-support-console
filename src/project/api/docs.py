"""Документация API (Scalar из SDK) — только с токеном, как и схема (ADR-0006)."""

from asu_s_sdk.utils.rest_framework.views.scalar import scalar_viewer
from django.http import HttpResponse
from django.urls import path
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request


@extend_schema(exclude=True)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def docs(request: Request) -> HttpResponse:
    response: HttpResponse = scalar_viewer(request._request)
    return response


urlpatterns = [path("", docs, name="docs")]
