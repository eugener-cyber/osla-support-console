"""Staff API обращений: очередь, карточка, ответ, смена статуса и типа (WP8c, план #63).

Видимость — по области сотрудника (ADR-0002): чужое обращение — 404, как несуществующее. Каждое
чтение и изменение пишется в журнал доступа; текст сообщений в журнал не попадает. Ответы
повторяют модель фронта (``frontend/src/entities/ticket/model.ts``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support import tickets
from support.audit import acting_as, record
from support.models import AuditAction, Ticket, TicketMessage
from support.notifications.tasks import Kind, notify_after_commit
from support.queue import hide_old_final, queue_order
from support.scope import ensure_visible, filter_by_scope, scope_for
from support.services.tickets import (
    CLOSE_REASONS,
    FINAL_STATUSES,
    QueueEntry,
    TicketRuleError,
    TicketStatus,
    TicketType,
    queue_key,
)

MAX_TEXT = 10_000
SYSTEM_AUTHOR = "OSLA"


class FirstResponseSerializer(serializers.Serializer[Any]):
    """Норматив первого ответа: running, overdue, met; unknown — срок не рассчитан."""

    state = serializers.ChoiceField(choices=["running", "overdue", "met", "unknown"])
    dueAt = serializers.DateTimeField(allow_null=True)
    respondedAt = serializers.DateTimeField(allow_null=True)


def first_response(ticket: Ticket, now: datetime) -> dict[str, Any]:
    due, responded = ticket.first_response_due_at, ticket.first_responded_at
    if responded is not None:
        state = "met"
    elif due is None:
        state = "unknown"
    else:
        state = "overdue" if due <= now else "running"
    return {"state": state, "dueAt": due, "respondedAt": responded}


class QueueItemSerializer(serializers.Serializer[Ticket]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    subject = serializers.CharField()
    status = serializers.ChoiceField(choices=[s.value for s in TicketStatus])
    type = serializers.ChoiceField(choices=[t.value for t in TicketType])
    blocking = serializers.BooleanField()
    createdAt = serializers.DateTimeField(source="created_at")
    companyId = serializers.UUIDField(source="company_id")
    companyName = serializers.CharField(source="company.name")
    authorName = serializers.CharField(source="author.full_name")
    assigneeId = serializers.UUIDField(source="assignee_id", allow_null=True)
    arrivedAfterHours = serializers.BooleanField(source="arrived_after_hours")
    firstResponse = serializers.SerializerMethodField()

    @extend_schema_field(FirstResponseSerializer)
    def get_firstResponse(self, ticket: Ticket) -> dict[str, Any]:
        return first_response(ticket, self.context["now"])


class MessageSerializer(serializers.Serializer[TicketMessage]):
    id = serializers.UUIDField()
    at = serializers.DateTimeField(source="created_at")
    sender = serializers.ChoiceField(choices=TicketMessage.Sender.values, source="sender")
    author = serializers.SerializerMethodField()
    text = serializers.CharField()

    def get_fields(self) -> dict[str, serializers.Field[Any, Any, Any, Any]]:
        fields = dict(super().get_fields())
        fields["from"] = fields.pop("sender")  # «from» — ключевое слово Python
        return fields

    def get_author(self, message: TicketMessage) -> str:
        if message.user is not None:
            return message.user.full_name
        if message.staff is not None:
            return message.staff.full_name
        return SYSTEM_AUTHOR


class ContextSerializer(serializers.Serializer[Any]):
    role = serializers.CharField()
    device = serializers.CharField()
    events = serializers.ListField(child=serializers.DictField())


class TicketSerializer(QueueItemSerializer):
    authorId = serializers.UUIDField(source="author_id")
    ticket_context = serializers.SerializerMethodField(method_name="get_ticket_context")
    messages = MessageSerializer(many=True)
    rating = serializers.IntegerField(allow_null=True)
    closeReason = serializers.CharField(source="close_reason", allow_null=True)

    def get_fields(self) -> dict[str, serializers.Field[Any, Any, Any, Any]]:
        fields = dict(super().get_fields())
        fields["context"] = fields.pop("ticket_context")  # «context» — атрибут сериализатора
        return fields

    @extend_schema_field(ContextSerializer)
    def get_ticket_context(self, ticket: Ticket) -> dict[str, Any]:
        stored = ticket.context or {}
        return {
            "role": stored.get("role", ""),
            "device": stored.get("device", ""),
            "events": stored.get("events", []),
        }


class QueueQuery(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=[s.value for s in TicketStatus], required=False)
    assignee = serializers.ChoiceField(
        choices=["none"], required=False, help_text="none — только без исполнителя"
    )


class TicketUpdateSerializer(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=[s.value for s in TicketStatus], required=False)
    type = serializers.ChoiceField(choices=[t.value for t in TicketType], required=False)
    closeReason = serializers.ChoiceField(choices=list(CLOSE_REASONS), required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs.keys() & {"status", "type"}:
            raise ValidationError("Укажите статус или тип")
        if "closeReason" in attrs and "status" not in attrs:
            raise ValidationError({"closeReason": "Причина указывается вместе со статусом"})
        return attrs


class ReplySerializer(serializers.Serializer[Any]):
    # trim_whitespace (по умолчанию) отсекает текст из одних пробелов: он станет пустым.
    text = serializers.CharField(max_length=MAX_TEXT)


def _rule(error: TicketRuleError) -> ValidationError:
    return ValidationError({"detail": str(error)})


def _visible_ticket(request: Request, ticket_id: UUID) -> Ticket:
    ticket = get_object_or_404(Ticket.objects.select_related("company", "author"), id=ticket_id)
    ensure_visible(scope_for(request.user, timezone.now()), ticket.company_id)
    return ticket


def _detail(ticket_id: UUID) -> Ticket:
    return (
        Ticket.objects.select_related("company", "author")
        .prefetch_related("messages__user", "messages__staff")
        .get(id=ticket_id)
    )


def _respond(ticket_id: UUID) -> Response:
    return Response(TicketSerializer(_detail(ticket_id), context={"now": timezone.now()}).data)


class QueuePageSerializer(serializers.Serializer[Any]):
    count = serializers.IntegerField(help_text="Всего по фильтру")
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = QueueItemSerializer(many=True)


class QueuePagination(LimitOffsetPagination):
    default_limit = 50
    max_limit = 200


class TicketQueueView(APIView):
    """GET /api/v1/tickets/ — обращения видимых компаний в порядке очереди."""

    @extend_schema(
        operation_id="tickets_queue",
        summary="Очередь обращений",
        description=(
            "Ночные без первого ответа первыми, затем просроченные, затем по сроку. "
            "Только компании из области сотрудника. Без фильтра статуса решённые и закрытые — "
            "только за последние QUEUE_FINAL_DAYS дней. По страницам: limit/offset."
        ),
        tags=["tickets"],
        parameters=[
            OpenApiParameter("status", str, enum=[s.value for s in TicketStatus]),
            OpenApiParameter("assignee", str, enum=["none"]),
            OpenApiParameter("limit", int, description="По умолчанию 50, не больше 200"),
            OpenApiParameter("offset", int),
        ],
        responses=QueuePageSerializer,
    )
    def get(self, request: Request) -> Response:
        query = QueueQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        now = timezone.now()
        items = filter_by_scope(
            Ticket.objects.select_related("company", "author"), scope_for(request.user, now)
        )
        if "status" in query.validated_data:
            items = items.filter(status=query.validated_data["status"])
        else:
            items = hide_old_final(items, now)
        if query.validated_data.get("assignee") == "none":
            items = items.filter(assignee__isnull=True)
        paginator = QueuePagination()
        page = paginator.paginate_queryset(queue_order(items, now), request, view=self)
        with acting_as(request.user):
            record(
                AuditAction.TICKET_QUEUE_VIEWED,
                details={
                    "filters": dict(query.validated_data), "count": paginator.count,
                    "limit": paginator.limit, "offset": paginator.offset,
                },
            )  # fmt: skip
        data = QueueItemSerializer(page, many=True, context={"now": now}).data  # type: ignore[arg-type]
        return paginator.get_paginated_response(data)


class TicketDetailView(APIView):
    """GET и PATCH /api/v1/tickets/{id}/ — карточка, смена статуса и типа."""

    @extend_schema(
        operation_id="tickets_retrieve",
        summary="Обращение",
        tags=["tickets"],
        responses=TicketSerializer,
    )
    def get(self, request: Request, ticket_id: UUID) -> Response:
        ticket = _visible_ticket(request, ticket_id)
        with acting_as(request.user):
            record(
                AuditAction.TICKET_VIEWED,
                company_id=ticket.company_id,
                object_type="support.ticket",
                object_id=str(ticket.id),
            )
        return _respond(ticket.id)

    @extend_schema(
        operation_id="tickets_update",
        summary="Сменить статус или тип",
        description="В «Решено» и «Закрыто» — с причиной из списка. Тип до первого ответа "
        "пересчитывает срок.",
        tags=["tickets"],
        request=TicketUpdateSerializer,
        responses=TicketSerializer,
    )
    def patch(self, request: Request, ticket_id: UUID) -> Response:
        ticket = _visible_ticket(request, ticket_id)
        update = TicketUpdateSerializer(data=request.data)
        update.is_valid(raise_exception=True)
        data = update.validated_data
        try:
            with transaction.atomic(), acting_as(request.user):
                if "type" in data:
                    tickets.change_type(ticket.id, TicketType(data["type"]), tickets.due_for())
                if "status" in data:
                    tickets.change_status(
                        ticket.id, TicketStatus(data["status"]), data.get("closeReason")
                    )
                record(
                    AuditAction.TICKET_CHANGED,
                    company_id=ticket.company_id,
                    object_type="support.ticket",
                    object_id=str(ticket.id),
                    details={k: v for k, v in data.items()},
                )
        except TicketRuleError as error:
            raise _rule(error) from None
        return _respond(ticket.id)


class TicketReplyView(APIView):
    """POST /api/v1/tickets/{id}/reply/ — ответ оператора."""

    @extend_schema(
        operation_id="tickets_reply",
        summary="Ответить пользователю",
        tags=["tickets"],
        request=ReplySerializer,
        responses=TicketSerializer,
    )
    def post(self, request: Request, ticket_id: UUID) -> Response:
        ticket = _visible_ticket(request, ticket_id)
        reply = ReplySerializer(data=request.data)
        reply.is_valid(raise_exception=True)
        try:
            with transaction.atomic(), acting_as(request.user):
                message = tickets.operator_reply(
                    ticket.id, request.user, reply.validated_data["text"]  # type: ignore[arg-type]
                )
                notify_after_commit(Kind.REPLY, message.id)
                record(
                    AuditAction.TICKET_REPLIED,
                    company_id=ticket.company_id,
                    object_type="support.ticket",
                    object_id=str(ticket.id),
                    details={"message": str(message.id)},
                )
        except TicketRuleError as error:
            raise _rule(error) from None
        return _respond(ticket.id)
