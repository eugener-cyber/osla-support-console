"""Данные дашборда руководителя на пилоте (WP9, ADR-0013).

Форма ответа — тип ``Dashboard`` фронта. Руководитель видит всю службу, оператор — только свою
строку, а итог и очередь внимания — по своей области видимости (с замещениями).

- Итог и очередь внимания — по видимым неудалённым компаниям.
- Строка оператора — по его обращениям (исполнитель) и по компаниям, закреплённым за ним в
  момент события: застревания или активации. Эпизод у компании без ответственного в строки
  не попадает.
- Строки бота нет: бота на пилоте нет.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db.models import Count, Q

from support.catalog.calendar import StoredCalendar
from support.funnel.signals import assess
from support.funnel.stages import stage_dates_for
from support.models import (
    ClientCompany,
    CompanyAssignment,
    ContactEntry,
    Escalation,
    StaffMember,
    Ticket,
    TicketMessage,
)
from support.scope import scope_for
from support.services.business_time import (
    CalendarGapError,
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
from support.services.funnel import DEFAULT_THRESHOLDS, Signal, Stage, stuck_episodes
from support.services.tickets import FINAL_STATUSES, TicketType
from support.services.visibility import StaffRole

_FINAL = [status.value for status in FINAL_STATUSES]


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

    def is_overdue(self, now: datetime) -> bool:
        """Открыто, первого ответа нет, срок первого ответа прошёл."""
        return (
            self.is_open and self.responded_at is None
            and self.due_at is not None and self.due_at < now
        )  # fmt: skip


def _tickets(condition: Q) -> list[_TicketFacts]:
    fields = (
        "id", "number", "company_id", "assignee_id", "type", "status", "created_at",
        "first_response_due_at", "first_responded_at", "resolved_at", "reopened", "rating",
    )  # fmt: skip
    return [_TicketFacts(*row) for row in Ticket.objects.filter(condition).values_list(*fields)]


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
    }  # fmt: skip


def _ticket_metrics(
    row: dict[str, Any], tickets: list[_TicketFacts], period: Period, calendar: StoredCalendar
) -> None:
    schedule = settings.SUPPORT_SCHEDULE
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
        if ticket.due_at is not None and (ticket.due_at in period or ticket.responded_at in period):
            row["normTotal"] += 1
            row["normMet"] += responded is not None and responded <= ticket.due_at
        row["resolvedFirstTime"] += resolved and ticket.reopened == 0
        row["reopened"] += ticket.reopened > 0 and (resolved or ticket.is_open)
        if resolved and ticket.rating is not None:
            row["ratingCount"] += 1
            row["ratingSum"] += ticket.rating
        row["blockersRemoved"] += resolved and ticket.type == TicketType.BLOCKING
    row["firstResponseMedianMinutes"] = median(minutes)


def _company_metrics(
    rows: dict[UUID, dict[str, Any]],
    spans: list[AssignmentSpan],
    period: Period,
    calendar: StoredCalendar,
) -> None:
    schedule = settings.SUPPORT_SCHEDULE
    companies = ClientCompany.objects.filter(
        pk__in={span.company_id for span in spans}, removed_at=None
    )
    dates = stage_dates_for(companies)
    contacts = _contacts(dates, period.since)
    for company_id, stage_dates in dates.items():
        activated = stage_dates.get(Stage.ACTIVATED)
        if activated is not None and activated in period:
            owner = owner_at(spans, company_id, activated)
            if owner in rows:
                rows[owner]["companiesActivated"] += 1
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


def _operator_rows(members: list[StaffMember], period: Period) -> list[dict[str, Any]]:
    rows = {member.pk: _empty_row(member) for member in members}
    calendar = StoredCalendar()  # один на расчёт: годы календаря читаются один раз
    spans = _spans(Q(operator__in=rows))
    current = ClientCompany.objects.filter(removed_at=None).values_list("pk", flat=True)
    live = set(current.filter(pk__in={span.company_id for span in spans}))
    for span in spans:
        if span.company_id in live and owner_at([span], span.company_id, period.now):
            rows[span.operator_id]["companies"] += 1
    tickets = _tickets(
        Q(assignee__in=rows)
        & (
            ~Q(status__in=_FINAL)
            | Q(resolved_at__gt=period.since)
            | Q(first_responded_at__gt=period.since)
            | Q(first_response_due_at__gt=period.since)
        )
    )
    by_assignee: dict[UUID | None, list[_TicketFacts]] = defaultdict(list)
    for ticket in tickets:
        by_assignee[ticket.assignee_id].append(ticket)
    for operator_id, row in rows.items():
        _ticket_metrics(row, by_assignee[operator_id], period, calendar)
    escalations = (
        Escalation.objects.filter(
            opened_by__in=rows, opened_at__gt=period.since, opened_at__lte=period.now
        )
        .values_list("opened_by")
        .annotate(n=Count("id"))
    )
    for operator_id, count in escalations:
        rows[operator_id]["escalated"] = count
    _company_metrics(rows, spans, period, calendar)
    return sorted(rows.values(), key=lambda row: (row["name"], row["id"]))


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
        (t for t in open_tickets if t.is_overdue(now)),
        key=lambda t: (t.due_at or now, t.number),
    )
    signals = {
        pk: assess(dates, now).signal for pk, dates in stage_dates_for(visible.values()).items()
    }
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
    members = (
        list(StaffMember.objects.filter(role=StaffRole.OPERATOR, is_blocked=False))
        if service
        else [member]
    )
    return {
        "scope": "service" if service else "own",
        "summary": {
            "openTickets": len(open_tickets),
            "overdueTickets": len(overdue),
            "companiesWithoutOwner": len(orphans),
            "stuckCompanies": len(stuck),
        },
        "operators": _operator_rows(members, period),
        "attention": attention,
    }
