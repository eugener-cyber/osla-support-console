"""Быстрые отборы очереди, отбор по компании и исполнителю, список исполнителей (#180)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from support.audit import acting_as
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    CompanyAssignment,
    StaffMember,
    Ticket,
)
from support.services.tickets import CLOSE_REASONS, TicketStatus
from support.services.visibility import StaffRole
from tests.integration.test_tickets_api import (
    client_for,
    company,
    make_ticket,
    operator,
    own,
    staff,
)

__all__ = ["make_ticket", "operator", "own"]  # фикстуры общие с test_tickets_api

pytestmark = pytest.mark.django_db

QUEUE = "/api/v1/tickets/"
ASSIGNEES = "/api/v1/tickets/assignees/"
S = TicketStatus


def page(client: Any, **params: Any) -> dict[str, Any]:
    response = client.get(QUEUE, params)
    assert response.status_code == 200, response.content
    body: dict[str, Any] = response.json()
    return body


def ids(body: dict[str, Any]) -> set[str]:
    return {row["id"] for row in body["results"]}


@pytest.fixture
def board(operator: Any, own: ClientCompany, make_ticket: Callable[..., Ticket]) -> dict[str, Any]:
    """Обращения на все отборы в компании оператора и одно чужое."""
    now = timezone.now()
    other = staff()
    t = {
        "mine": make_ticket(own, assignee=operator, first_response_due_at=now + timedelta(hours=3)),
        # Вопросы аккаунт-менеджеру: сроки чужих очередей в его счётчики не входят (#285, П6).
        "overdue": make_ticket(
            own, assignee=other, first_response_due_at=now - timedelta(hours=1), queue="owner"
        ),
        "night": make_ticket(own, arrived_after_hours=True, queue="owner"),
        "answered_night": make_ticket(
            own, arrived_after_hours=True, first_responded_at=now, assignee=operator
        ),
        "closed_overdue": make_ticket(
            own, status=S.CLOSED, close_reason=CLOSE_REASONS[0], resolved_at=now,
            first_response_due_at=now - timedelta(hours=5), assignee=operator,
        ),  # fmt: skip
        "foreign": make_ticket(company("Чужая"), assignee=operator, arrived_after_hours=True),
    }
    return {"tickets": t, "other": other}


def test_views_filter_and_counts(operator: Any, board: dict[str, Any]) -> None:
    t = board["tickets"]
    client = client_for(operator)

    everything = page(client)
    assert everything["counts"] == {"mine": 2, "overdue": 1, "night": 1, "specialist": 0}
    assert ids(page(client, view="mine")) == {str(t["mine"].id), str(t["answered_night"].id)}
    assert ids(page(client, view="overdue")) == {str(t["overdue"].id)}
    assert ids(page(client, view="night")) == {str(t["night"].id)}
    # Моё недавно закрытое видно в общем списке, но не в «Мои» — как и в счётчике (#184).
    assert str(t["closed_overdue"].id) in ids(everything)
    assert page(client, view="mine", status="closed")["count"] == 0
    # Счётчики не зависят от быстрого отбора и статуса.
    assert page(client, view="night", status="new")["counts"] == everything["counts"]


def test_night_with_pages(
    operator: Any, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    night = [make_ticket(own, arrived_after_hours=True, queue="owner") for _ in range(3)]
    make_ticket(own)
    client = client_for(operator)

    first = page(client, view="night", limit=2)
    second = page(client, view="night", limit=2, offset=2)

    assert first["count"] == second["count"] == 3
    assert ids(first) | ids(second) == {str(n.id) for n in night}
    assert first["counts"]["night"] == 3


def test_company_and_assignee_narrow_queue_and_counts(operator: Any, board: dict[str, Any]) -> None:
    t, other = board["tickets"], board["other"]
    client = client_for(operator)

    by_other = page(client, assignee=str(other.id))
    assert ids(by_other) == {str(t["overdue"].id)}
    assert by_other["counts"] == {"mine": 0, "overdue": 1, "night": 0, "specialist": 0}
    unassigned = page(client, assignee="none")
    assert str(t["night"].id) in ids(unassigned) and str(t["mine"].id) not in ids(unassigned)
    own_company = page(client, company=str(t["mine"].company_id))
    assert str(t["foreign"].id) not in ids(own_company)
    assert own_company["counts"] == {"mine": 2, "overdue": 1, "night": 1, "specialist": 0}


@pytest.mark.parametrize("param", ["company", "assignee"])
def test_unknown_or_invisible_uuid_gives_empty(
    param: str, operator: Any, board: dict[str, Any]
) -> None:
    client = client_for(operator)
    foreign = board["tickets"]["foreign"]
    for value in (str(uuid4()), str(foreign.company_id)):
        body = page(client, **{param: value})
        assert body["results"] == [] and body["count"] == 0
        assert body["counts"] == {"mine": 0, "overdue": 0, "night": 0, "specialist": 0}


@pytest.mark.parametrize(
    "params",
    [
        {"view": "all"}, {"company": "abc"}, {"assignee": "someone"}, {"status": "x"},
        {"created": "14"}, {"created": "week"},
    ],  # fmt: skip
)
def test_bad_values_rejected(operator: Any, params: dict[str, str]) -> None:
    assert client_for(operator).get(QUEUE, params).status_code == 400


def test_assignee_name_and_journal(operator: Any, board: dict[str, Any]) -> None:
    client = client_for(operator)
    rows = {
        row["id"]: row
        for row in page(client, view="mine", company=str(board["tickets"]["mine"].company_id))[
            "results"
        ]
    }
    assert rows[str(board["tickets"]["mine"].id)]["assigneeName"] == operator.full_name
    night = page(client, view="night")["results"]
    assert night[0]["assigneeName"] is None
    entry = (
        AuditEntry.objects.filter(action=AuditAction.TICKET_QUEUE_VIEWED).order_by("seq").first()
    )
    assert entry is not None
    assert entry.details["filters"] == {
        "view": "mine", "company": str(board["tickets"]["mine"].company_id),
    }  # fmt: skip


def test_lead_sees_all_companies_in_filters(board: dict[str, Any]) -> None:
    lead = staff(StaffRole.LEAD)
    body = page(client_for(lead), view="night")
    assert ids(body) == {str(board["tickets"]["night"].id), str(board["tickets"]["foreign"].id)}
    assert body["counts"]["mine"] == 0


# --- Список исполнителей ---------------------------------------------------------------------


def test_assignees_for_lead_only_active_working_roles() -> None:
    lead = staff(StaffRole.LEAD)
    am, engineer = staff(StaffRole.OPERATOR), staff(StaffRole.ENGINEER)
    commercial = staff(StaffRole.COMMERCIAL)
    blocked_commercial = staff(StaffRole.COMMERCIAL)
    staff(StaffRole.ADMIN)
    staff(StaffRole.AUDITOR)
    blocked = staff(StaffRole.OPERATOR)
    for person in (blocked, blocked_commercial):
        person.is_blocked, person.blocked_at = True, timezone.now()
        with acting_as(lead):
            person.save()

    response = client_for(lead).get(ASSIGNEES)

    assert response.status_code == 200
    body = response.json()
    assert {row["id"] for row in body} == {
        str(lead.id), str(am.id), str(engineer.id), str(commercial.id)
    }  # fmt: skip
    assert all(set(row) == {"id", "fullName", "role", "active"} for row in body)
    assert all(row["active"] is True for row in body)
    assert [row["fullName"] for row in body] == sorted(row["fullName"] for row in body)


def _leave(member: StaffMember, how: str) -> None:
    """Сотрудник больше не ведёт обращения: заблокирован или сменил роль."""
    if how == "blocked":
        member.is_blocked, member.blocked_at = True, timezone.now()
    else:
        member.role = StaffRole.ADMIN
    member.save()


@pytest.mark.parametrize("how", ["blocked", "admin"])
def test_left_employee_is_listed_while_tickets_are_open(
    how: str, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    """Его незакрытые обращения передаёт руководитель: он должен найти их отбором (#326)."""
    lead, engineer = staff(StaffRole.LEAD), staff(StaffRole.ENGINEER)
    tickets = [make_ticket(own, assignee=engineer, status=s) for s in (S.NEW, S.WAITING_USER)]
    _leave(engineer, how)

    def listed() -> list[bool]:
        rows = client_for(lead).get(ASSIGNEES).json()
        return [row["active"] for row in rows if row["id"] == str(engineer.pk)]

    assert listed() == [False]  # одна строка на двух обращениях
    assert ids(page(client_for(lead), assignee=str(engineer.pk))) == {str(t.pk) for t in tickets}
    for_one = client_for(lead).get(ASSIGNEES, {"ticket": str(tickets[0].pk)}).json()
    assert str(engineer.pk) not in {row["id"] for row in for_one}
    assert all(row["active"] is True for row in for_one)
    url = f"{QUEUE}{tickets[0].pk}/assignee/"
    refused = client_for(lead).put(url, {"assignee": str(engineer.pk)}, format="json")
    assert refused.status_code == 400

    done = {"close_reason": next(iter(CLOSE_REASONS)), "resolved_at": timezone.now()}
    Ticket.objects.filter(pk=tickets[0].pk).update(status=S.RESOLVED, **done)
    assert listed() == [False]
    Ticket.objects.filter(pk=tickets[1].pk).update(status=S.CLOSED, **done)
    assert listed() == []


def test_assignees_cost_does_not_grow(
    own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    client = client_for(staff(StaffRole.LEAD))

    def grow(people: int, tickets: int) -> None:
        for _ in range(people):
            engineer = staff(StaffRole.ENGINEER)
            for _ in range(tickets):
                make_ticket(own, assignee=engineer)
            _leave(engineer, "blocked")

    def cost() -> tuple[int, int]:
        with CaptureQueriesContext(connection) as queries:
            rows = client.get(ASSIGNEES).json()
        return len(queries), sum(not row["active"] for row in rows)

    grow(1, 1)
    first, _ = cost()
    grow(4, 3)

    assert cost() == (first, 5)


@pytest.mark.parametrize(
    "role",
    [StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.COMMERCIAL, StaffRole.ADMIN,
     StaffRole.AUDITOR],
)  # fmt: skip
def test_assignees_forbidden_to_others(role: StaffRole) -> None:
    assert client_for(staff(role)).get(ASSIGNEES).status_code == 403


def test_assignees_needs_login() -> None:
    assert APIClient().get(ASSIGNEES).status_code in (401, 403)


def test_substitute_sees_absent_colleague_tickets_as_not_mine(
    operator: Any, make_ticket: Callable[..., Ticket]
) -> None:
    """«Мои» — только где исполнитель я, даже в компаниях на замещении."""
    colleague = staff()
    theirs = company("Замещаемая")
    CompanyAssignment.objects.create(
        company_id=theirs.id, operator=colleague, starts_at=timezone.now() - timedelta(days=1)
    )
    ticket = make_ticket(theirs, assignee=colleague)
    lead = staff(StaffRole.LEAD)
    body = page(client_for(lead), view="mine")
    assert str(ticket.id) not in ids(body)


def test_created_narrows_queue_and_counts_and_shows_old_final(
    operator: Any, own: ClientCompany, make_ticket: Callable[..., Ticket], settings: Any
) -> None:
    """``created`` — созданные за N дней, решённые среди них не скрываются (#244)."""
    settings.QUEUE_FINAL_DAYS = 7
    now = timezone.now()

    def aged(days: int, **over: Any) -> Ticket:
        made = make_ticket(own, assignee=operator, **over)
        Ticket.objects.filter(pk=made.pk).update(created_at=now - timedelta(days=days))
        return made

    fresh = aged(2)
    old_open = aged(40)
    resolved = aged(
        20, status=S.RESOLVED, close_reason=CLOSE_REASONS[0], resolved_at=now - timedelta(days=15)
    )
    client = client_for(operator)

    assert ids(page(client)) == {str(fresh.id), str(old_open.id)}  # решённое скрыто по сроку
    month = page(client, created="30")
    assert ids(month) == {str(fresh.id), str(resolved.id)}
    assert month["counts"]["mine"] == 1
    assert ids(page(client, created="7")) == {str(fresh.id)}
