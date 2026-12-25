"""Данные дашборда руководителя на пилоте (WP9, ADR-0013).

Форма ответа — тип ``Dashboard`` фронта. Руководитель видит всю службу, оператор — только свою
строку, а итог и очередь внимания — по своей области видимости (с замещениями).

- Итог и очередь внимания — по видимым неудалённым компаниям.
- Строка оператора — по его обращениям (исполнитель) и по компаниям, закреплённым за ним в
  момент события: застревания или активации. Эпизод у компании без ответственного в строки
  не попадает.
- Строка АМ дополняется показателями заявок, итог — заявками без первого контакта (ADR-0015,
  определения — в ADR-0013, #120). Заявка относится к АМ, ответственному за неё в момент события,
  по истории назначений.
- Строки бота нет: бота на пилоте нет.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db.models import Count, Min, Q

from support.applications import waiting_contact
from support.catalog.calendar import StoredCalendar
from support.funnel.signals import assess
from support.funnel.stages import stage_dates_for
from support.models import (
    Application,
    ApplicationEvent,
    ClientCompany,
    CompanyAssignment,
    ContactEntry,
    Escalation,
    StaffMember,
    Ticket,
    TicketEvent,
    TicketMessage,
)
from support.queue import overdue as overdue_tickets
from support.queue import own_topics
from support.scope import application_filter, scope_for
from support.services.applications import OPEN_STATUSES, ApplicationStatus
from support.services.business_time import (
    CalendarGapError,
    WorkSchedule,
    deadline,
    elapsed_working_minutes,
)
from support.services.dashboard import (
    REACTION_WINDOW,
    AssignmentSpan,
    Period,
    Reaction,
    median,
    owner_at,
    reaction,
)
from support.services.dashboard_quality import (
    Change,
    TicketHistory,
    handled,
    quality,
    time_to_first_value,
    transfers,
)
from support.services.funnel import DEFAULT_THRESHOLDS, Signal, Stage, stuck_episodes
from support.services.tickets import FINAL_STATUSES, TicketType
from support.services.visibility import StaffRole
from support.work_hours import current_schedule

_FINAL = [status.value for status in FINAL_STATUSES]
# Спам и дубли не входят в показатели (ADR-0015), по текущему статусу.
_NOT_COUNTED = [ApplicationStatus.SPAM.value, ApplicationStatus.DUPLICATE.value]
_OPEN_APPS = {status.value for status in OPEN_STATUSES}
Event = ApplicationEvent.Kind


@dataclass(frozen=True, slots=True)
class _TicketFacts:
    id: UUID
    number: int
    company_id: UUID
    assignee_id: UUID | None
    type: str
    status: str
    created_at: datetime
    due_at: datetime | None
    responded_at: datetime | None
    resolved_at: datetime | None
    reopened: int
    rating: int | None

    @property
    def is_open(self) -> bool:
        return self.status not in _FINAL


def _tickets(condition: Q) -> list[_TicketFacts]:
    fields = (
        "id", "number", "company_id", "assignee_id", "type", "status", "created_at",
        "first_response_due_at", "first_responded_at", "resolved_at", "reopened", "rating",
    )  # fmt: skip
    # Объединённые дубли (#277, ADR-0024) не входят ни в один показатель: одна работа — одно
    # обращение, иначе объединение «улучшало» бы закрытия и норматив.
    rows = Ticket.objects.filter(condition, merged_into__isnull=True).values_list(*fields)
    return [_TicketFacts(*row) for row in rows]


def _spans(condition: Q) -> list[AssignmentSpan]:
    return [
        AssignmentSpan(*row)
        for row in CompanyAssignment.objects.filter(condition).values_list(
            "company_id", "operator_id", "starts_at", "ends_at"
        )
    ]


def _contacts(company_ids: Iterable[UUID], since: datetime) -> dict[UUID, list[datetime]]:
    """Связь с клиентом, как «последний контакт» портфеля: без внутренних заметок."""
    found: dict[UUID, list[datetime]] = defaultdict(list)
    entries = (
        ContactEntry.objects.filter(company_id__in=company_ids, created_at__gt=since)
        .exclude(channel=ContactEntry.Channel.NOTE)
        .values_list("company_id", "created_at")
    )
    replies = TicketMessage.objects.filter(
        ticket__company_id__in=company_ids,
        sender=TicketMessage.Sender.OPERATOR,
        created_at__gt=since,
    ).values_list("ticket__company_id", "created_at")
    for company_id, moment in [*entries, *replies]:
        found[company_id].append(moment)
    return found


def _empty_row(member: StaffMember) -> dict[str, Any]:
    return {
        "id": str(member.pk), "name": member.full_name, "companies": 0, "openTickets": 0,
        "firstResponseMedianMinutes": None, "normMet": 0, "normTotal": 0,
        "resolvedFirstTime": 0, "reopened": 0, "escalated": 0, "ratingCount": 0, "ratingSum": 0,
        "companiesActivated": 0, "blockersRemoved": 0, "signalsReacted": 0, "signalsTotal": 0,
        "applicationsReceived": 0, "contactOnTime": 0, "contactTotal": 0,
        "applicationsActivated": 0,
    }  # fmt: skip


def _norm(tickets: Iterable[_TicketFacts], period: Period) -> tuple[int, int]:
    """Первый ответ в норматив: x из y."""
    counted = [
        (t.responded_at, t.due_at) for t in tickets
        if t.due_at is not None and (t.due_at in period or t.responded_at in period)
    ]  # fmt: skip
    met = sum(at is not None and due is not None and at <= due for at, due in counted)
    return met, len(counted)


def _ticket_metrics(
    row: dict[str, Any],
    tickets: list[_TicketFacts],
    period: Period,
    schedule: WorkSchedule,
    calendar: StoredCalendar,
) -> None:
    minutes = []
    for ticket in tickets:
        resolved = ticket.resolved_at in period
        row["openTickets"] += ticket.is_open
        responded = ticket.responded_at
        if responded is not None and responded in period:
            try:
                minutes.append(
                    elapsed_working_minutes(ticket.created_at, responded, schedule, calendar)
                )
            except CalendarGapError:
                pass  # без календаря минуты не посчитать: обращение не входит в медиану
        row["resolvedFirstTime"] += resolved and ticket.reopened == 0
        row["reopened"] += ticket.reopened > 0 and (resolved or ticket.is_open)
        if resolved and ticket.rating is not None:
            row["ratingCount"] += 1
            row["ratingSum"] += ticket.rating
        row["blockersRemoved"] += resolved and ticket.type == TicketType.BLOCKING
    row["normMet"], row["normTotal"] = _norm(tickets, period)
    row["firstResponseMedianMinutes"] = median(minutes)


def _company_metrics(
    rows: dict[UUID, dict[str, Any]],
    spans: list[AssignmentSpan],
    period: Period,
    schedule: WorkSchedule,
    calendar: StoredCalendar,
) -> None:
    companies = ClientCompany.objects.filter(
        pk__in={span.company_id for span in spans}, removed_at=None
    )
    dates = stage_dates_for(companies)
    contacts = _contacts(dates, period.since)
    first_application = dict(
        Application.objects.filter(status=ApplicationStatus.LINKED.value, company_id__in=dates)
        .values_list("company_id")
        .annotate(first=Min("received_at"))
    )
    for company_id, stage_dates in dates.items():
        activated = stage_dates.get(Stage.ACTIVATED)
        if activated is not None and activated in period:
            owner = owner_at(spans, company_id, activated)
            if owner in rows:
                rows[owner]["companiesActivated"] += 1
                # Из заявок — только активация не раньше поступления заявки: компания,
                # активированная до неё, пришла за новыми сервисами, а не по заявке.
                received = first_application.get(company_id)
                rows[owner]["applicationsActivated"] += (
                    received is not None and activated >= received
                )
        for episode in stuck_episodes(
            stage_dates, period.now, DEFAULT_THRESHOLDS, schedule, calendar
        ):
            owner = owner_at(spans, company_id, episode.stuck_at)
            if episode.stuck_at not in period or owner not in rows:
                continue
            try:
                window_end = deadline(episode.stuck_at, REACTION_WINDOW, schedule, calendar)
            except CalendarGapError:
                continue  # окно реакции не рассчитать: эпизод не учитывается
            found = reaction(episode.stuck_at, window_end, contacts[company_id], period.now)
            rows[owner]["signalsTotal"] += found is not Reaction.PENDING
            rows[owner]["signalsReacted"] += found is Reaction.REACTED


@dataclass(slots=True)
class _ApplicationHistory:
    """История заявки для показателей: назначения, автор, выход из открытых статусов."""

    assignments: list[tuple[datetime, UUID]]
    by_author: bool = False
    left_open_at: datetime | None = None

    def owner_at(self, moment: datetime) -> UUID | None:
        """Ответственный в момент ``moment``; ``None`` — заявка была в очереди руководителя."""
        owner = None
        for at, assignee in self.assignments:
            if at > moment:
                break
            owner = assignee
        return owner


def _histories(application_ids: Iterable[UUID]) -> dict[UUID, _ApplicationHistory]:
    histories: dict[UUID, _ApplicationHistory] = defaultdict(lambda: _ApplicationHistory([]))
    events = (
        ApplicationEvent.objects.filter(
            application_id__in=application_ids,
            kind__in=[Event.ASSIGNED, Event.REASSIGNED, Event.STATUS],
        )
        .order_by("created_at", "id")
        .values_list("application_id", "kind", "created_at", "details")
    )
    for application_id, kind, at, details in events:
        history = histories[application_id]
        if kind == Event.STATUS:
            if details.get("to") not in _OPEN_APPS and history.left_open_at is None:
                history.left_open_at = at  # выход из открытых однократный (_TRANSITIONS)
            continue
        assignee = details.get("assignee") if kind == Event.ASSIGNED else details.get("to")
        history.assignments.append((at, UUID(assignee)))
        history.by_author |= kind == Event.ASSIGNED and details.get("reason") == "author"
    return histories


def _application_metrics(rows: dict[UUID, dict[str, Any]], period: Period) -> None:
    """«Получено» и «первый контакт в срок» по заявкам (ADR-0013, дополнение ADR-0015)."""
    in_period = {"__gt": period.since, "__lte": period.now}

    def within(field: str) -> Q:
        return Q(**{f"{field}{lookup}": value for lookup, value in in_period.items()})

    applications = list(
        Application.objects.exclude(status__in=_NOT_COUNTED)
        .filter(
            within("first_contact_due_at")
            | within("first_contact_at")
            | (
                Q(events__kind__in=[Event.ASSIGNED, Event.REASSIGNED])
                & within("events__created_at")
            )
        )
        .distinct()
        .values_list("pk", "first_contact_due_at", "first_contact_at")
    )
    histories = _histories(pk for pk, _, _ in applications)
    for pk, due, contact in applications:
        history = histories[pk]
        for assignee in {who for at, who in history.assignments if at in period}:
            if assignee in rows:
                rows[assignee]["applicationsReceived"] += 1
        if history.by_author or due is None or not (due in period or contact in period):
            continue  # своя заявка АМ: контакт совпадает с поступлением
        if contact is None and history.left_open_at is not None and history.left_open_at <= due:
            continue  # связана или закрыта до срока без контакта — не просрочка
        owner = history.owner_at(contact or due)
        if owner in rows:
            rows[owner]["contactTotal"] += 1
            rows[owner]["contactOnTime"] += contact is not None and contact <= due


def _active_in(period: Period) -> Q:
    """Обращения, которые могут войти в строку сотрудника за период."""
    return (
        ~Q(status__in=_FINAL)
        | Q(resolved_at__gt=period.since)
        | Q(first_responded_at__gt=period.since)
        | Q(first_response_due_at__gt=period.since)
    )


def _operator_rows(members: list[StaffMember], period: Period) -> list[dict[str, Any]]:
    rows = {member.pk: _empty_row(member) for member in members}
    calendar = StoredCalendar()  # один на расчёт: годы календаря читаются один раз
    schedule = current_schedule()  # история часов — тоже один раз (#139)
    spans = _spans(Q(operator__in=rows))
    current = ClientCompany.objects.filter(removed_at=None).values_list("pk", flat=True)
    live = set(current.filter(pk__in={span.company_id for span in spans}))
    for span in spans:
        if span.company_id in live and owner_at([span], span.company_id, period.now):
            rows[span.operator_id]["companies"] += 1
    tickets = _tickets(Q(assignee__in=rows) & _active_in(period))
    by_assignee: dict[UUID | None, list[_TicketFacts]] = defaultdict(list)
    for ticket in tickets:
        by_assignee[ticket.assignee_id].append(ticket)
    for operator_id, row in rows.items():
        _ticket_metrics(row, by_assignee[operator_id], period, schedule, calendar)
    escalations = (
        Escalation.objects.filter(
            opened_by__in=rows, opened_at__gt=period.since, opened_at__lte=period.now
        )
        .values_list("opened_by")
        .annotate(n=Count("id"))
    )
    for operator_id, count in escalations:
        rows[operator_id]["escalated"] = count
    _company_metrics(rows, spans, period, schedule, calendar)
    _application_metrics(rows, period)
    return sorted(rows.values(), key=lambda row: (row["name"], row["id"]))


def _ticket_histories(visible: Iterable[UUID], period: Period) -> list[TicketHistory]:
    """Обращения видимых компаний, открытые сейчас или менявшиеся и созданные за период, и их
    история — двумя запросами."""
    rows = list(
        Ticket.objects.filter(company_id__in=visible, merged_into__isnull=True)
        .filter(
            ~Q(status__in=_FINAL) | Q(updated_at__gt=period.since) | Q(created_at__gt=period.since)
        )
        .values_list("id", "created_at", "status", "section__code", "section__name", "type")
    )
    changes: dict[UUID, list[Change]] = defaultdict(list)
    for ticket_id, at, kind, before, after in (
        TicketEvent.objects.filter(ticket_id__in=[row[0] for row in rows])
        .order_by("created_at", "id")
        .values_list("ticket_id", "created_at", "kind", "before", "after")
    ):
        changes[ticket_id].append(Change(at, kind, before, after))
    return [
        TicketHistory(created, status, (code, name) if code else None, changes[pk], kind)
        for pk, created, status, code, name, kind in rows
    ]


def _quality(histories: list[TicketHistory], period: Period) -> dict[str, Any]:
    """Показатели качества по истории обращений (#227)."""
    calendar = StoredCalendar()
    schedule = current_schedule()

    def minutes(start: datetime, end: datetime) -> int | None:
        try:
            return elapsed_working_minutes(start, end, schedule, calendar)
        except CalendarGapError:
            return None  # без календаря минуты не посчитать: обращение не входит в медиану

    since = TicketEvent.objects.aggregate(first=Min("created_at"))["first"]
    return quality(histories, period, since, minutes)


def _transfers_since() -> datetime | None:
    """С какого момента история хранит переводы: события исполнителя появились вместе с ними (П4).
    Событие, записанное при создании, чуть позже самого обращения — берём время обращения."""
    first = (
        TicketEvent.objects.filter(kind=TicketEvent.Kind.ASSIGNEE)
        .order_by("created_at", "id")
        .values_list("created_at", "before", "staff", "ticket__created_at")
        .first()
    )
    if first is None:
        return None
    at, before, staff, created_at = first
    return created_at if before == "" and staff is None else at


def _specialist_rows(
    histories: list[TicketHistory], visible: Iterable[UUID], period: Period
) -> list[dict[str, Any]]:
    """Инженеры и коммерческие специалисты (#285, П6): все числа — по неудалённым компаниям."""
    members = list(
        StaffMember.objects.filter(
            role__in=[StaffRole.ENGINEER, StaffRole.COMMERCIAL], is_blocked=False
        ).order_by("full_name", "id")
    )
    received, moved = handled(histories, period)
    by_assignee: dict[UUID | None, list[_TicketFacts]] = defaultdict(list)
    for ticket in _tickets(Q(assignee__in=members, company_id__in=visible) & _active_in(period)):
        by_assignee[ticket.assignee_id].append(ticket)
    rows = []
    for member in members:
        tickets = by_assignee[member.pk]
        met, total = _norm(tickets, period)
        rows.append(
            {
                "id": str(member.pk), "name": member.full_name, "role": member.role,
                "received": received[member.pk.hex], "normMet": met, "normTotal": total,
                "resolved": sum(t.resolved_at in period for t in tickets),
                "movedAway": moved[member.pk.hex],
            }
        )  # fmt: skip
    return rows


def build(member: StaffMember, now: datetime) -> dict[str, Any]:
    """Дашборд для руководителя (``scope=service``) или оператора (``scope=own``)."""
    period = Period.ending(now)
    service = member.role == StaffRole.LEAD
    scope = scope_for(member, now)
    companies = ClientCompany.objects.filter(removed_at=None)
    if isinstance(scope, frozenset):
        companies = companies.filter(pk__in=scope)
    visible = {company.pk: company for company in companies}
    names: dict[UUID | None, str] = dict(StaffMember.objects.values_list("pk", "full_name"))
    owners = {
        span.company_id: span.operator_id
        for span in _spans(Q(company_id__in=visible))
        if owner_at([span], span.company_id, now)
    }
    open_tickets = _tickets(Q(company_id__in=visible) & ~Q(status__in=_FINAL))
    overdue = sorted(
        _tickets(Q(company_id__in=visible) & overdue_tickets(now) & own_topics(member, now)),
        key=lambda t: (t.due_at or now, t.number),
    )
    stages = stage_dates_for(visible.values())
    signals = {pk: assess(dates, now).signal for pk, dates in stages.items()}
    stuck = sorted(
        (visible[pk] for pk, signal in signals.items() if signal is Signal.STUCK),
        key=lambda c: (c.name, c.pk),
    )
    orphans = (
        sorted((c for pk, c in visible.items() if pk not in owners), key=lambda c: (c.name, c.pk))
        if service
        else []
    )
    attention = [
        {
            "id": f"overdue_ticket:{t.id}", "kind": "overdue_ticket",
            "title": f"№{t.number} · {visible[t.company_id].name}", "link": f"/tickets/{t.id}",
            "operatorName": names.get(t.assignee_id),
        }
        for t in overdue
    ] + [
        {
            "id": f"stuck_company:{c.pk}", "kind": "stuck_company", "title": c.name,
            "link": f"/companies/{c.pk}", "operatorName": names.get(owners.get(c.pk)),
        }
        for c in stuck
    ] + [
        {
            "id": f"no_owner:{c.pk}", "kind": "no_owner", "title": c.name,
            "link": f"/companies/{c.pk}", "operatorName": None,
        }
        for c in orphans
    ]  # fmt: skip
    rule = application_filter(member, now)
    waiting = waiting_contact(rule) if rule is not None else Application.objects.none()
    overdue_applications = list(
        waiting.filter(first_contact_due_at__lt=now)
        .order_by("first_contact_due_at", "number")
        .values_list("pk", "number", "assignee_id")
    )
    attention[len(overdue):len(overdue)] = [
        {
            "id": f"overdue_application:{pk}", "kind": "overdue_application",
            # Без организации: у ИП в названии бывает ФИО.
            "title": f"Заявка №{number}", "link": f"/applications/{pk}",
            "operatorName": names.get(assignee_id),
        }
        for pk, number, assignee_id in overdue_applications
    ]  # fmt: skip
    members = (
        list(StaffMember.objects.filter(role=StaffRole.OPERATOR, is_blocked=False))
        if service
        else [member]
    )
    histories = _ticket_histories(visible, period)
    return {
        "scope": "service" if service else "own",
        "summary": {
            "openTickets": len(open_tickets),
            "overdueTickets": len(overdue),
            "companiesWithoutOwner": len(orphans),
            "stuckCompanies": len(stuck),
            "applicationsWithoutContact": waiting.count(),
        },
        "operators": _operator_rows(members, period),
        "quality": _quality(histories, period)
        | {"timeToFirstValue": time_to_first_value(stages.values(), period)},
        # Точность тем и работа других ролей — только руководителю (#285, П6).
        "specialists": _specialist_rows(histories, visible, period) if service else None,
        "transfers": transfers(histories, period, _transfers_since()) if service else None,
        "attention": attention,
    }
