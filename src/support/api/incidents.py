"""Инциденты SEV (#249, ADR-0021): список, карточка, объявление, правка, отмена и баннер.

Привязка обращений — ``TicketIncidentView`` в ``support.api.tickets``. Тексты инцидента видят
сотрудники всех компаний, ``notice`` — пользователи продукта; данных клиентов в них нет.
Связанные обращения в карточке отбираются по области видимости; чужие — только числами.
Баннер (``active/``) опрашивают все сотрудники раз в минуту: в журнал он не пишет.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import Count, QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support import incidents
from support.api.permissions import IsIncidentManager, IsProblemStaff
from support.api.problems import HINT, LinkedTicketSerializer
from support.api.tickets import ProblemRefSerializer, SectionRefSerializer
from support.audit import acting_as, record
from support.models import AuditAction, Incident, Ticket
from support.scope import filter_by_scope, scope_for
from support.services.tickets import (
    INCIDENT_ENDED,
    SEVERITIES,
    IncidentStatus,
    TicketRuleError,
)

NOTICE_HINT = (
    "Текст плашки для пользователей продукта всех компаний: без названий компаний, имён и "
    "контактов"
)
_EDITABLE = [s.value for s in IncidentStatus if s not in INCIDENT_ENDED]


class IncidentListItemSerializer(serializers.Serializer[Incident]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    severity = serializers.ChoiceField(choices=list(SEVERITIES))
    title = serializers.CharField()
    status = serializers.ChoiceField(choices=[s.value for s in IncidentStatus])
    section = SectionRefSerializer(allow_null=True)
    notice = serializers.CharField()
    problem = ProblemRefSerializer(allow_null=True)
    declaredByName = serializers.CharField(source="declared_by.full_name")
    createdAt = serializers.DateTimeField(source="created_at")
    endedAt = serializers.DateTimeField(source="ended_at", allow_null=True)
    ticketCount = serializers.IntegerField(source="ticket_count")
    companyCount = serializers.IntegerField(source="company_count")


class IncidentUpdateSerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=["update", "resolution", "cancel"])
    text = serializers.CharField()
    authorName = serializers.CharField(source="author.full_name")
    sent = serializers.IntegerField()
    skipped = serializers.IntegerField()
    createdAt = serializers.DateTimeField(source="created_at")


class IncidentSerializer(IncidentListItemSerializer):
    description = serializers.CharField()
    template = serializers.CharField()
    updates = IncidentUpdateSerializer(many=True, source="feed")
    tickets = LinkedTicketSerializer(many=True, source="visible_tickets")
    hiddenTickets = serializers.IntegerField(
        source="hidden_tickets", help_text="Связанные обращения вне области видимости — числом"
    )
    hiddenCompanies = serializers.IntegerField(source="hidden_companies")


class IncidentCreateSerializer(serializers.Serializer[Any]):
    severity = serializers.ChoiceField(choices=list(SEVERITIES))
    title = serializers.CharField(max_length=200, help_text=HINT)
    notice = serializers.CharField(max_length=500, help_text=NOTICE_HINT)
    description = serializers.CharField(
        max_length=5000, required=False, default="", allow_blank=True, help_text=HINT
    )
    template = serializers.CharField(
        max_length=10_000, required=False, default="", allow_blank=True,
        help_text="Шаблон ответа клиенту для операторов",
    )  # fmt: skip
    section = serializers.CharField(
        max_length=32, required=False, allow_null=True, default=None,
        help_text="Код раздела продукта; пусто — общий сбой",
    )  # fmt: skip
    problem = serializers.UUIDField(required=False, allow_null=True, default=None)


class IncidentChangeSerializer(serializers.Serializer[Any]):
    severity = serializers.ChoiceField(choices=list(SEVERITIES), required=False)
    title = serializers.CharField(max_length=200, required=False)
    notice = serializers.CharField(max_length=500, required=False)
    description = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    template = serializers.CharField(max_length=10_000, required=False, allow_blank=True)
    section = serializers.CharField(max_length=32, required=False, allow_null=True)
    problem = serializers.UUIDField(required=False, allow_null=True)
    status = serializers.ChoiceField(
        choices=_EDITABLE, required=False, help_text="Закрыть и отменить — отдельными действиями"
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs:
            raise ValidationError("Нечего менять")
        return attrs


class IncidentListQuery(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=[s.value for s in IncidentStatus], required=False)
    active = serializers.BooleanField(required=False, help_text="true — без завершённых")


class ActiveIncidentSerializer(serializers.Serializer[Incident]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    severity = serializers.IntegerField()
    title = serializers.CharField()


class CancelSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=1000, help_text="Почему инцидент объявлен по ошибке")


def _counted() -> QuerySet[Incident]:
    return Incident.objects.select_related(
        "section", "declared_by", "problem"
    ).annotate(
        ticket_count=Count("tickets", distinct=True),
        company_count=Count("tickets__company", distinct=True),
    )  # fmt: skip


def _active() -> QuerySet[Incident]:
    return Incident.objects.exclude(status__in=[s.value for s in INCIDENT_ENDED])


def _rule(error: TicketRuleError) -> ValidationError:
    return ValidationError({"detail": str(error)})


def show(
    request: Request, incident_id: UUID, code: int = status.HTTP_200_OK, viewed: bool = True
) -> Response:
    """Карточка в ответе. После действия просмотр отдельно не пишется: действие уже в журнале."""
    incident = get_object_or_404(_counted(), id=incident_id)
    linked = Ticket.objects.filter(incident=incident)
    rows = list(
        filter_by_scope(linked, scope_for(request.user, timezone.now()))
        .select_related("company")
        .order_by("number")
    )
    incident.visible_tickets = rows  # type: ignore[attr-defined]
    incident.hidden_tickets = incident.ticket_count - len(rows)  # type: ignore[attr-defined]
    seen = {row.company_id for row in rows}
    incident.hidden_companies = incident.company_count - len(seen)  # type: ignore[attr-defined]
    incident.feed = list(  # type: ignore[attr-defined]
        incident.updates.select_related("author").order_by("created_at", "id")
    )
    if viewed:
        with acting_as(request.user):
            record(
                AuditAction.INCIDENT_VIEWED,
                object_type="support.incident",
                object_id=str(incident.id),
                details={"tickets": len(rows)},
            )
    return Response(IncidentSerializer(incident).data, status=code)


class _ManageOnWrite(BasePermission):
    """Чтение — сотрудникам с обращениями, запись — руководителю и L3."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return IsProblemStaff().has_permission(request, view)
        manager = IsIncidentManager()
        self.message = manager.message
        return manager.has_permission(request, view)


class IncidentsView(APIView):
    """GET и POST /api/v1/incidents/ — список и объявление инцидента."""

    permission_classes = [_ManageOnWrite]
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="incidents_list",
        summary="Инциденты SEV",
        tags=["incidents"],
        parameters=[IncidentListQuery],
        responses=IncidentListItemSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        query = IncidentListQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        rows = _counted()
        if "status" in query.validated_data:
            rows = rows.filter(status=query.validated_data["status"])
        if query.validated_data.get("active"):
            rows = rows.exclude(status__in=[s.value for s in INCIDENT_ENDED])
        rows = rows.order_by("-number")
        return Response(IncidentListItemSerializer(rows, many=True).data)  # type: ignore[arg-type]

    @extend_schema(
        operation_id="incidents_create",
        summary="Объявить инцидент: руководитель и L3",
        tags=["incidents"],
        request=IncidentCreateSerializer,
        responses={201: IncidentSerializer},
    )
    def post(self, request: Request) -> Response:
        body = IncidentCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            with transaction.atomic(), acting_as(request.user):
                incident = incidents.declare_incident(
                    request.user, body.validated_data  # type: ignore[arg-type]
                )
        except TicketRuleError as error:
            raise _rule(error) from None
        return show(request, incident.id, status.HTTP_201_CREATED, viewed=False)


class ActiveIncidentsView(APIView):
    """GET /api/v1/incidents/active/ — баннер у сотрудников. В журнал не пишет: опрос раз в
    минуту, данных клиентов в ответе нет."""

    permission_classes = [IsProblemStaff]

    @extend_schema(
        operation_id="incidents_active",
        summary="Активные инциденты для баннера",
        tags=["incidents"],
        responses=ActiveIncidentSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        rows = _active().order_by("severity", "-number")
        return Response(ActiveIncidentSerializer(rows, many=True).data)  # type: ignore[arg-type]


class IncidentView(APIView):
    """GET и PATCH /api/v1/incidents/{id}/ — карточка и правка."""

    permission_classes = [_ManageOnWrite]
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="incidents_retrieve",
        summary="Карточка инцидента",
        tags=["incidents"],
        responses=IncidentSerializer,
    )
    def get(self, request: Request, incident_id: UUID) -> Response:
        return show(request, incident_id)

    @extend_schema(
        operation_id="incidents_update",
        summary="Правка инцидента: руководитель и L3",
        tags=["incidents"],
        request=IncidentChangeSerializer,
        responses=IncidentSerializer,
    )
    def patch(self, request: Request, incident_id: UUID) -> Response:
        get_object_or_404(Incident, id=incident_id)
        body = IncidentChangeSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            with transaction.atomic(), acting_as(request.user):
                incidents.change_incident(incident_id, body.validated_data)
        except TicketRuleError as error:
            raise _rule(error) from None
        return show(request, incident_id, viewed=False)


class IncidentCancelView(APIView):
    """POST /api/v1/incidents/{id}/cancel/ — отменить ошибочный инцидент без сообщений."""

    permission_classes = [IsIncidentManager]
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="incidents_cancel",
        summary="Отменить инцидент: только без открытых привязанных обращений",
        tags=["incidents"],
        request=CancelSerializer,
        responses=IncidentSerializer,
    )
    def post(self, request: Request, incident_id: UUID) -> Response:
        get_object_or_404(Incident, id=incident_id)
        body = CancelSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            with transaction.atomic(), acting_as(request.user):
                incidents.cancel_incident(
                    incident_id, request.user, body.validated_data["reason"]  # type: ignore[arg-type]
                )
        except TicketRuleError as error:
            raise _rule(error) from None
        return show(request, incident_id, viewed=False)
