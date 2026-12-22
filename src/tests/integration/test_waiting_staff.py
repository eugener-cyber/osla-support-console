"""Статус «Ждём специалиста» (#225): заметка только в истории, клиент видит «в работе»."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from support import tickets
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    StaffMember,
    Ticket,
    TicketEvent,
    TicketMessage,
)
from support.services.tickets import TicketType
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

NOTE = "Ждём инженера по интеграции"


@pytest.fixture
def operator() -> StaffMember:
    return StaffMember.objects.create(
        full_name="Оператор", yandex_login="op@osla.example", role=StaffRole.OPERATOR
    )


@pytest.fixture
def ticket(operator: StaffMember) -> Ticket:
    now = timezone.now()
    company = ClientCompany.objects.create(
        id=uuid4(), name="СК Монолит", type="CUSTOMER", core_created_at=now, core_updated_at=now
    )
    CompanyAssignment.objects.create(
        company_id=company.id, operator=operator, starts_at=now - timedelta(days=1)
    )
    author = ClientUser.objects.create(
        id=uuid4(), full_name="Петров Пётр", email="p@example.test", is_active=True,
        is_blocked=False, core_created_at=now,
    )  # fmt: skip
    made = Ticket.objects.create(
        company=company, author=author, subject="Не работает импорт", type=TicketType.TECHNICAL
    )
    TicketMessage.objects.create(ticket=made, sender="user", user=author, text="Ошибка")
    return made


def patch(client: APIClient, ticket: Ticket, body: dict[str, Any]) -> Any:
    return client.patch(f"/api/v1/tickets/{ticket.id}/", body, format="json")


def staff_api(member: StaffMember) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=member)  # type: ignore[arg-type]
    return client


def test_waiting_staff_keeps_note_in_history_not_in_audit(
    operator: StaffMember, ticket: Ticket
) -> None:
    client = staff_api(operator)

    response = patch(client, ticket, {"status": "waiting_staff", "waitingNote": f"  {NOTE} "})

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["status"] == "waiting_staff"
    assert body["closeReason"] is None
    assert body["history"][-1]["note"] == NOTE
    entry = AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED).latest("seq")
    assert entry.details == {"status": "waiting_staff"}
    assert NOTE not in str(entry.details)
    views = client.get("/api/v1/tickets/", {"view": "specialist"}).json()
    assert views["counts"]["specialist"] == 1
    assert [row["id"] for row in views["results"]] == [str(ticket.id)]


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ({"status": "waiting_staff"}, "Укажите, кого или чего ждём"),
        ({"status": "waiting_user", "waitingNote": NOTE}, "только для «Ждём специалиста»"),
    ],
)
def test_note_rules_over_api(
    operator: StaffMember, ticket: Ticket, body: dict[str, str], error: str
) -> None:
    response = patch(staff_api(operator), ticket, body)

    assert response.status_code == 400
    assert error in response.json()["detail"]


def test_note_without_status_is_400(operator: StaffMember, ticket: Ticket) -> None:
    response = patch(staff_api(operator), ticket, {"type": "blocking", "waitingNote": NOTE})

    assert response.status_code == 400
    assert "waitingNote" in response.json()


def test_replies_keep_waiting_and_client_sees_in_progress(
    operator: StaffMember, ticket: Ticket
) -> None:
    patch(staff_api(operator), ticket, {"status": "waiting_staff", "waitingNote": NOTE})

    tickets.user_reply(ticket.id, ticket.author, "Есть новости?")
    with_reply = staff_api(operator).post(
        f"/api/v1/tickets/{ticket.id}/reply/", {"text": "Ещё ждём"}, format="json"
    )

    assert with_reply.json()["status"] == "waiting_staff"
    ticket.refresh_from_db()
    assert ticket.first_responded_at is not None
    client = ClientTicketsProbe(ticket)
    assert client.card()["status"] == "in_progress"
    assert client.listed()["status"] == "in_progress"
    assert TicketEvent.objects.filter(ticket=ticket, after="waiting_staff").count() == 1


class ClientTicketsProbe:
    """Ответ клиентского API без JWT: сериализаторы те же, что у вью."""

    def __init__(self, ticket: Ticket) -> None:
        self.ticket = ticket

    def card(self) -> dict[str, Any]:
        from support.api.client_tickets import ClientTicketSerializer

        return dict(ClientTicketSerializer(self.ticket).data)

    def listed(self) -> dict[str, Any]:
        from support.api.client_tickets import ClientTicketSummarySerializer

        return dict(ClientTicketSummarySerializer(self.ticket).data)
