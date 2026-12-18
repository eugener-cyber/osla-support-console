"""Очередь обращений в базе (#68): порядок как у эталона, старые итоговые, страницы, журнал."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from support.models import AuditAction, AuditEntry, ClientCompany, Ticket
from support.queue import hide_old_final, queue_order
from support.services.tickets import (
    CLOSE_REASONS,
    FINAL_STATUSES,
    QueueEntry,
    TicketStatus,
    queue_key,
)
from support.services.visibility import StaffRole
from tests.integration.test_tickets_api import client_for, company, make_ticket, operator, own
from tests.integration.test_tickets_api import queue as fetch
from tests.integration.test_tickets_api import staff

__all__ = ["make_ticket", "operator", "own"]  # фикстуры общие с test_tickets_api

pytestmark = pytest.mark.django_db

S = TicketStatus
NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
H = timedelta(hours=1)


def created(ticket: Ticket, at: datetime) -> Ticket:
    Ticket.objects.filter(pk=ticket.pk).update(created_at=at)
    ticket.refresh_from_db()
    return ticket


def reference(tickets: list[Ticket]) -> list[Any]:
    def key(t: Ticket) -> tuple[Any, ...]:
        entry = QueueEntry(
            t.arrived_after_hours, t.created_at, t.first_response_due_at,
            t.first_responded_at, TicketStatus(t.status) in FINAL_STATUSES,
        )  # fmt: skip
        return (*queue_key(entry, NOW), str(t.id))

    return [t.id for t in sorted(tickets, key=key)]


def test_sql_order_matches_queue_key(
    own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    closed = {"status": S.CLOSED, "close_reason": CLOSE_REASONS[0], "resolved_at": NOW}
    specs: list[dict[str, Any]] = [
        {"first_response_due_at": NOW + 3 * H},
        {"first_response_due_at": NOW + 3 * H},  # равен предыдущему во всём, кроме id
        {"first_response_due_at": NOW},  # срок ровно сейчас — уже просрочено
        {"first_response_due_at": NOW - H},
        {"arrived_after_hours": True, "first_response_due_at": NOW + 9 * H},
        {"arrived_after_hours": True, "first_response_due_at": NOW + 9 * H,
         "first_responded_at": NOW - H},  # ночное с ответом — уже не первым
        {"first_response_due_at": NOW - H, "first_responded_at": NOW - 2 * H},
        {},  # срок не рассчитан
        {},
        closed | {"arrived_after_hours": True},
        closed | {"first_response_due_at": NOW - 5 * H},
        closed,
    ]  # fmt: skip
    tickets = [created(make_ticket(own, **spec), NOW - 10 * H) for spec in specs]
    created(tickets[3], NOW - 2 * H)
    tickets = [Ticket.objects.get(pk=t.pk) for t in tickets]

    in_sql = list(queue_order(Ticket.objects.all(), NOW).values_list("id", flat=True))

    assert in_sql == reference(tickets)


def test_old_final_tickets_hidden_with_dashboard_boundary(
    own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    def final(resolved: datetime) -> Ticket:
        return make_ticket(
            own, status=S.RESOLVED, close_reason=CLOSE_REASONS[0], resolved_at=resolved
        )

    edge = final(NOW - timedelta(days=30))  # ровно 30 дней — уже вне периода
    recent = final(NOW - timedelta(days=30) + timedelta(seconds=1))
    still_open = make_ticket(own)

    with override_settings(QUEUE_FINAL_DAYS=30):
        shown = set(hide_old_final(Ticket.objects.all(), NOW).values_list("id", flat=True))
    with override_settings(QUEUE_FINAL_DAYS=31):
        longer = set(hide_old_final(Ticket.objects.all(), NOW).values_list("id", flat=True))

    assert shown == {recent.id, still_open.id}
    assert edge.id in longer


def test_status_filter_shows_old_final_tickets(
    operator: Any, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    old = make_ticket(
        own, status=S.CLOSED, close_reason=CLOSE_REASONS[0],
        resolved_at=datetime(2025, 1, 1, tzinfo=UTC),
    )  # fmt: skip
    client = client_for(operator)

    assert fetch(client) == []
    assert [t["id"] for t in fetch(client, {"status": "closed"})] == [str(old.id)]


def test_pages_count_and_journal(
    operator: Any, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    tickets = [make_ticket(own) for _ in range(5)]
    make_ticket(company("Чужая"))  # не в области оператора — не в count
    client = client_for(operator)

    first = client.get("/api/v1/tickets/", {"limit": 2}).json()
    rest = client.get("/api/v1/tickets/", {"limit": "2", "offset": "2", "assignee": "none"}).json()
    capped = client.get("/api/v1/tickets/", {"limit": 500}).json()

    assert first["count"] == 5 and first["previous"] is None and "offset=2" in first["next"]
    ids = [t["id"] for t in first["results"] + rest["results"]]
    assert ids == [str(t.id) for t in tickets[:4]]
    assert len(capped["results"]) == 5
    details = [
        e.details
        for e in AuditEntry.objects.filter(action=AuditAction.TICKET_QUEUE_VIEWED).order_by(
            "occurred_at"
        )
    ]
    assert details == [
        {"filters": {}, "count": 5, "limit": 2, "offset": 0},
        {"filters": {"assignee": "none"}, "count": 5, "limit": 2, "offset": 2},
        {"filters": {}, "count": 5, "limit": 200, "offset": 0},
    ]


def test_default_page_is_fifty(own: ClientCompany, make_ticket: Callable[..., Ticket]) -> None:
    for _ in range(51):
        make_ticket(own)
    body = client_for(staff(StaffRole.LEAD)).get("/api/v1/tickets/").json()
    assert body["count"] == 51 and len(body["results"]) == 50


def test_anonymous_still_refused() -> None:
    assert APIClient().get("/api/v1/tickets/").status_code == 401


def test_unknown_id_order_is_stable(own: ClientCompany, make_ticket: Callable[..., Ticket]) -> None:
    same = [created(make_ticket(own), NOW - H) for _ in range(3)]
    in_sql = list(queue_order(Ticket.objects.all(), NOW).values_list("id", flat=True))
    assert in_sql == sorted((t.id for t in same), key=str)
