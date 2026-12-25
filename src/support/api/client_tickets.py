"""Клиентский API обращений: пользователь OSLA создаёт обращение, переписывается, оценивает
помощь (WP8d, план #63).

Доступ — только ``IsClientMember``; пользователь видит только свои обращения, чужое — 404.
Внутренние поля (исполнитель, контекст, срок, ночная отметка) клиенту не отдаются; операторы
подписываются как служба поддержки, без имён сотрудников. Контекст обращения собирает сервер:
устройство — из ``User-Agent``, роль — из подписанного JWT ASU (значение на момент создания
обращения) или, если её в токене нет, тип членства из копии Core.
"""

from __future__ import annotations

from typing import Any, NoReturn
from uuid import UUID

from asu_s_sdk.utils.rest_framework.auth.authentication import AsuJWTAuthentication
from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import Throttled, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support import tickets
from support.api.company_permissions import CoreNotAnswering
from support.api.permissions import CLIENT_UNAVAILABLE, IsClientMember
from support.api.throttles import ClientTicketThrottle, post_only
from support.asu_gateway import ServiceUnavailable
from support.core.on_demand import find_or_load
from support.core.sync import refresh_company
from support.models import ClientCompany, Ticket, TicketMessage
from support.services.tickets import CLIENT_STATUSES, TicketRuleError, TicketType, client_status

MAX_TEXT = 10_000
MAX_DEVICE = 300
MAX_ROLE = 100
SUPPORT_AUTHOR = "Поддержка OSLA"


class ClientMessageSerializer(serializers.Serializer[TicketMessage]):
    id = serializers.UUIDField()
    at = serializers.DateTimeField(source="created_at")
    mine = serializers.SerializerMethodField()
    author = serializers.SerializerMethodField()
    text = serializers.CharField()

    def get_mine(self, message: TicketMessage) -> bool:
        return message.sender == TicketMessage.Sender.USER

    def get_author(self, message: TicketMessage) -> str:
        return message.user.full_name if message.user is not None else SUPPORT_AUTHOR


class ClientStatusField(serializers.ChoiceField):
    """Статус для пользователя (#225): «ждём специалиста» отдаётся как «в работе»."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(choices=list(CLIENT_STATUSES), **kwargs)

    def to_representation(self, value: Any) -> str:
        return client_status(str(value))


class ClientMergedSerializer(serializers.Serializer[Ticket]):
    """Основное обращение, с которым объединён дубль (#277): то же обращение автора."""

    id = serializers.UUIDField()
    number = serializers.IntegerField()


class ClientTicketSerializer(serializers.Serializer[Ticket]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    subject = serializers.CharField()
    type = serializers.ChoiceField(choices=[t.value for t in TicketType])
    status = ClientStatusField()
    createdAt = serializers.DateTimeField(source="created_at")
    closeReason = serializers.CharField(source="close_reason", allow_null=True)
    rating = serializers.IntegerField(allow_null=True)
    mergedInto = ClientMergedSerializer(
        source="merged_into",
        allow_null=True,
        help_text="Объединено с этим обращением: писать и оценивать — в нём (#277)",
    )
    messages = ClientMessageSerializer(many=True)


class ClientTicketSummarySerializer(serializers.Serializer[Ticket]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    subject = serializers.CharField()
    status = ClientStatusField()
    createdAt = serializers.DateTimeField(source="created_at")
    mergedInto = ClientMergedSerializer(source="merged_into", allow_null=True)


class NewTicketSerializer(serializers.Serializer[Any]):
    subject = serializers.CharField(max_length=200)
    type = serializers.ChoiceField(choices=[t.value for t in TicketType])
    text = serializers.CharField(max_length=MAX_TEXT)


class TextSerializer(serializers.Serializer[Any]):
    text = serializers.CharField(max_length=MAX_TEXT)


class RatingSerializer(serializers.Serializer[Any]):
    value = serializers.IntegerField(min_value=1, max_value=5)


def _own(request: Request) -> QuerySet[Ticket]:
    """Обращения автора в компании из пропуска: другие его компании — по своим пропускам
    (решение Архитектора 20.12.2026, #147)."""
    return Ticket.objects.filter(
        author=request.client_user,  # type: ignore[attr-defined]
        company_id=request.client_membership.company_id,  # type: ignore[attr-defined]
    )


def _respond(ticket_id: UUID, code: int = status.HTTP_200_OK) -> Response:
    ticket = (
        Ticket.objects.select_related("merged_into")
        .prefetch_related("messages__user")
        .get(id=ticket_id)
    )
    return Response(ClientTicketSerializer(ticket).data, status=code)


def _company(company_id: UUID, deadline: float) -> ClientCompany | None:
    """Компания из копии; ещё не скопированная перечитывается из Core (#305)."""
    try:
        return find_or_load(
            "company",
            company_id,
            mark=f"company:{company_id}",
            find=ClientCompany.objects.filter(id=company_id, removed_at__isnull=True).first,
            refresh=refresh_company,
            deadline=deadline,
        )
    except ServiceUnavailable as exc:
        raise CoreNotAnswering(CLIENT_UNAVAILABLE) from exc


def _context(request: Request) -> dict[str, Any]:
    """Контекст из того, что клиент подделать не может: заголовок устройства и подписанный JWT."""
    role = getattr(request.user, "role", None) or request.client_membership.type  # type: ignore[attr-defined]
    return {
        "role": str(role)[:MAX_ROLE],
        "device": request.headers.get("User-Agent", "")[:MAX_DEVICE],
        "events": [],  # действия за 30 минут — после хранилища событий (WP5)
    }


class ClientTicketsView(APIView):
    """GET и POST /api/v1/client/tickets/ — свои обращения и новое обращение."""

    authentication_classes = [AsuJWTAuthentication]
    permission_classes = [IsClientMember]

    def get_throttles(self) -> list[Any]:
        return post_only(self.request, ClientTicketThrottle)

    def throttled(self, request: Request, wait: float | None) -> NoReturn:
        raise Throttled(wait, detail="Слишком много новых обращений за час, попробуйте позже")

    @extend_schema(
        operation_id="client_tickets_list",
        summary="Мои обращения",
        tags=["client"],
        responses=ClientTicketSummarySerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        own = _own(request).select_related("merged_into").order_by("-created_at")
        return Response(ClientTicketSummarySerializer(own, many=True).data)  # type: ignore[arg-type]

    @extend_schema(
        operation_id="client_tickets_create",
        summary="Создать обращение",
        description="Компания — из токена. Контекст (роль, устройство) собирает сервер.",
        tags=["client"],
        request=NewTicketSerializer,
        responses={201: ClientTicketSerializer},
    )
    def post(self, request: Request) -> Response:
        new = NewTicketSerializer(data=request.data)
        new.is_valid(raise_exception=True)
        membership = request.client_membership  # type: ignore[attr-defined]
        company = _company(membership.company_id, request.core_deadline)  # type: ignore[attr-defined]
        if company is None:
            raise ValidationError({"detail": "Компания ещё не загружена в консоль поддержки"})
        ticket = tickets.open_ticket(
            company=company,
            author=request.client_user,  # type: ignore[attr-defined]
            subject=new.validated_data["subject"],
            ticket_type=TicketType(new.validated_data["type"]),
            text=new.validated_data["text"],
            context=_context(request),
        )
        return _respond(ticket.id, status.HTTP_201_CREATED)


class ClientTicketView(APIView):
    """GET /api/v1/client/tickets/{id}/ — своё обращение с перепиской."""

    authentication_classes = [AsuJWTAuthentication]
    permission_classes = [IsClientMember]

    @extend_schema(
        operation_id="client_tickets_retrieve",
        summary="Обращение",
        tags=["client"],
        responses=ClientTicketSerializer,
    )
    def get(self, request: Request, ticket_id: UUID) -> Response:
        return _respond(get_object_or_404(_own(request), id=ticket_id).id)


class ClientReplyView(APIView):
    """POST /api/v1/client/tickets/{id}/reply/ — ответ в своё обращение."""

    authentication_classes = [AsuJWTAuthentication]
    permission_classes = [IsClientMember]

    @extend_schema(
        operation_id="client_tickets_reply",
        summary="Ответить в обращение",
        description="Снимает «Ждёт пользователя», повторно открывает решённое; закрытое — 400. "
        "Объединённое с другим — 400 с номером основного обращения.",
        tags=["client"],
        request=TextSerializer,
        responses=ClientTicketSerializer,
    )
    def post(self, request: Request, ticket_id: UUID) -> Response:
        ticket = get_object_or_404(_own(request), id=ticket_id)
        body = TextSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            tickets.user_reply(ticket.id, request.client_user, body.validated_data["text"])  # type: ignore[attr-defined]
        except TicketRuleError as error:
            raise ValidationError({"detail": str(error)}) from None
        return _respond(ticket.id)


class ClientRatingView(APIView):
    """POST /api/v1/client/tickets/{id}/rating/ — оценка помощи 1–5."""

    authentication_classes = [AsuJWTAuthentication]
    permission_classes = [IsClientMember]

    @extend_schema(
        operation_id="client_tickets_rate",
        summary="Оценить помощь",
        description="Только после «Решено» или «Закрыто»; объединённое с другим — 400.",
        tags=["client"],
        request=RatingSerializer,
        responses=ClientTicketSerializer,
    )
    def post(self, request: Request, ticket_id: UUID) -> Response:
        ticket = get_object_or_404(_own(request), id=ticket_id)
        body = RatingSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            tickets.rate(ticket.id, request.client_user, body.validated_data["value"])  # type: ignore[attr-defined]
        except TicketRuleError as error:
            raise ValidationError({"detail": str(error)}) from None
        return _respond(ticket.id)
