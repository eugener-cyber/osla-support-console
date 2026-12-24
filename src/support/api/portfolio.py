"""Портфель компаний и карточка компании (WP7, ADR-0012).

Повторяет вызовы фронта ``getPortfolio`` и ``getCompany``. Компании — только из области
видимости сотрудника; чужая карточка — 404. Каждый просмотр — в журнал доступа.

На пилоте:
- сигналы «попытка не удалась» и «нет прав» ждут разбора «где остановился» (WP6b): их входы
  ``false``, сигнал бывает «застрял», «в норме» или «нет данных»;
- приглашений нет, пока Core их не отдаёт (#61): ``invite`` — ``none``;
- активность по модулям ждёт AN1: ``activity`` пустой;
- без пагинации (#68).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID

from django.db.models import Count, Max, Q, QuerySet
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support.audit import acting_as, record
from support.funnel.signals import assess
from support.funnel.stages import stage_dates_for
from support.models import (
    Application,
    AuditAction,
    ClientCompany,
    CompanyMembership,
    CompanyUserActivity,
    ContactEntry,
    ProductEvent,
    Ticket,
    TicketMessage,
)
from support.scope import application_filter, scope_for, substituting_companies, visible_basis
from support.services.events import EventType, StepStatus
from support.services.funnel import CompanySignal, Signal, Stage, portfolio_sort_key
from support.services.tickets import TicketStatus, TicketType

# Окно actions7d: завершённые шаги сценариев за последние 7×24 ч по времени события.
# Шаги пользователей, удалённых из компании, считаются: работа в компании была сделана.
ACTIONS_WINDOW: Final = timedelta(days=7)
CLOSED: Final = (TicketStatus.RESOLVED, TicketStatus.CLOSED)
STAGE_LABELS: Final = (
    "Заявка подана", "Организация проверена", "Пространство готово", "Администратор вошёл",
    "Первая ценность", "Приглашения отправлены", "Команда подключена", "Активирована",
    "Регулярная работа",
)  # fmt: skip


def hint(found: CompanySignal) -> str:
    """Подсказка к сигналу в строке портфеля."""
    if found.position is None or found.stuck is None:
        return "Нет дат этапов"
    label = STAGE_LABELS[found.position.stage]
    if found.stuck.threshold is None:
        return f"{label}: у этапа нет порога"
    if found.stuck.due_at is None:
        return f"{label}: порог не рассчитан"
    if found.signal is Signal.STUCK:
        return f"{label}: дольше порога"
    return f"{label}: в пределах порога"


def threshold(found: CompanySignal) -> dict[str, Any]:
    """Порог текущего этапа в форме ``StageThreshold`` фронта."""
    stuck = found.stuck
    if stuck is None or stuck.threshold is None:
        return {"kind": "none"}
    if stuck.due_at is None:
        return {"kind": "not_calculated"}
    return {"kind": "due", "dueAt": stuck.due_at, "isStuck": stuck.is_stuck}


def _counts(ids: list[UUID], now: datetime) -> dict[str, dict[UUID, Any]]:
    """Агрегаты портфеля по всем компаниям сразу: по одному запросу на каждый."""
    actions = (
        ProductEvent.objects.filter(
            company_id__in=ids,
            type=EventType.SCENARIO_STEP,
            occurred_at__gt=now - ACTIONS_WINDOW,
            data__status=StepStatus.COMPLETED,
        )
        .values_list("company_id")
        .annotate(n=Count("event_id"))
    )
    tickets = (
        Ticket.objects.filter(company_id__in=ids)
        .exclude(status__in=CLOSED)
        .values_list("company_id")
        .annotate(n=Count("id"), blocked=Count("id", filter=Q(type=TicketType.BLOCKING)))
    )
    # Контакт — связь с клиентом (решение Архитектора 18.12.2026): записи контактов, кроме
    # внутренних заметок, и ответы оператора в обращениях.
    contacts = (
        ContactEntry.objects.filter(company_id__in=ids)
        .exclude(channel=ContactEntry.Channel.NOTE)
        .values_list("company_id")
        .annotate(last=Max("created_at"))
    )
    replies = (
        TicketMessage.objects.filter(
            ticket__company_id__in=ids, sender=TicketMessage.Sender.OPERATOR
        )
        .values_list("ticket__company_id")
        .annotate(last=Max("created_at"))
    )
    last_contact: dict[UUID, datetime] = {}
    for company_id, moment in [*contacts, *replies]:
        last_contact[company_id] = max(moment, last_contact.get(company_id, moment))
    return {
        "actions": dict(actions),
        "tickets": {company_id: (n, blocking > 0) for company_id, n, blocking in tickets},
        "contacts": last_contact,
    }


def _visible(request: Request, now: datetime) -> QuerySet[ClientCompany]:
    scope = scope_for(request.user, now)
    companies = ClientCompany.objects.filter(removed_at=None)
    return companies.filter(pk__in=scope) if isinstance(scope, frozenset) else companies


def _rows(companies: Iterable[ClientCompany], now: datetime) -> list[dict[str, Any]]:
    found = list(companies)
    dates = stage_dates_for(found)
    counts = _counts([c.pk for c in found], now)
    rows = []
    for company in found:
        assessment = assess(dates[company.pk], now)
        position = assessment.position
        tickets, blocking = counts["tickets"].get(company.pk, (0, False))
        rows.append({
            "id": str(company.pk), "name": company.name, "inn": company.inn or "",
            "stage": int(position.stage) if position else None,
            "daysOnStage": position.time_on_stage.days if position else None,
            "signal": assessment.signal, "signalHint": hint(assessment),
            "actions7d": counts["actions"].get(company.pk, 0),
            "openTickets": tickets, "hasBlockingTicket": blocking,
            "lastContact": counts["contacts"].get(company.pk),
            "_dates": dates[company.pk], "_assessment": assessment,
            "_sort": portfolio_sort_key(
                assessment.signal, blocking, position.time_on_stage if position else None
            ),
        })  # fmt: skip
    return rows


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in row.items() if not key.startswith("_")}


def company_row(company: ClientCompany, now: datetime) -> dict[str, Any]:
    """Строка портфеля одной компании без проверки видимости — для сводки в сделке (#193)."""
    return _public(_rows([company], now)[0])


class PortfolioRowSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    inn = serializers.CharField(help_text="Пустая строка — ИНН неизвестен")
    stage = serializers.IntegerField(allow_null=True, help_text="0–8; null — нет дат этапов")
    daysOnStage = serializers.IntegerField(allow_null=True)
    signal = serializers.ChoiceField(choices=[s.value for s in Signal], allow_null=True)
    signalHint = serializers.CharField()
    actions7d = serializers.IntegerField(
        help_text="Завершённые шаги сценариев за последние 7×24 ч, включая удалённых участников"
    )
    openTickets = serializers.IntegerField()
    hasBlockingTicket = serializers.BooleanField()
    lastContact = serializers.DateTimeField(allow_null=True)
    onSubstitution = serializers.BooleanField(
        help_text="Компания видна, потому что вы замещаете её аккаунт-менеджера"
    )


class CompanyOptionSerializer(serializers.Serializer[ClientCompany]):
    id = serializers.UUIDField()
    name = serializers.CharField()


class CompanyOptionsView(APIView):
    """GET /api/v1/companies/ — видимые компании для списков отбора (#184).

    Только id и название в пределах ``scope_for``. В журнал не пишется (ADR-0003): персональных
    данных тут нет, а очередь показывает те же названия в каждой строке. Появятся поля сверх
    id и названия — вернуть запись.
    """

    @extend_schema(
        operation_id="companies_options",
        summary="Компании для отбора",
        tags=["portfolio"],
        responses=CompanyOptionSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        companies = _visible(request, timezone.now()).order_by("name", "id")
        return Response(CompanyOptionSerializer(companies, many=True).data)  # type: ignore[arg-type]


class PortfolioView(APIView):
    """Видимые сотруднику компании с этапом, сигналом и обращениями."""

    @extend_schema(
        operation_id="portfolio",
        summary="Портфель компаний",
        tags=["portfolio"],
        parameters=[
            OpenApiParameter("signal", str, enum=[s.value for s in Signal], required=False),
            OpenApiParameter("stage", int, required=False, description="0–8"),
            OpenApiParameter("query", str, required=False, description="Название или ИНН"),
        ],
        responses=PortfolioRowSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        now = timezone.now()
        signal, stage, query = self._filters(request)
        companies = _visible(request, now)
        if query:
            companies = companies.filter(Q(name__icontains=query) | Q(inn__icontains=query))
        rows = [
            row for row in _rows(companies, now)
            if (signal is None or row["signal"] == signal)
            and (stage is None or row["stage"] == stage)
        ]  # fmt: skip
        rows.sort(key=lambda row: (row["_sort"], row["name"]))
        substituting = substituting_companies(request.user, now)
        for row in rows:
            row["onSubstitution"] = UUID(row["id"]) in substituting
        with acting_as(request.user):
            record(
                AuditAction.PORTFOLIO_VIEWED,
                # Текст поиска — это ФИО или ИНН ИП: в журнал только длина (#147).
                details={
                    "signal": signal,
                    "stage": stage,
                    "query_length": len(query) if query else None,
                },
            )
        return Response([_public(row) for row in rows])

    @staticmethod
    def _filters(request: Request) -> tuple[str | None, int | None, str]:
        params = request.query_params
        signal = params.get("signal") or None
        if signal is not None and signal not in Signal:
            raise ValidationError({"signal": "Неизвестный сигнал"})
        raw = params.get("stage")
        if raw is not None and (not raw.isdigit() or int(raw) >= len(Stage)):
            raise ValidationError({"stage": "Этап — число от 0 до 8"})
        return signal, None if raw is None else int(raw), params.get("query", "").strip()


CompanyCardSchema = inline_serializer(
    "CompanyCard",
    {
        "stageDates": serializers.ListField(child=serializers.DateTimeField(allow_null=True)),
        "threshold": serializers.DictField(),
        "users": serializers.ListField(child=serializers.DictField()),
        "activity": serializers.ListField(child=serializers.DictField()),
        "applications": serializers.ListField(
            child=serializers.DictField(),
            help_text="Связанные заявки, видимые сотруднику: id, number",
        ),
    },
)


class CompanyCardView(APIView):
    """Карточка компании: строка портфеля, даты этапов, порог и пользователи."""

    @extend_schema(
        operation_id="company_card",
        summary="Карточка компании",
        description="Строка портфеля и поля карточки. Чужая или неизвестная компания — 404.",
        tags=["portfolio"],
        responses=CompanyCardSchema,
    )
    def get(self, request: Request, company_id: UUID) -> Response:
        now = timezone.now()
        basis = visible_basis(request.user, company_id, now)
        company = ClientCompany.objects.filter(pk=company_id, removed_at=None).first()
        if company is None:
            raise Http404
        row = _rows([company], now)[0]
        with acting_as(request.user):
            record(
                AuditAction.COMPANY_VIEWED,
                company_id=company_id,
                object_type="company_card",
                details=basis or None,
            )
        return Response({
            **_public(row),
            "stageDates": [row["_dates"].get(stage) for stage in Stage],
            "threshold": threshold(row["_assessment"]),
            "users": _users(company_id),
            "activity": [],
            "applications": _applications(request, company_id, now),
        })  # fmt: skip


def _applications(request: Request, company_id: UUID, now: datetime) -> list[dict[str, Any]]:
    """Заявки, связанные с компанией: только видимые сотруднику (ADR-0015); инженеру — нет."""
    rule = application_filter(request.user, now)
    if rule is None:
        return []
    rows = Application.objects.filter(rule, company_id=company_id).order_by("received_at")
    return [{"id": str(pk), "number": number} for pk, number in rows.values_list("pk", "number")]


def _users(company_id: UUID) -> list[dict[str, Any]]:
    memberships = (
        CompanyMembership.objects.filter(company_id=company_id, removed_at=None)
        .select_related("user")
        .order_by("user__full_name")
    )
    logins = {a.user_id: a for a in CompanyUserActivity.objects.filter(company_id=company_id)}
    users = []
    for membership in memberships:
        activity = logins.get(membership.user_id)
        users.append({
            "id": str(membership.user_id), "name": membership.user.full_name,
            "role": membership.get_type_display(), "invite": "none",
            "lastLoginAt": activity.last_login_at if activity else None,
            "platform": (activity.last_platform or None) if activity else None,
            "progress": None,
        })  # fmt: skip
    return users
