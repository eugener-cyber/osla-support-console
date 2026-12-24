"""Правила «тип обращения → очередь»: просмотр и изменение (#285, ADR-0025).

Правила — в ``support.routing_rules``; здесь формат запросов и ответов. Изменение пишет в журнал
модель (``ticket_routing_changed``). Просмотр не журналируется: это настройка, а не данные
клиентов.
"""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.api.permissions import CanChangeTicketRouting
from support.models import StaffMember
from support.routing_rules import change_routes, current_rules
from support.services.routing import RoutingError, TicketQueue
from support.services.tickets import TicketType
from support.work_hours import NotAllowedError


class RouteSerializer(serializers.Serializer[dict[str, Any]]):
    type = serializers.ChoiceField(choices=[t.value for t in TicketType])
    queue = serializers.ChoiceField(choices=[q.value for q in TicketQueue])


class RoutesSerializer(serializers.Serializer[dict[str, Any]]):
    routes = RouteSerializer(many=True)


TicketRoutingSchema = inline_serializer(
    "TicketRouting",
    {
        "routes": RouteSerializer(many=True),
        "source": serializers.ChoiceField(choices=["default", "console"]),
        "changedAt": serializers.DateTimeField(allow_null=True),
        "changedBy": inline_serializer(
            "TicketRoutingAuthor",
            {"id": serializers.UUIDField(), "fullName": serializers.CharField()},
            allow_null=True,
        ),
    },
)


def _body() -> dict[str, Any]:
    rules = current_rules()
    last = rules.last
    return {
        "routes": [{"type": t.value, "queue": rules.routes[t].value} for t in TicketType],
        "source": "console" if last else "default",
        "changedAt": last.changed_at if last else None,
        "changedBy": (
            {"id": str(last.changed_by.pk), "fullName": last.changed_by.full_name} if last else None
        ),
    }


class TicketRoutingView(APIView):
    """GET/PUT /api/v1/ticket-routing/ — руководитель и администратор."""

    permission_classes = [CanChangeTicketRouting]

    @extend_schema(
        operation_id="ticket_routing_get",
        summary="Правила очередей обращений",
        description=(
            "Руководитель и администратор. Какой очереди достаётся обращение каждого типа и кто "
            "менял правила последним. Пока правила не меняли, действуют правила по умолчанию "
            "(source=default)."
        ),
        tags=["admin"],
        responses=TicketRoutingSchema,
    )
    def get(self, request: Request) -> Response:
        return Response(_body())

    @extend_schema(
        operation_id="ticket_routing_change",
        summary="Изменить правила очередей обращений",
        description=(
            "Руководитель и администратор. Очередь для каждого из пяти типов. Новые правила "
            "действуют на обращения, созданные после изменения; очередь прежних не меняется. "
            "Очередь без роли исполнителей не принимается. Те же правила — ответ без новой записи."
        ),
        tags=["admin"],
        request=RoutesSerializer,
        responses={
            200: TicketRoutingSchema,
            400: OpenApiResponse(description="Неполные или неверные правила"),
            403: OpenApiResponse(description="Не руководитель и не администратор"),
        },
    )
    def put(self, request: Request) -> Response:
        body = RoutesSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        pairs = body.validated_data["routes"]
        routes = {pair["type"]: pair["queue"] for pair in pairs}
        if len(routes) != len(pairs):
            raise ValidationError({"detail": "Каждый тип обращения указывается один раз"})
        assert isinstance(request.user, StaffMember)  # CanChangeTicketRouting
        try:
            change_routes(request.user, routes)
        except RoutingError as error:
            raise ValidationError({"detail": str(error)}) from None
        except NotAllowedError as error:
            raise PermissionDenied(str(error)) from None
        return Response(_body())
