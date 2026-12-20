"""Документация API (Scalar из SDK) — только сотрудникам консоли, как и схема (ADR-0006, #148)."""

from asu_s_sdk.utils.rest_framework.views.scalar import scalar_viewer
from django.http import HttpResponse
from django.urls import path
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.request import Request

from support.api.authentication import StaffSessionAuthentication
from support.api.permissions import IsActiveStaff


@extend_schema(exclude=True)
@api_view(["GET"])
@authentication_classes([StaffSessionAuthentication])
@permission_classes([IsActiveStaff])
def docs(request: Request) -> HttpResponse:
    response: HttpResponse = scalar_viewer(request._request)
    return response


urlpatterns = [path("", docs, name="docs")]
