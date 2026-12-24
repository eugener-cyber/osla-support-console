"""Вкладка «Права» карточки компании (#166): права пользователей компании из Core.

Пользователи — активные членства из копии Core, постранично (по 20, порядок по имени и id).
Права каждого читаются из Core в момент запроса: инженер смотрит их при разборе отказа, и они
должны быть свежими. Все вызовы Core укладываются в общий бюджет времени, меньший таймаута
gunicorn: медленный Core даёт понятный 503, а не обрыв. Роли (C2) и отказы пока не приходят из
ASU — в ответе ``null`` (#61).
"""

from __future__ import annotations

from time import monotonic
from typing import Any
from uuid import UUID

from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.exceptions import APIException
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.asu_gateway import ContractError, ServiceUnavailable
from support.audit import acting_as, record
from support.core.gateway import CoreGateway, CorePermission
from support.models import AuditAction, ClientCompany, CompanyMembership
from support.scope import visible_basis

PAGE_SIZE = 20
# Бюджет на все вызовы Core в одном запросе, с: вдвое меньше GUNICORN_TIMEOUT (30 с), потому что
# таймаут HTTP-клиента ограничивает каждую операцию с сокетом, а не весь вызов. Не поднимать.
BUDGET_SECONDS = 15


class CoreNotAnswering(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Core не ответил: права сейчас недоступны, повторите позже"
    default_code = "core_unavailable"


def _gateway() -> CoreGateway:
    return CoreGateway()


def _int(request: Request, name: str, default: int, low: int, high: int | None) -> int:
    raw = request.query_params.get(name, str(default))
    if not raw.isdigit() or int(raw) < low or (high is not None and int(raw) > high):
        limit = f"от {low} до {high}" if high is not None else f"не меньше {low}"
        raise serializers.ValidationError({name: f"целое число {limit}"})
    return int(raw)


def _grant(permission: CorePermission) -> dict[str, Any]:
    return {
        "module": permission.module,
        "name": permission.name,
        "scope": permission.scope,
        "actions": list(permission.actions),
    }


CompanyPermissionsSchema = inline_serializer(
    "CompanyPermissions",
    {
        "users": inline_serializer(
            "UserPermissions",
            {
                "userId": serializers.UUIDField(),
                "name": serializers.CharField(),
                "roles": serializers.ListField(child=serializers.CharField(), allow_null=True),
                "granted": inline_serializer(
                    "PermissionGrant",
                    {
                        "module": serializers.CharField(),
                        "name": serializers.CharField(),
                        "scope": serializers.CharField(allow_null=True),
                        "actions": serializers.ListField(child=serializers.CharField()),
                    },
                    many=True,
                ),
            },
            many=True,
        ),
        "total": serializers.IntegerField(),
        "nextOffset": serializers.IntegerField(allow_null=True),
        "denials": serializers.ListField(child=serializers.DictField(), allow_null=True),
    },
)


class CompanyPermissionsView(APIView):
    """GET /api/v1/companies/{id}/permissions/?offset=&limit=."""

    @extend_schema(
        operation_id="company_permissions",
        summary="Права пользователей компании",
        description=(
            "Права из Core по активным членствам компании, страница до 20 пользователей. "
            "Чужая или неизвестная компания — 404, Core не ответил вовремя — 503. "
            "`roles` и `denials` — `null`, пока ASU их не отдаёт."
        ),
        tags=["portfolio"],
        parameters=[
            OpenApiParameter("offset", int, description="Сколько пользователей пропустить"),
            OpenApiParameter("limit", int, description="Размер страницы, 1–20, по умолчанию 20"),
        ],
        responses=CompanyPermissionsSchema,
    )
    def get(self, request: Request, company_id: UUID) -> Response:
        basis = visible_basis(request.user, company_id, timezone.now())
        if not ClientCompany.objects.filter(pk=company_id, removed_at=None).exists():
            raise Http404
        offset = _int(request, "offset", 0, 0, None)
        limit = _int(request, "limit", PAGE_SIZE, 1, PAGE_SIZE)
        memberships = CompanyMembership.objects.filter(
            company_id=company_id, removed_at=None
        ).select_related("user")
        total = memberships.count()
        page = list(memberships.order_by("user__full_name", "user_id")[offset : offset + limit])
        with acting_as(request.user):
            record(
                AuditAction.COMPANY_VIEWED,
                company_id=company_id,
                object_type="company_permissions",
                details=basis or None,
            )
        gateway, deadline = _gateway(), monotonic() + BUDGET_SECONDS
        users = []
        try:
            for membership in page:
                granted = gateway.permissions(membership.user_id, company_id, deadline=deadline)
                users.append({
                    "userId": str(membership.user_id), "name": membership.user.full_name,
                    "roles": None,
                    "granted": [_grant(p) for p in granted if p.actions],
                })  # fmt: skip
        except (ServiceUnavailable, ContractError) as exc:
            raise CoreNotAnswering() from exc
        following = offset + len(page)
        return Response({
            "users": users, "total": total,
            "nextOffset": following if following < total else None,
            "denials": None,
        })  # fmt: skip
