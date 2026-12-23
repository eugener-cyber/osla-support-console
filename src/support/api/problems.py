"""Проблемы продукта (#226, ADR-0020): список, карточка и правка. Привязка обращений — ``TicketProblemView`` в ``support.api.tickets``.

Текст проблемы видят сотрудники всех компаний, поэтому в нём нет данных клиентов. Связанные
обращения в карточке отбираются по области видимости в самом запросе; чужие показываются
только числами обращений и компаний — без номеров, тем и названий.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import Count, Q, QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support import problems, tickets
from support.api.permissions import IsProblemStaff
from support.api.tickets import MAX_TEXT, SectionRefSerializer
from support.audit import acting_as, record
from support.models import AuditAction, Problem, Ticket
from support.notifications.tasks import Kind, notify_after_commit
from support.scope import filter_by_scope, scope_for
from support.services.tickets import ProblemStatus, TicketRuleError, TicketStatus

HINT = "Без названий компаний, имён и контактов: текст видят сотрудники всех компаний"


class ProblemListItemSerializer(serializers.Serializer[Problem]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    title = serializers.CharField()
    status = serializers.ChoiceField(choices=[s.value for s in ProblemStatus])
    section = SectionRefSerializer(allow_null=True)
    devTask = serializers.CharField(source="dev_task")
    authorName = serializers.CharField(source="author.full_name")
    createdAt = serializers.DateTimeField(source="created_at")
    ticketCount = serializers.IntegerField(source="ticket_count")
    companyCount = serializers.IntegerField(source="company_count")


class LinkedTicketSerializer(serializers.Serializer[Ticket]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    subject = serializers.CharField()
    status = serializers.ChoiceField(choices=[s.value for s in TicketStatus])
    companyName = serializers.CharField(source="company.name")


class ProblemSerializer(ProblemListItemSerializer):
    description = serializers.CharField()
    authorId = serializers.UUIDField(source="author_id")
    tickets = LinkedTicketSerializer(many=True, source="visible_tickets")
    hiddenTickets = serializers.IntegerField(
        source="hidden_tickets", help_text="Связанные обращения вне области видимости — числом"
    )
    hiddenCompanies = serializers.IntegerField(source="hidden_companies")


class ProblemCreateSerializer(serializers.Serializer[Any]):
    title = serializers.CharField(max_length=200, help_text=HINT)
    description = serializers.CharField(
        max_length=5000, required=False, default="", allow_blank=True, help_text=HINT
    )
    section = serializers.CharField(max_length=32, required=False, allow_null=True, default=None)
    devTask = serializers.CharField(max_length=100, required=False, default="", allow_blank=True)


class ProblemChangeSerializer(serializers.Serializer[Any]):
    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    section = serializers.CharField(max_length=32, required=False, allow_null=True)
    devTask = serializers.CharField(max_length=100, required=False, allow_blank=True)
    status = serializers.ChoiceField(choices=[s.value for s in ProblemStatus], required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs:
            raise ValidationError("Нечего менять")
        return attrs


# Поиск отдаёт не больше стольких строк, новые сверху (#245).
SEARCH_LIMIT = 20
_NUMBER = re.compile(r"^p?-?\s*(\d{1,9})$", re.IGNORECASE)


class ProblemListQuery(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=[s.value for s in ProblemStatus], required=False)
    section = serializers.CharField(max_length=32, required=False, help_text="none — без раздела")
    search = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        help_text=f"Часть заголовка или номер (P-12, p12, 12); не больше {SEARCH_LIMIT} строк",
    )
    open = serializers.BooleanField(required=False, help_text="true — без закрытых")


def _search(rows: QuerySet[Problem], text: str) -> QuerySet[Problem]:
    """По заголовку без учёта регистра; номер в любой записи — точным совпадением."""
    condition = Q(title__icontains=text)
    number = _NUMBER.match(text)
    if number:
        condition |= Q(number=int(number.group(1)))
    return rows.filter(condition).order_by("-number")[:SEARCH_LIMIT]


def _counted() -> QuerySet[Problem]:
    return Problem.objects.select_related("section", "author").annotate(
        ticket_count=Count("tickets", distinct=True),
        company_count=Count("tickets__company", distinct=True),
    )


def _rule(error: TicketRuleError) -> ValidationError:
    return ValidationError({"detail": str(error)})


def _card(request: Request, problem_id: UUID) -> Problem:
    """Проблема с обращениями, которые видит сотрудник; остальные — только числами."""
    problem = get_object_or_404(_counted(), id=problem_id)
    linked = Ticket.objects.filter(problem=problem)
    visible = filter_by_scope(linked, scope_for(request.user, timezone.now()))
    rows = list(visible.select_related("company").order_by("number"))
    problem.visible_tickets = rows  # type: ignore[attr-defined]
    problem.hidden_tickets = problem.ticket_count - len(rows)  # type: ignore[attr-defined]
    seen = {row.company_id for row in rows}
    problem.hidden_companies = problem.company_count - len(seen)  # type: ignore[attr-defined]
    return problem


def _show(
    request: Request, problem_id: UUID, code: int = status.HTTP_200_OK, viewed: bool = True
) -> Response:
    """Карточка в ответе. После создания и правки просмотр отдельно не пишется: действие уже
    в журнале."""
    problem = _card(request, problem_id)
    if viewed:
        with acting_as(request.user):
            record(
                AuditAction.PROBLEM_VIEWED,
                object_type="support.problem",
                object_id=str(problem.id),
                details={"tickets": len(problem.visible_tickets)},  # type: ignore[attr-defined]
            )
    return Response(ProblemSerializer(problem).data, status=code)


class ProblemsView(APIView):
    """GET и POST /api/v1/problems/ — список проблем и новая проблема."""

    permission_classes = [IsProblemStaff]
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="problems_list",
        summary="Проблемы продукта",
        tags=["problems"],
        parameters=[ProblemListQuery],
        responses=ProblemListItemSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        query = ProblemListQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        rows = _counted()
        if "status" in query.validated_data:
            rows = rows.filter(status=query.validated_data["status"])
        section = query.validated_data.get("section")
        if section == "none":
            rows = rows.filter(section__isnull=True)
        elif section:
            rows = rows.filter(section__code=section)
        if query.validated_data.get("open"):
            rows = rows.exclude(status=ProblemStatus.CLOSED)
        text = query.validated_data.get("search", "").strip()
        if text:
            rows = _search(rows, text)
        return Response(ProblemListItemSerializer(rows, many=True).data)  # type: ignore[arg-type]

    @extend_schema(
        operation_id="problems_create",
        summary="Завести проблему",
        tags=["problems"],
        request=ProblemCreateSerializer,
        responses={201: ProblemSerializer},
    )
    def post(self, request: Request) -> Response:
        body = ProblemCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        try:
            with transaction.atomic(), acting_as(request.user):
                problem = problems.create_problem(
                    request.user,  # type: ignore[arg-type]
                    data["title"], data["description"], data["section"], data["devTask"],
                )  # fmt: skip
        except TicketRuleError as error:
            raise _rule(error) from None
        return _show(request, problem.id, status.HTTP_201_CREATED, viewed=False)


class ProblemView(APIView):
    """GET и PATCH /api/v1/problems/{id}/ — карточка и правка проблемы."""

    permission_classes = [IsProblemStaff]
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="problems_retrieve",
        summary="Карточка проблемы",
        tags=["problems"],
        responses=ProblemSerializer,
    )
    def get(self, request: Request, problem_id: UUID) -> Response:
        return _show(request, problem_id)

    @extend_schema(
        operation_id="problems_update",
        summary="Правка проблемы: текст — автор и руководитель, статус — руководитель",
        tags=["problems"],
        request=ProblemChangeSerializer,
        responses=ProblemSerializer,
    )
    def patch(self, request: Request, problem_id: UUID) -> Response:
        get_object_or_404(Problem, id=problem_id)
        body = ProblemChangeSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            with transaction.atomic(), acting_as(request.user):
                problems.change_problem(
                    problem_id, request.user, body.validated_data  # type: ignore[arg-type]
                )
        except PermissionError as error:
            raise PermissionDenied(str(error)) from None
        except TicketRuleError as error:
            raise _rule(error) from None
        return _show(request, problem_id, viewed=False)


class NotifySerializer(serializers.Serializer[Any]):
    text = serializers.CharField(
        max_length=MAX_TEXT, help_text="Ответ, который получат все затронутые"
    )


class NotifyResultSerializer(serializers.Serializer[Any]):
    notified = serializers.IntegerField(help_text="Сколько обращений получили ответ и решены")
    skipped = serializers.IntegerField(
        help_text="Пропущены: компания удалена или автор заблокирован"
    )


class ProblemNotifyView(APIView):
    """POST /api/v1/problems/{id}/notify/ — «Сообщить всем затронутым»: только руководитель."""

    permission_classes = [IsProblemStaff]
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="problems_notify",
        summary="Сообщить всем затронутым: ответ и «Решено» во все открытые обращения",
        tags=["problems"],
        request=NotifySerializer,
        responses=NotifyResultSerializer,
    )
    def post(self, request: Request, problem_id: UUID) -> Response:
        get_object_or_404(Problem, id=problem_id)
        if getattr(request.user, "role", None) != "lead":
            raise PermissionDenied("Сообщить всем затронутым может руководитель")
        body = NotifySerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            with transaction.atomic(), acting_as(request.user):
                notice = tickets.notify_problem(
                    problem_id, request.user, body.validated_data["text"]  # type: ignore[arg-type]
                )
                companies = dict(
                    Ticket.objects.filter(
                        id__in=[m.ticket_id for m in notice.messages]
                    ).values_list("id", "company_id")
                )
                for message in notice.messages:
                    notify_after_commit(Kind.REPLY, message.id)
                    # Как при штатном ответе и смене статуса: журнал компании видит рассылку.
                    company_id = companies[message.ticket_id]
                    record(
                        AuditAction.TICKET_REPLIED,
                        company_id=company_id,
                        object_type="support.ticket",
                        object_id=str(message.ticket_id),
                        details={"message": str(message.id)},
                    )
                    record(
                        AuditAction.TICKET_CHANGED,
                        company_id=company_id,
                        object_type="support.ticket",
                        object_id=str(message.ticket_id),
                        details={"status": "resolved", "closeReason": tickets.FIXED_REASON},
                    )
                # Сводная запись проблемы: числа, без текста ответа и компаний.
                record(
                    AuditAction.PROBLEM_CHANGED,
                    object_type="support.problem",
                    object_id=str(problem_id),
                    details={
                        "op": "notified",
                        "tickets": len(notice.messages),
                        "skipped": notice.skipped,
                    },
                )
        except TicketRuleError as error:
            raise _rule(error) from None
        return Response({"notified": len(notice.messages), "skipped": notice.skipped})
