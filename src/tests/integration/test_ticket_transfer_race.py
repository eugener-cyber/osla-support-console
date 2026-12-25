"""Гонки перевода обращения (#285, П4): доступ под замком строки и выбор исполнителя.

Отдельный модуль без ``pytestmark``: тестам с потоками нужна база через ``allow_test_flush``.
"""

from __future__ import annotations

from support import tickets
from support.models import Ticket
from support.services.tickets import TicketType
from support.services.visibility import StaffRole
from support.tickets import ROUTING_LOCK
from tests.integration.test_applications_service import company_of, staff
from tests.integration.test_staffing_race import _queued
from tests.integration.test_ticket_routing import client_of, new

NOTE = "Не входит в систему"


def test_requests_waiting_for_a_transfer_lose_access(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    """Передача ещё не зафиксирована: запросы инженера ждут её и получают 404."""
    operator, engineer = staff(), staff(StaffRole.ENGINEER)
    ticket = new(company_of(operator), TicketType.TECHNICAL)
    assert ticket.assignee == engineer
    codes: list[int] = []

    def patch(**body: str) -> None:
        url = f"/api/v1/tickets/{ticket.id}/"
        codes.append(client_of(engineer).patch(url, body, format="json").status_code)

    _queued(
        "UPDATE support_ticket SET type = 'consultation', queue = 'owner', assignee_id = %s"
        " WHERE id = %s", [operator.pk, ticket.pk],
        lambda: patch(status="in_progress"),
        lambda: patch(type="blocking"),
    )  # fmt: skip

    assert codes == [404, 404]
    ticket.refresh_from_db()
    assert (ticket.status, ticket.type) == ("new", "consultation")


def test_simultaneous_transfers_go_to_different_engineers(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    operator, engineers = staff(), {staff(StaffRole.ENGINEER).pk, staff(StaffRole.ENGINEER).pk}
    company = company_of(operator)
    one, two = new(company, TicketType.CONSULTATION), new(company, TicketType.CONSULTATION)

    def move(ticket: Ticket) -> None:
        tickets.change_type(ticket.pk, TicketType.TECHNICAL, lambda *_: None, note=NOTE)

    outcome = _queued(
        "SELECT pg_advisory_xact_lock(%s)", [ROUTING_LOCK], lambda: move(one), lambda: move(two)
    )

    assert outcome == ("ok", "ok")
    assert {Ticket.objects.get(pk=t.pk).assignee_id for t in (one, two)} == engineers
