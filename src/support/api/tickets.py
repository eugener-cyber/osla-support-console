"""Staff API обращений: очередь, карточка, ответ, смена статуса и типа (WP8c, план #63).

Видимость — по области сотрудника (ADR-0002): чужое обращение — 404, как несуществующее. Каждое
чтение и изменение пишется в журнал доступа; текст сообщений в журнал не попадает. Ответы
повторяют модель фронта (``frontend/src/entities/ticket/model.ts``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID, uuid4

from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from support import reassign, tickets
from support.api.kb import KbListItemSerializer
from support.api.permissions import IsLead, IsProblemStaff, IsTicketLead, IsTicketStaff
from support.audit import acting_as, record
from support.catalog.calendar import StoredCalendar
from support.funnel.signals import assess
from support.funnel.stages import stage_dates_for
from support.kb_suggest import suggest
from support.models import (
    AuditAction,
    ClientCompany,
    Incident,
    Problem,
    StaffMember,
    Ticket,
    TicketEvent,
    TicketMessage,
)
from support.notifications.tasks import Kind, notify_after_commit
from support.queue import hide_old_final, overdue, own_topics, queue_order, unanswered
from support.scope import ensure_visible, filter_by_scope, scope_for, ticket_ids_for, visible_basis
from support.services.routing import TicketQueue
from support.services.tickets import (
    ASSIGNEE_NOTE_MAX,
    CLOSE_REASONS,
    FINAL_STATUSES,
    TRANSFER_NOTE_MAX,
    WAITING_NOTE_MAX,
    QueueEntry,
    TicketRuleError,
    TicketStatus,
    TicketType,
    check_status_fields,
    is_link_note,
    norm_progress,
    queue_key,
)
from support.services.visibility import StaffRole, can_see
from support.staffing import NotLeadError
from support.work_hours import current_schedule

MAX_TEXT = 10_000
SYSTEM_AUTHOR = "OSLA"


class FirstResponseSerializer(serializers.Serializer[Any]):
    """Норматив первого ответа: running, overdue, met; unknown — срок не рассчитан."""

    state = serializers.ChoiceField(choices=["running", "overdue", "met", "unknown"])
    dueAt = serializers.DateTimeField(allow_null=True)
    respondedAt = serializers.DateTimeField(allow_null=True)
    workMinutesLeft = serializers.IntegerField(
        allow_null=True,
        help_text="Рабочих минут до срока; после срока — отрицательное (#265)",
    )
    workMinutesTotal = serializers.IntegerField(
        allow_null=True, help_text="Рабочих минут от создания до срока"
    )
    workMinutesSpent = serializers.IntegerField(
        allow_null=True, help_text="За сколько рабочих минут дан первый ответ"
    )


def timer_context(now: datetime) -> dict[str, Any]:
    """Контекст сериализаторов с нормативом: график и календарь читаются раз на запрос."""
    return {"now": now, "schedule": current_schedule(), "calendar": StoredCalendar()}


def first_response(ticket: Ticket, context: Mapping[str, Any]) -> dict[str, Any]:
    now: datetime = context["now"]
    due, responded = ticket.first_response_due_at, ticket.first_responded_at
    if responded is not None:
        state = "met"
    elif due is None:
        state = "unknown"
    else:
        state = "overdue" if due <= now else "running"
    progress = norm_progress(
        ticket.created_at, due, responded, now, context["schedule"], context["calendar"]
    )
    return {
        "state": state,
        "dueAt": due,
        "respondedAt": responded,
        "workMinutesLeft": progress.left,
        "workMinutesTotal": progress.total,
        "workMinutesSpent": progress.spent,
    }


class SectionRefSerializer(serializers.Serializer[Any]):
    code = serializers.CharField()
    name = serializers.CharField()


class ProblemRefSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    title = serializers.CharField()


class IncidentRefSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    title = serializers.CharField()
    severity = serializers.IntegerField()
    status = serializers.CharField()
    template = serializers.CharField(help_text="Шаблон ответа клиенту для операторов")


class MergedRefSerializer(serializers.Serializer[Ticket]):
    """Ссылка на обращение при объединении дублей (#277)."""

    id = serializers.UUIDField()
    number = serializers.IntegerField()


class MergedItemSerializer(MergedRefSerializer):
    subject = serializers.CharField()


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
    assigneeName = serializers.CharField(source="assignee.full_name", allow_null=True)
    arrivedAfterHours = serializers.BooleanField(source="arrived_after_hours")
    firstResponse = serializers.SerializerMethodField()
    section = SectionRefSerializer(allow_null=True)

    @extend_schema_field(FirstResponseSerializer)
    def get_firstResponse(self, ticket: Ticket) -> dict[str, Any]:
        return first_response(ticket, self.context)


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


class EventSerializer(serializers.Serializer[TicketEvent]):
    """Событие истории (#224): коды до и после, кто изменил; клиент или система — null."""

    at = serializers.DateTimeField(source="created_at")
    kind = serializers.ChoiceField(choices=TicketEvent.Kind.values)
    before = serializers.CharField()
    after = serializers.CharField()
    staffName = serializers.CharField(source="staff.full_name", allow_null=True, default=None)
    note = serializers.CharField()

    def to_representation(self, event: TicketEvent) -> dict[str, Any]:
        """Исполнитель в истории хранится как id; сотруднику нужно имя (#285, П4)."""
        data = dict(super().to_representation(event))
        if event.kind == TicketEvent.Kind.ASSIGNEE:
            names: Mapping[str, str] = self.context["staff_names"]
            data |= {side: names.get(data[side], "") for side in ("before", "after")}
        return data


def staff_names(events: Iterable[TicketEvent]) -> dict[str, str]:
    """Имена исполнителей из истории одним запросом: id без дефисов → ФИО."""
    codes = {
        code
        for e in events if e.kind == TicketEvent.Kind.ASSIGNEE
        for code in (e.before, e.after) if code
    }  # fmt: skip
    rows = StaffMember.objects.filter(pk__in=codes).values_list("pk", "full_name")
    return {pk.hex: name for pk, name in rows} if codes else {}


class ContextSerializer(serializers.Serializer[Any]):
    role = serializers.CharField()
    device = serializers.CharField()
    events = serializers.ListField(child=serializers.DictField())


class TicketCompanyCardSerializer(serializers.Serializer[Any]):
    """Краткая карточка компании обращения (#285): её видит и тот, кому компания не открыта."""

    name = serializers.CharField()
    inn = serializers.CharField(help_text="Пустая строка — ИНН неизвестен")
    stage = serializers.IntegerField(allow_null=True, help_text="0–8; null — нет дат этапов")
    operatorName = serializers.CharField(
        allow_null=True, help_text="Аккаунт-менеджер по действующему закреплению"
    )


def company_card(company: ClientCompany, now: datetime) -> dict[str, Any]:
    """Только этап и закрепление: без агрегатов строки портфеля (ревью плана П3а, N1)."""
    position = assess(stage_dates_for([company])[company.pk], now).position
    assignment = tickets.current_assignment(company.pk, now)
    return {
        "name": company.name,
        "inn": company.inn or "",
        "stage": int(position.stage) if position else None,
        "operatorName": assignment.operator.full_name if assignment else None,
    }


class TicketSerializer(QueueItemSerializer):
    authorId = serializers.UUIDField(source="author_id")
    queue = serializers.ChoiceField(choices=[q.value for q in TicketQueue])
    companyCard = serializers.SerializerMethodField()
    ticket_context = serializers.SerializerMethodField(method_name="get_ticket_context")
    messages = MessageSerializer(many=True)
    rating = serializers.IntegerField(allow_null=True)
    closeReason = serializers.CharField(source="close_reason", allow_null=True)
    history = EventSerializer(source="events", many=True)
    problem = ProblemRefSerializer(allow_null=True)
    incident = IncidentRefSerializer(allow_null=True)
    mergedInto = MergedRefSerializer(
        source="merged_into", allow_null=True, help_text="Основное обращение, если это дубль"
    )
    merged = MergedItemSerializer(
        many=True, help_text="Присоединённые дубли; их сообщения остаются в них (#277)"
    )

    def get_fields(self) -> dict[str, serializers.Field[Any, Any, Any, Any]]:
        fields = dict(super().get_fields())
        fields["context"] = fields.pop("ticket_context")  # «context» — атрибут сериализатора
        return fields

    @extend_schema_field(TicketCompanyCardSerializer)
    def get_companyCard(self, ticket: Ticket) -> dict[str, Any]:
        return company_card(ticket.company, self.context["now"])

    @extend_schema_field(ContextSerializer)
    def get_ticket_context(self, ticket: Ticket) -> dict[str, Any]:
        stored = ticket.context or {}
        return {
            "role": stored.get("role", ""),
            "device": stored.get("device", ""),
            "events": stored.get("events", []),
        }


QUEUE_VIEWS = ("mine", "overdue", "night", "specialist")
# Отбор по дате создания: 30 — период дашборда (ADR-0013), 7 — неделя.
QUEUE_CREATED_DAYS = ("7", "30")


class QueueQuery(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=[s.value for s in TicketStatus], required=False)
    view = serializers.ChoiceField(
        choices=list(QUEUE_VIEWS),
        required=False,
        help_text="mine — исполнитель я; overdue — без первого ответа, срок прошёл; "
        "night — пришло в нерабочее время, без первого ответа; specialist — ждём специалиста",
    )
    company = serializers.UUIDField(required=False)
    assignee = serializers.CharField(
        required=False, help_text="none — без исполнителя; иначе UUID сотрудника"
    )
    section = serializers.CharField(
        required=False, max_length=32, help_text="none — без раздела; иначе код раздела"
    )
    created = serializers.ChoiceField(
        choices=list(QUEUE_CREATED_DAYS),
        required=False,
        help_text="Созданные за последние N дней, граница как у периода дашборда (#244)",
    )
    queue = serializers.ChoiceField(choices=[q.value for q in TicketQueue], required=False)

    def validate_assignee(self, value: str) -> str | UUID:
        if value == "none":
            return value
        try:
            return UUID(value)
        except ValueError:
            raise serializers.ValidationError("none или UUID сотрудника") from None


def _views(now: Any, staff: object, timed: Q) -> dict[str, Q]:
    """Быстрые отборы очереди (#180): все три — только незакрытые, как и их счётчики (#184).
    «Ночные» — по признаку, сохранённому при создании обращения: если календаря на тот момент
    не было, обращение ночным не считается (ADR-0009). ``timed`` сужает отборы по сроку ответа:
    аккаунт-менеджеру — без чужих тем (``own_topics``, #285)."""
    unfinished = ~Q(status__in=FINAL_STATUSES)
    return {
        "mine": Q(assignee_id=getattr(staff, "pk", None)) & unfinished,
        "overdue": overdue(now) & timed,
        "night": unanswered() & Q(arrived_after_hours=True) & timed,
        "specialist": Q(status=TicketStatus.WAITING_STAFF),
    }


class TicketUpdateSerializer(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=[s.value for s in TicketStatus], required=False)
    type = serializers.ChoiceField(choices=[t.value for t in TicketType], required=False)
    closeReason = serializers.ChoiceField(choices=list(CLOSE_REASONS), required=False)
    waitingNote = serializers.CharField(
        required=False,
        max_length=WAITING_NOTE_MAX,
        help_text="Кого или чего ждём — обязательно для waiting_staff; видят только сотрудники",
    )

    transferNote = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=TRANSFER_NOTE_MAX,
        help_text="Почему передаётся — обязательно, если новый тип другой очереди",
    )
    transferQueue = serializers.ChoiceField(
        choices=[q.value for q in TicketQueue],
        required=False,
        help_text="Очередь из предпросмотра; правила успели смениться — 400",
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs.keys() & {"transferNote", "transferQueue"} and "type" not in attrs:
            raise ValidationError({"transferNote": "Передача указывается вместе с типом"})
        if not attrs.keys() & {"status", "type"}:
            raise ValidationError("Укажите статус или тип")
        if "closeReason" in attrs and "status" not in attrs:
            raise ValidationError({"closeReason": "Причина указывается вместе со статусом"})
        if "waitingNote" in attrs and "status" not in attrs:
            raise ValidationError({"waitingNote": "Заметка указывается вместе со статусом"})
        return attrs


class ReplySerializer(serializers.Serializer[Any]):
    # trim_whitespace (по умолчанию) отсекает текст из одних пробелов: он станет пустым.
    text = serializers.CharField(max_length=MAX_TEXT)


def _text(value: UUID | None) -> str | None:
    return str(value) if value else None


def _rule(error: TicketRuleError) -> ValidationError:
    return ValidationError({"detail": str(error)})


def _visible_ticket(request: Request, ticket_id: UUID, *, lock: bool = False) -> Ticket:
    """``lock`` — проверить доступ под замком строки, внутри транзакции: обращение могли только
    что передать (#285, П4)."""
    rows = Ticket.objects.select_related("company", "author")
    ticket = get_object_or_404(rows.select_for_update(of=("self",)) if lock else rows, id=ticket_id)
    if ticket.id not in ticket_ids_for(request.user):
        ensure_visible(scope_for(request.user, timezone.now()), ticket.company_id)
    return ticket


def _detail(ticket_id: UUID) -> Ticket:
    return (
        Ticket.objects.select_related(
            "company", "author", "section", "problem", "incident", "merged_into"
        )
        .prefetch_related(
            "messages__user",
            "messages__staff",
            "events__staff",
            Prefetch("merged", queryset=Ticket.objects.order_by("number")),
        )
        .get(id=ticket_id)
    )


# Номера проблем, инцидентов и других обращений компании (#285, ревью плана П3а, R2).
HIDDEN_FROM_COMMERCIAL = frozenset(
    {TicketEvent.Kind.PROBLEM, TicketEvent.Kind.INCIDENT, TicketEvent.Kind.MERGE}
)


def _respond(ticket_id: UUID, staff: object) -> Response:
    ticket = _detail(ticket_id)
    context = timer_context(timezone.now()) | {"staff_names": staff_names(ticket.events.all())}
    data = dict(TicketSerializer(ticket, context=context).data)
    if getattr(staff, "role", None) == StaffRole.COMMERCIAL:
        # Без ленты действий пользователя, технических полей и чужих номеров (ТЗ §3.2, §6).
        data |= {
            "context": {"role": "", "device": "", "events": []},
            "problem": None, "incident": None, "mergedInto": None, "merged": [],
            "history": [
                # Привязка пишет номер и в заметку смены статуса: событие остаётся, номер — нет.
                {**e, "note": "" if is_link_note(e["note"]) else e["note"]}
                for e in data["history"] if e["kind"] not in HIDDEN_FROM_COMMERCIAL
            ],
        }  # fmt: skip
    return Response(data)


class QueueCountsSerializer(serializers.Serializer[Any]):
    mine = serializers.IntegerField()
    overdue = serializers.IntegerField()
    night = serializers.IntegerField()
    specialist = serializers.IntegerField()


class QueuePageSerializer(serializers.Serializer[Any]):
    count = serializers.IntegerField(help_text="Всего по фильтру")
    counts = QueueCountsSerializer(
        help_text="Быстрые отборы по незакрытым обращениям; учитывают company, assignee, section, "
        "created и queue. Без queue в overdue и night аккаунт-менеджера входят только очередь owner "
        "и обращения, где исполнитель он сам или тот, кого он замещает"
    )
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
            "Только компании из области сотрудника и свои обращения сверх неё (коммерческий "
            "специалист). Без фильтра статуса решённые и закрытые — "
            "только за последние QUEUE_FINAL_DAYS дней. По страницам: limit/offset."
        ),
        tags=["tickets"],
        parameters=[
            OpenApiParameter("status", str, enum=[s.value for s in TicketStatus]),
            OpenApiParameter("view", str, enum=list(QUEUE_VIEWS)),
            OpenApiParameter("company", OpenApiTypes.UUID),
            OpenApiParameter("assignee", str, description="none или UUID сотрудника"),
            OpenApiParameter("section", str, description="none или код раздела продукта"),
            OpenApiParameter(
                "queue",
                str,
                enum=[q.value for q in TicketQueue],
                description="Очередь обращения. Без неё overdue и night у аккаунт-менеджера не "
                "включают технические и коммерческие обращения, кроме тех, где исполнитель он сам "
                "или тот, кого он замещает",
            ),
            OpenApiParameter(
                "created",
                str,
                enum=list(QUEUE_CREATED_DAYS),
                description="Созданные за последние N дней. С ним решённые и закрытые "
                "не скрываются: так очередь совпадает с частыми разделами дашборда",
            ),
            OpenApiParameter("limit", int, description="По умолчанию 50, не больше 200"),
            OpenApiParameter("offset", int),
        ],
        responses=QueuePageSerializer,
    )
    def get(self, request: Request) -> Response:
        query = QueueQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        now = timezone.now()
        wanted = query.validated_data
        rows = Ticket.objects.select_related("company", "author", "assignee", "section")
        items = filter_by_scope(rows, scope_for(request.user, now)) | rows.filter(
            id__in=ticket_ids_for(request.user)
        )
        # Компания и исполнитель сужают и очередь, и счётчики; чужой или несуществующий
        # UUID — просто пустой результат: так не узнать, что компания есть (#180).
        if "company" in wanted:
            items = items.filter(company_id=wanted["company"])
        if wanted.get("assignee") == "none":
            items = items.filter(assignee__isnull=True)
        elif "assignee" in wanted:
            items = items.filter(assignee_id=wanted["assignee"])
        if wanted.get("section") == "none":
            items = items.filter(section__isnull=True)
        elif "section" in wanted:
            items = items.filter(section__code=wanted["section"])
        if "created" in wanted:
            items = items.filter(created_at__gt=now - timedelta(days=int(wanted["created"])))
        if "queue" in wanted:
            items = items.filter(queue=wanted["queue"])
        # Очередь выбрана явно — показать её целиком: сужение дало бы обманчивую пустоту.
        timed = Q() if "queue" in wanted else own_topics(request.user, now)
        views = _views(now, request.user, timed)
        open_items = items.exclude(status__in=FINAL_STATUSES)
        counts = open_items.aggregate(
            **{name: Count("id", filter=condition) for name, condition in views.items()}
        )
        if "status" in wanted:
            items = items.filter(status=wanted["status"])
        elif "created" not in wanted:
            items = hide_old_final(items, now)
        if "view" in wanted:
            items = items.filter(views[wanted["view"]])
        paginator = QueuePagination()
        page = paginator.paginate_queryset(queue_order(items, now), request, view=self)
        with acting_as(request.user):
            record(
                AuditAction.TICKET_QUEUE_VIEWED,
                details={
                    "filters": {key: str(value) for key, value in wanted.items()},
                    "count": paginator.count,
                    "limit": paginator.limit, "offset": paginator.offset,
                },
            )  # fmt: skip
        data = QueueItemSerializer(page, many=True, context=timer_context(now)).data  # type: ignore[arg-type]
        response = paginator.get_paginated_response(data)
        response.data["counts"] = counts
        return response


class TicketDetailView(APIView):
    """GET и PATCH /api/v1/tickets/{id}/ — карточка, смена статуса и типа."""

    @extend_schema(
        operation_id="tickets_retrieve",
        summary="Обращение",
        tags=["tickets"],
        responses=TicketSerializer,
    )
    def get(self, request: Request, ticket_id: UUID) -> Response:
        ticket = get_object_or_404(Ticket, id=ticket_id)
        basis: dict[str, Any] = (
            {"byTickets": [ticket.number]}  # номер — из самого обращения (ревью плана П3а, N3)
            if ticket.id in ticket_ids_for(request.user)
            else visible_basis(request.user, ticket.company_id, timezone.now())
        )
        with acting_as(request.user):
            record(
                AuditAction.TICKET_VIEWED,
                company_id=ticket.company_id,
                object_type="support.ticket",
                object_id=str(ticket.id),
                details=basis or None,
            )
        return _respond(ticket.id, request.user)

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
        _visible_ticket(request, ticket_id)  # чужому — 404 раньше разбора тела
        update = TicketUpdateSerializer(data=request.data)
        update.is_valid(raise_exception=True)
        data = update.validated_data
        # Заметки в журнал доступа не пишем: в них может оказаться клиент (#225).
        details = {k: v for k, v in data.items() if k in ("type", "status", "closeReason")}
        try:
            with transaction.atomic(), acting_as(request.user):
                ticket = _visible_ticket(request, ticket_id, lock=True)
                if "type" in data:
                    expected = data.get("transferQueue")
                    changed = tickets.change_type(
                        ticket.id,
                        TicketType(data["type"]),
                        tickets.due_for(),
                        request.user,  # type: ignore[arg-type]
                        data.get("transferNote", ""),
                        TicketQueue(expected) if expected else None,
                    )
                    if changed.queue != ticket.queue:
                        details["queue"] = {"from": ticket.queue, "to": str(changed.queue)}
                        details["assignee"] = {
                            "from": _text(ticket.assignee_id), "to": _text(changed.assignee_id),
                        }  # fmt: skip
                if "status" in data:
                    tickets.change_status(
                        ticket.id,
                        TicketStatus(data["status"]),
                        data.get("closeReason"),
                        request.user,  # type: ignore[arg-type]
                        data.get("waitingNote", ""),
                    )
                record(
                    AuditAction.TICKET_CHANGED,
                    company_id=ticket.company_id,
                    object_type="support.ticket",
                    object_id=str(ticket.id),
                    details=details,
                )
        except TicketRuleError as error:
            raise _rule(error) from None
        return _respond(ticket.id, request.user)


class TransferQuery(serializers.Serializer[Any]):
    type = serializers.ChoiceField(choices=[t.value for t in TicketType])


class TransferSerializer(serializers.Serializer[Any]):
    moves = serializers.BooleanField(help_text="Очередь другая: нужна заметка")
    queue = serializers.ChoiceField(choices=[q.value for q in TicketQueue])
    assigneeName = serializers.CharField(
        source="assignee.full_name", allow_null=True, default=None,
        help_text="null — некому назначить; окончательно — при сохранении",
    )  # fmt: skip


class TicketTransferView(APIView):
    """GET /api/v1/tickets/{id}/transfer/ — куда уйдёт обращение при смене типа (#285, П4)."""

    @extend_schema(
        operation_id="tickets_transfer_preview",
        summary="Предпросмотр передачи при смене типа",
        description="Ничего не меняет. Отказы — те же 400, что при сохранении.",
        tags=["tickets"],
        parameters=[
            OpenApiParameter("type", str, required=True, enum=[t.value for t in TicketType])
        ],
        responses=TransferSerializer,
    )
    def get(self, request: Request, ticket_id: UUID) -> Response:
        ticket = _visible_ticket(request, ticket_id)
        query = TransferQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        try:
            transfer = tickets.preview_transfer(ticket, TicketType(query.validated_data["type"]))
        except TicketRuleError as error:
            raise _rule(error) from None
        return Response(TransferSerializer(transfer).data)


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
        return _respond(ticket.id, request.user)


def _prepare(actor: StaffMember, assignee_id: UUID) -> tuple[StaffMember, StaffMember]:
    """``reassign.prepare`` с ответами API: не руководитель — 403, негодный сотрудник — 400."""
    try:
        return reassign.prepare(actor, assignee_id)
    except NotLeadError as error:
        raise PermissionDenied(str(error)) from None
    except TicketRuleError as error:
        raise _rule(error) from None


def _reassigned(change: dict[str, str | None]) -> dict[str, Any]:
    """Детали журнала; заметки в них нет, как и у передачи при смене типа."""
    return {"assignee": change, "reason": "manual"}


class TicketAssigneeSerializer(serializers.Serializer[Any]):
    assignee = serializers.UUIDField()
    assigneeNote = serializers.CharField(
        required=False, allow_blank=True, max_length=ASSIGNEE_NOTE_MAX, default=""
    )


class TicketAssigneeView(APIView):
    """PUT /api/v1/tickets/{id}/assignee/ — руководитель меняет исполнителя (#285, П5)."""

    permission_classes = [IsTicketLead]

    @extend_schema(
        operation_id="tickets_reassign",
        summary="Сменить исполнителя",
        description="Руководитель. Тип и очередь не меняются. Кому можно передать — "
        "tickets/assignees/?ticket=…",
        tags=["tickets"],
        request=TicketAssigneeSerializer,
        responses=TicketSerializer,
    )
    def put(self, request: Request, ticket_id: UUID) -> Response:
        ticket = _visible_ticket(request, ticket_id)
        body = TicketAssigneeSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        note = body.validated_data["assigneeNote"]
        try:
            with transaction.atomic(), acting_as(request.user):
                lead, member = _prepare(
                    request.user, body.validated_data["assignee"]  # type: ignore[arg-type]
                )
                change = reassign.reassign(ticket.id, member, lead, note)
                if change is not None:
                    record(
                        AuditAction.TICKET_CHANGED,
                        company_id=ticket.company_id,
                        object_type="support.ticket",
                        object_id=str(ticket.id),
                        details=_reassigned(change),
                    )
                elif note:
                    raise TicketRuleError("Обращение уже у этого сотрудника")
        except TicketRuleError as error:
            raise _rule(error) from None
        return _respond(ticket.id, request.user)


class TicketSectionSerializer(serializers.Serializer[Any]):
    section = serializers.CharField(allow_null=True, max_length=32, help_text="Код; null — снять")


class TicketSectionView(APIView):
    """PUT /api/v1/tickets/{id}/section/ — раздел продукта (#224): кому видно обращение."""

    @extend_schema(
        operation_id="tickets_section",
        summary="Раздел продукта у обращения",
        tags=["tickets"],
        request=TicketSectionSerializer,
        responses=TicketSerializer,
    )
    def put(self, request: Request, ticket_id: UUID) -> Response:
        ticket = _visible_ticket(request, ticket_id)
        body = TicketSectionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        code = body.validated_data["section"]
        try:
            with transaction.atomic(), acting_as(request.user):
                changed = tickets.set_section(ticket.id, code, request.user)  # type: ignore[arg-type]
                if changed:
                    record(
                        AuditAction.TICKET_CHANGED,
                        company_id=ticket.company_id,
                        object_type="support.ticket",
                        object_id=str(ticket.id),
                        details={"section": code or ""},
                    )
        except TicketRuleError as error:
            raise _rule(error) from None
        return _respond(ticket.id, request.user)


class TicketProblemSerializer(serializers.Serializer[Any]):
    problem = serializers.UUIDField(allow_null=True, help_text="id проблемы; null — отвязать")


class TicketProblemView(APIView):
    """PUT /api/v1/tickets/{id}/problem/ — привязать обращение к проблеме или отвязать."""

    permission_classes = [IsProblemStaff]
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="tickets_problem",
        summary="Проблема продукта у обращения",
        tags=["tickets"],
        request=TicketProblemSerializer,
        responses=TicketSerializer,
    )
    def put(self, request: Request, ticket_id: UUID) -> Response:
        ticket = _visible_ticket(request, ticket_id)
        body = TicketProblemSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        problem_id = body.validated_data["problem"]
        try:
            with transaction.atomic(), acting_as(request.user):
                if problem_id is None:
                    number = tickets.unlink_problem(ticket.id, request.user)  # type: ignore[arg-type]
                    changed = number is not None
                    value = ""
                else:
                    problem = get_object_or_404(Problem, id=problem_id)
                    changed = tickets.link_problem(
                        ticket.id, problem.id, request.user  # type: ignore[arg-type]
                    )
                    value = f"P-{problem.number}"
                    number = problem.number
                if changed:
                    record(
                        AuditAction.TICKET_CHANGED,
                        company_id=ticket.company_id,
                        object_type="support.ticket",
                        object_id=str(ticket.id),
                        details={"problem": value, "number": number},
                    )
        except TicketRuleError as error:
            raise _rule(error) from None
        return _respond(ticket.id, request.user)


class TicketIncidentSerializer(serializers.Serializer[Any]):
    incident = serializers.UUIDField(allow_null=True, help_text="id инцидента; null — отвязать")


class TicketIncidentView(APIView):
    """PUT /api/v1/tickets/{id}/incident/ — привязать обращение к инциденту SEV или отвязать.

    Повтор без изменений — без событий и журнала, ответ — текущая карточка.
    """

    permission_classes = [IsProblemStaff]
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="tickets_incident",
        summary="Инцидент SEV у обращения",
        tags=["tickets"],
        request=TicketIncidentSerializer,
        responses=TicketSerializer,
    )
    def put(self, request: Request, ticket_id: UUID) -> Response:
        ticket = _visible_ticket(request, ticket_id)
        body = TicketIncidentSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        incident_id = body.validated_data["incident"]
        try:
            with transaction.atomic(), acting_as(request.user):
                if incident_id is None:
                    number = tickets.unlink_incident(ticket.id, request.user)  # type: ignore[arg-type]
                    changed = number is not None
                    value = ""
                else:
                    incident = get_object_or_404(Incident, id=incident_id)
                    changed = tickets.link_incident(
                        ticket.id, incident.id, request.user  # type: ignore[arg-type]
                    )
                    value = f"INC-{incident.number}"
                    number = incident.number
                if changed:
                    record(
                        AuditAction.TICKET_CHANGED,
                        company_id=ticket.company_id,
                        object_type="support.ticket",
                        object_id=str(ticket.id),
                        details={"incident": value, "number": number},
                    )
        except TicketRuleError as error:
            raise _rule(error) from None
        return _respond(ticket.id, request.user)


BULK_ACTIONS = ("status", "incident", "problem", "merge", "assignee")


class TicketBulkSerializer(serializers.Serializer[Any]):
    """Групповое действие (#267): одно действие над 1–100 обращениями."""

    ids = serializers.ListField(
        child=serializers.UUIDField(), min_length=1, max_length=tickets.BULK_LIMIT
    )
    action = serializers.ChoiceField(choices=list(BULK_ACTIONS))
    status = serializers.ChoiceField(choices=[s.value for s in TicketStatus], required=False)
    closeReason = serializers.ChoiceField(choices=list(CLOSE_REASONS), required=False)
    waitingNote = serializers.CharField(
        required=False,
        max_length=WAITING_NOTE_MAX,
        help_text="Кого или чего ждём — одна заметка для всех выбранных",
    )
    incident = serializers.UUIDField(required=False)
    problem = serializers.UUIDField(required=False)
    main = serializers.UUIDField(
        required=False, help_text="merge: основное обращение; в ids его быть не должно (#277)"
    )
    assignee = serializers.UUIDField(required=False, help_text="Новый исполнитель (#285)")
    assigneeNote = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=ASSIGNEE_NOTE_MAX,
        help_text="Одна заметка для всех; у кого исполнитель прежний, она не пишется",
    )

    _FIELDS = {
        "status": {"status", "closeReason", "waitingNote"},
        "incident": {"incident"},
        "problem": {"problem"},
        "merge": {"main"},
        "assignee": {"assignee", "assigneeNote"},
    }
    _REQUIRED = {
        "incident": "incident",
        "problem": "problem",
        "merge": "main",
        "assignee": "assignee",
    }

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        ids = attrs["ids"]
        if len(set(ids)) != len(ids):
            raise ValidationError({"ids": "Обращения в списке повторяются"})
        action = attrs["action"]
        extra = attrs.keys() - {"ids", "action"} - self._FIELDS[action]
        if extra:
            raise ValidationError({f: "Не относится к этому действию" for f in sorted(extra)})
        required = self._REQUIRED.get(action)
        if required is not None and required not in attrs:
            raise ValidationError({required: "Обязательное поле"})
        if action == "merge" and attrs["main"] in ids:
            raise ValidationError({"main": "Основное обращение не входит в список дублей"})
        if action == "status":
            if "status" not in attrs:
                raise ValidationError({"status": "Обязательное поле"})
            try:
                check_status_fields(
                    TicketStatus(attrs["status"]),
                    attrs.get("closeReason"),
                    attrs.get("waitingNote", ""),
                )
            except TicketRuleError as error:
                raise ValidationError({"detail": str(error)}) from None
        return attrs


class BulkDoneSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField(source="ticket_id")
    number = serializers.IntegerField()
    unchanged = serializers.SerializerMethodField(
        help_text="Уже было так: тот же инцидент, проблема или исполнитель"
    )

    def get_unchanged(self, done: tickets.BulkDone) -> bool:
        return not done.changed


class BulkFailedSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField(source="ticket_id")
    number = serializers.IntegerField(
        allow_null=True, help_text="null — обращение не найдено или не видно"
    )
    reason = serializers.CharField()


class BulkResultSerializer(serializers.Serializer[Any]):
    operation = serializers.UUIDField(help_text="id операции в журнале доступа")
    done = BulkDoneSerializer(many=True)
    failed = BulkFailedSerializer(many=True)


class TicketBulkView(APIView):
    """POST /api/v1/tickets/bulk/ — групповое действие над обращениями (#267, ADR-0023).

    Частичный успех: каждое обращение проверяется теми же правилами, что одиночное действие.
    Журнал пишется одним блоком после всех блокировок строк.
    """

    permission_classes = [IsTicketStaff]
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="tickets_bulk",
        summary="Групповое действие над обращениями",
        description="Сменить статус, привязать к инциденту или проблеме, объединить дубли "
        "одного клиента в основное (merge) или сменить исполнителя (assignee, только "
        f"руководитель) — до {tickets.BULK_LIMIT} обращений. Отказ по одному обращению не "
        "отменяет остальные; основное недоступно или завершено, сотруднику нельзя передавать "
        "обращения — 400.",
        tags=["tickets"],
        request=TicketBulkSerializer,
        responses=BulkResultSerializer,
    )
    def post(self, request: Request) -> Response:
        body = TicketBulkSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        action = data["action"]
        if action in ("incident", "problem") and not IsProblemStaff().has_permission(request, self):
            raise PermissionDenied(IsProblemStaff.message)
        if action == "assignee" and not IsTicketLead().has_permission(request, self):
            raise PermissionDenied(IsTicketLead.message)
        staff: StaffMember = request.user  # type: ignore[assignment]
        scope = scope_for(staff, timezone.now())
        operation = uuid4()
        if action == "merge":
            return self._merge(
                data, staff, lambda company_id: can_see(scope, company_id), operation
            )
        with transaction.atomic(), acting_as(staff):
            apply, lock_target, details = self._plan(action, data, staff)
            result = tickets.bulk_apply(
                data["ids"], apply, lambda company_id: can_see(scope, company_id), lock_target
            )
            # Журнал — только здесь, после всех блокировок строк (ADR-0023).
            for done in result.done:
                if done.changed:
                    record(
                        AuditAction.TICKET_CHANGED,
                        company_id=done.company_id,
                        object_type="support.ticket",
                        object_id=str(done.ticket_id),
                        details={**details(done), "bulk": str(operation)},
                    )
            record(
                AuditAction.TICKET_BULK_CHANGED,
                object_type="support.ticket_bulk",
                object_id=str(operation),
                details={
                    "action": action,
                    **details(None),
                    "selected": len(data["ids"]),
                    "done": len(result.done),
                    "failed": len(result.failed),
                },
            )
        return Response(
            BulkResultSerializer(
                {"operation": operation, "done": result.done, "failed": result.failed}
            ).data
        )

    @staticmethod
    def _merge(
        data: dict[str, Any],
        staff: StaffMember,
        visible: Callable[[UUID], bool],
        operation: UUID,
    ) -> Response:
        """Объединение дублей (#277, ADR-0024): основное блокируется вместе с дублями."""
        try:
            with transaction.atomic(), acting_as(staff):
                merged = tickets.merge_tickets(data["main"], data["ids"], staff, visible)
                result = merged.result
                # Журнал — после всех блокировок строк, как у остальных действий (ADR-0023).
                for done in result.done:
                    record(
                        AuditAction.TICKET_CHANGED,
                        company_id=done.company_id,
                        object_type="support.ticket",
                        object_id=str(done.ticket_id),
                        details={"merged_into": merged.main_number, "bulk": str(operation)},
                    )
                numbers = [done.number for done in result.done]
                if merged.message is not None:
                    record(
                        AuditAction.TICKET_CHANGED,
                        company_id=result.done[0].company_id,
                        object_type="support.ticket",
                        object_id=str(data["main"]),
                        details={"merged": numbers, "bulk": str(operation)},
                    )
                    # Одно письмо и уведомление на операцию: автор у всех один (#277).
                    notify_after_commit(Kind.MERGE, merged.message.id)
                record(
                    AuditAction.TICKET_BULK_CHANGED,
                    object_type="support.ticket_bulk",
                    object_id=str(operation),
                    details={
                        "action": "merge",
                        "main": merged.main_number,
                        "selected": len(data["ids"]),
                        "done": len(result.done),
                        "failed": len(result.failed),
                    },
                )
        except TicketRuleError as error:
            raise _rule(error) from None
        return Response(
            BulkResultSerializer(
                {"operation": operation, "done": result.done, "failed": result.failed}
            ).data
        )

    @staticmethod
    def _plan(action: str, data: dict[str, Any], staff: StaffMember) -> tuple[
        Callable[[UUID], bool],
        Callable[[], object] | None,
        Callable[[tickets.BulkDone | None], dict[str, Any]],
    ]:
        """Одиночное действие, блокировка цели и детали журнала — как у одиночных API. Детали
        ``None`` — для итоговой записи группы."""
        if action == "assignee":
            # Общие замки — здесь, до строк обращений (#285, П5).
            lead, member = _prepare(staff, data["assignee"])
            changes: dict[UUID, dict[str, str | None]] = {}

            def give(ticket_id: UUID) -> bool:
                change = reassign.reassign(ticket_id, member, lead, data.get("assigneeNote", ""))
                if change is not None:
                    changes[ticket_id] = change
                return change is not None

            return (
                give,
                None,
                lambda done: _reassigned(
                    changes[done.ticket_id] if done else {"to": str(member.pk)}
                ),
            )
        if action == "status":
            target = TicketStatus(data["status"])
            reason = data.get("closeReason")
            note = data.get("waitingNote", "")

            def change(ticket_id: UUID) -> bool:
                tickets.change_status(ticket_id, target, reason, staff, note)
                return True

            # Заметку в журнал не пишем: в ней может оказаться клиент (#225).
            fields = {k: v for k, v in data.items() if k in ("status", "closeReason")}
            return change, None, lambda _: fields
        holder: dict[str, int] = {}
        if action == "incident":
            incident_id = data["incident"]

            def lock_incident() -> object:
                incident = get_object_or_404(Incident.objects.select_for_update(), id=incident_id)
                holder["number"] = incident.number
                return incident

            return (
                lambda ticket_id: tickets.link_incident(ticket_id, incident_id, staff),
                lock_incident,
                lambda _: {"incident": f"INC-{holder['number']}", "number": holder["number"]},
            )
        problem_id = data["problem"]

        def lock_problem() -> object:
            problem = get_object_or_404(
                Problem.objects.select_for_update(no_key=True), id=problem_id
            )
            holder["number"] = problem.number
            return problem

        return (
            lambda ticket_id: tickets.link_problem(ticket_id, problem_id, staff),
            lock_problem,
            lambda _: {"problem": f"P-{holder['number']}", "number": holder["number"]},
        )


class TicketUnmergeView(APIView):
    """POST /api/v1/tickets/{id}/unmerge/ — отменить объединение дубля (#277, ADR-0024).

    Только руководитель. Дубль возвращается в «В работе», в основном — системное сообщение.
    """

    permission_classes = [IsLead]

    @extend_schema(
        operation_id="tickets_unmerge",
        summary="Отсоединить дубль от основного обращения",
        description="Руководитель. Только для обращения, закрытого объединением; иначе 400.",
        tags=["tickets"],
        request=None,
        responses=TicketSerializer,
    )
    def post(self, request: Request, ticket_id: UUID) -> Response:
        ticket = _visible_ticket(request, ticket_id)
        try:
            with transaction.atomic(), acting_as(request.user):
                unmerged = tickets.unmerge_ticket(ticket.id, request.user)  # type: ignore[arg-type]
                record(
                    AuditAction.TICKET_CHANGED,
                    company_id=ticket.company_id,
                    object_type="support.ticket",
                    object_id=str(ticket.id),
                    details={"unmerged_from": unmerged.main.number},
                )
                record(
                    AuditAction.TICKET_CHANGED,
                    company_id=unmerged.main.company_id,
                    object_type="support.ticket",
                    object_id=str(unmerged.main.id),
                    details={"unmerged": unmerged.ticket.number},
                )
        except TicketRuleError as error:
            raise _rule(error) from None
        return _respond(ticket.id, request.user)


_WORKING: Final = frozenset({*reassign.ASSIGNABLE, StaffRole.LEAD})
"""Чьи обращения бывают в очереди: исполнители и руководители."""


class AssigneeSerializer(serializers.Serializer[StaffMember]):
    id = serializers.UUIDField()
    fullName = serializers.CharField(source="full_name")
    role = serializers.CharField(help_text="Код роли")
    active = serializers.SerializerMethodField(
        help_text="false — заблокирован или сменил роль, но незакрытые обращения ещё за ним"
    )

    def get_active(self, member: StaffMember) -> bool:
        return not member.is_blocked and member.role in _WORKING


class AssigneesQuery(serializers.Serializer[Any]):
    ticket = serializers.UUIDField(required=False)


class TicketAssigneesView(APIView):
    """GET /api/v1/tickets/assignees/ — исполнители для отбора и для передачи (#180, #285, #326).

    Только руководителю. Без параметра — список для отбора очереди: вместе с руководителями и с
    теми, кто обращения больше не ведёт, но незакрытые ещё за ним (``active`` — false);
    с ``ticket`` — только те, кому можно передать это обращение. Без логинов.
    """

    permission_classes = [IsLead]

    @extend_schema(
        operation_id="tickets_assignees",
        summary="Исполнители обращений",
        description="Руководитель. Активные аккаунт-менеджеры, инженеры, коммерческие "
        "специалисты и руководители, а также заблокированные и сменившие роль, пока за ними есть "
        "незакрытые обращения (active = false). С ticket — кому можно передать это "
        "обращение: руководителей нет, для закрытого список пуст.",
        tags=["tickets"],
        parameters=[OpenApiParameter("ticket", OpenApiTypes.UUID, required=False)],
        responses=AssigneeSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        query = AssigneesQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        ticket_id = query.validated_data.get("ticket")
        staff: Iterable[StaffMember]
        if ticket_id is not None:
            staff = reassign.candidates(_visible_ticket(request, ticket_id))
        else:
            unfinished = Ticket.objects.filter(assignee=OuterRef("pk")).exclude(
                status__in=FINAL_STATUSES
            )
            staff = StaffMember.objects.filter(
                Q(is_blocked=False, role__in=_WORKING) | Exists(unfinished)
            ).order_by("full_name", "id")
        return Response(AssigneeSerializer(staff, many=True).data)  # type: ignore[arg-type]


class TicketKbSuggestionsView(APIView):
    """GET /api/v1/tickets/<id>/kb-suggestions/ — статьи базы знаний по теме обращения (#196).

    Видимость — как у карточки (404 на чужое). Не журналируется: просмотр обращения записан
    карточкой, а чтение статей не журналируется (ADR-0017). В ответе только поля статей.
    """

    @extend_schema(
        operation_id="ticket_kb_suggestions",
        summary="Статьи базы знаний по теме обращения",
        tags=["kb"],
        responses=KbListItemSerializer(many=True),
    )
    def get(self, request: Request, ticket_id: UUID) -> Response:
        ticket = _visible_ticket(request, ticket_id)
        first = ticket.messages.filter(sender="user").order_by("created_at").first()
        text = " ".join([ticket.subject, first.text if first else ""])
        return Response(KbListItemSerializer(suggest(text), many=True).data)  # type: ignore[arg-type]
