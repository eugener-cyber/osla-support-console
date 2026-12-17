"""Документация API (Scalar из SDK) — с сессией консоли или JWT ASU, как и схема (ADR-0006)."""

from asu_s_sdk.utils.rest_framework.auth.authentication import AsuJWTAuthentication
from asu_s_sdk.utils.rest_framework.views.scalar import scalar_viewer
from django.http import HttpResponse
from django.urls import path
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request

from support.api.authentication import StaffSessionAuthentication


@extend_schema(exclude=True)
@api_view(["GET"])
@authentication_classes([StaffSessionAuthentication, AsuJWTAuthentication])
@permission_classes([IsAuthenticated])
def docs(request: Request) -> HttpResponse:
    response: HttpResponse = scalar_viewer(request._request)
    return response


urlpatterns = [path("", docs, name="docs")]
