"""«Сообщить всем затронутым» по проблеме продукта (#226, часть 2)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from django.utils import timezone
from pytest_mock import MockerFixture

from support import tickets
from support.models import AuditAction, AuditEntry, Problem, StaffMember, Ticket, TicketMessage
from support.notifications import tasks
from support.services.tickets import TicketStatus
from support.services.visibility import StaffRole
from tests.integration.test_problems import PROBLEMS, api, company_ticket, create, link, staff

pytestmark = pytest.mark.django_db

TEXT = "Исправили загрузку больших файлов, попробуйте ещё раз"


@pytest.fixture
def in_app(mocker: MockerFixture) -> MagicMock:
    mock: MagicMock = mocker.patch.object(tasks.send_in_app, "delay")
    mocker.patch.object(tasks.send_email, "delay")
    return mock


@pytest.fixture
def operator() -> StaffMember:
    return staff()


@pytest.fixture
def lead() -> StaffMember:
    return staff(StaffRole.LEAD)


def notify(member: StaffMember, problem: dict[str, Any], text: str = TEXT) -> Any:
    return api(member).post(f"{PROBLEMS}{problem['id']}/notify/", {"text": text}, format="json")


def fixed_problem(operator: StaffMember, lead: StaffMember, *linked: Ticket) -> dict[str, Any]:
    problem: dict[str, Any] = create(api(operator)).json()
    for ticket in linked:
        link(api(lead), ticket, problem["id"])
    api(lead).patch(f"{PROBLEMS}{problem['id']}/", {"status": "fixed"}, format="json")
    return problem


def test_one_reply_resolves_all_open_tickets_once(
    operator: StaffMember,
    lead: StaffMember,
    in_app: MagicMock,
    django_capture_on_commit_callbacks: Callable[..., Any],
) -> None:
    first = company_ticket(operator, "СК Монолит")
    second = company_ticket(operator, "СК Восток")
    problem = fixed_problem(operator, lead, first, second)

    with django_capture_on_commit_callbacks(execute=True):
        response = notify(lead, problem)

    assert response.status_code == 200, response.content
    assert response.json() == {"notified": 2, "skipped": 0}
    for ticket in (first, second):
        ticket.refresh_from_db()
        assert ticket.status == TicketStatus.RESOLVED
        assert ticket.close_reason == "Исправлено"
        assert ticket.first_responded_at is not None  # ответ засчитан как первый
        reply = TicketMessage.objects.get(ticket=ticket, sender="operator")
        assert reply.text == TEXT and reply.staff == lead
    assert in_app.call_count == 2
    entry = AuditEntry.objects.filter(action=AuditAction.PROBLEM_CHANGED).latest("seq")
    assert entry.details == {"op": "notified", "tickets": 2, "skipped": 0}
    assert TEXT not in str(entry.details)
    assert Problem.objects.get(id=problem["id"]).status == "fixed"

    in_app.reset_mock()
    with django_capture_on_commit_callbacks(execute=True):
        again = notify(lead, problem)
    assert again.json() == {"notified": 0, "skipped": 0}
    assert in_app.call_count == 0


def test_each_company_journal_shows_its_reply_and_status(
    operator: StaffMember, lead: StaffMember, in_app: MagicMock
) -> None:
    first = company_ticket(operator, "СК Монолит")
    second = company_ticket(operator, "СК Восток")
    problem = fixed_problem(operator, lead, first, second)
    start = AuditEntry.objects.latest("seq").seq

    notify(lead, problem)

    for ticket in (first, second):
        entries = AuditEntry.objects.filter(seq__gt=start, company_id=ticket.company_id)
        reply = TicketMessage.objects.get(ticket=ticket, sender="operator")
        assert [(e.action, e.object_id, e.details) for e in entries.order_by("seq")] == [
            (AuditAction.TICKET_REPLIED, str(ticket.id), {"message": str(reply.id)}),
            (
                AuditAction.TICKET_CHANGED,
                str(ticket.id),
                {"status": "resolved", "closeReason": "Исправлено"},
            ),
        ]
        assert TEXT not in str([e.details for e in entries])


def test_skips_closed_removed_and_blocked(
    operator: StaffMember, lead: StaffMember, in_app: MagicMock
) -> None:
    open_one = company_ticket(operator, "СК Монолит")
    removed = company_ticket(operator, "СК Удалённая")
    blocked = company_ticket(operator, "СК Блок")
    closed = company_ticket(operator, "СК Закрытая")
    problem = fixed_problem(operator, lead, open_one, removed, blocked, closed)
    tickets.change_status(closed.id, TicketStatus.CLOSED, "Дубликат", lead)
    removed.company.removed_at = timezone.now()
    removed.company.save(update_fields=["removed_at"])
    blocked.author.is_blocked = True
    blocked.author.save(update_fields=["is_blocked"])

    assert notify(lead, problem).json() == {"notified": 1, "skipped": 2}
    statuses = dict(Ticket.objects.values_list("id", "status"))
    assert statuses[removed.id] == statuses[blocked.id] == "waiting_staff"
    assert statuses[closed.id] == "closed"


def test_only_lead_and_only_fixed(operator: StaffMember, lead: StaffMember) -> None:
    ticket = company_ticket(operator, "СК Монолит")
    problem = create(api(operator)).json()
    link(api(operator), ticket, problem["id"])

    assert notify(operator, problem).status_code == 403
    early = notify(lead, problem)
    assert early.status_code == 400
    assert "исправлена" in early.json()["detail"]
    assert notify(lead, problem, "").status_code == 400
    assert (
        api(lead).post(f"{PROBLEMS}{uuid4()}/notify/", {"text": TEXT}, format="json").status_code
        == 404
    )
    ticket.refresh_from_db()
    assert ticket.status == "waiting_staff"
