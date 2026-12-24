"""Доступ инженера к компании по назначенному ему обращению (#285, ADR-0025)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from support import tickets
from support.api import company_permissions
from support.models import AuditEntry, ClientCompany, Escalation, StaffMember, Ticket
from support.scope import access_for
from support.services.tickets import TicketStatus, TicketType
from support.services.visibility import StaffRole
from tests.integration.fake_core import FakeCore
from tests.integration.test_applications_service import company_of, staff
from tests.integration.test_contacts import member

pytestmark = pytest.mark.django_db

DAY = timedelta(days=1)


@pytest.fixture(autouse=True)
def core(mocker: MockerFixture) -> FakeCore:
    fake = FakeCore()
    mocker.patch.object(company_permissions, "_gateway", fake.gateway)
    return fake


@pytest.fixture
def engineer() -> StaffMember:
    return staff(StaffRole.ENGINEER)


@pytest.fixture
def owned() -> ClientCompany:
    return company_of(staff())


def client_of(who: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=who)  # type: ignore[arg-type]
    return api


def assigned(company: ClientCompany, to: StaffMember | None) -> Ticket:
    ticket = tickets.open_ticket(
        company=company, author=member(company), subject="Не грузится файл",
        ticket_type=TicketType.TECHNICAL, text="Ошибка 413", context={},
    )  # fmt: skip
    ticket.assignee = to  # маршрутизация — П1; здесь исполнитель задан напрямую
    ticket.save(update_fields=["assignee"])
    return ticket


def views(ticket: Ticket) -> dict[str, str]:
    company, user = ticket.company_id, ticket.author_id
    return {
        "карточка": f"/api/v1/companies/{company}/",
        "права": f"/api/v1/companies/{company}/permissions/",
        "контакты": f"/api/v1/companies/{company}/contacts/",
        "лента": f"/api/v1/companies/{company}/users/{user}/feed/",
        "обращение": f"/api/v1/tickets/{ticket.id}/",
    }


def codes(who: StaffMember, ticket: Ticket) -> dict[str, int]:
    api = client_of(who)
    return {name: api.get(url).status_code for name, url in views(ticket).items()}


def all_are(code: int) -> dict[str, int]:
    return dict.fromkeys(["карточка", "права", "контакты", "лента", "обращение"], code)


def resolve(ticket: Ticket) -> None:
    tickets.change_status(ticket.id, TicketStatus.RESOLVED, "Дана инструкция")


def test_engineer_sees_company_by_open_ticket(engineer: StaffMember, owned: ClientCompany) -> None:
    ticket = assigned(owned, engineer)

    assert codes(engineer, ticket) == all_are(200)


def test_resolved_ticket_removes_access(engineer: StaffMember, owned: ClientCompany) -> None:
    ticket = assigned(owned, engineer)
    resolve(ticket)

    assert codes(engineer, ticket) == all_are(404)


def test_reopened_ticket_restores_access(engineer: StaffMember, owned: ClientCompany) -> None:
    ticket = assigned(owned, engineer)
    resolve(ticket)
    tickets.user_reply(ticket.id, ticket.author, "Всё ещё не работает")

    assert codes(engineer, ticket) == all_are(200)


def test_reassigned_ticket_removes_access(engineer: StaffMember, owned: ClientCompany) -> None:
    ticket = assigned(owned, engineer)
    ticket.assignee = staff(StaffRole.ENGINEER)
    ticket.save(update_fields=["assignee"])

    assert codes(engineer, ticket) == all_are(404)


def test_unassigned_ticket_gives_nothing(engineer: StaffMember, owned: ClientCompany) -> None:
    ticket = assigned(owned, None)

    assert codes(engineer, ticket) == all_are(404)


def test_other_company_ticket_is_not_found(engineer: StaffMember, owned: ClientCompany) -> None:
    assigned(owned, engineer)
    foreign = assigned(company_of(staff()), staff(StaffRole.ENGINEER))

    response = client_of(engineer).get(f"/api/v1/tickets/{foreign.id}/")

    assert response.status_code == 404
    assert str(foreign.number) not in response.content.decode()


def test_engineer_sees_all_tickets_of_the_company(
    engineer: StaffMember, owned: ClientCompany
) -> None:
    mine, neighbour = assigned(owned, engineer), assigned(owned, owned_operator(owned))

    numbers = {t["number"] for t in client_of(engineer).get("/api/v1/tickets/").json()["results"]}

    assert {mine.number, neighbour.number} <= numbers


def owned_operator(company: ClientCompany) -> StaffMember:
    return StaffMember.objects.get(assignments__company_id=company.id)


def test_view_by_ticket_logs_basis(engineer: StaffMember, owned: ClientCompany) -> None:
    ticket = assigned(owned, engineer)
    codes(engineer, ticket)

    entries = AuditEntry.objects.filter(actor_id=engineer.pk, company_id=owned.id).exclude(
        action="ticket_queue_viewed"
    )

    assert entries.count() == 5
    assert all(e.details.get("byTickets") == [ticket.number] for e in entries)


def test_view_by_escalation_has_no_basis(engineer: StaffMember, owned: ClientCompany) -> None:
    ticket = assigned(owned, engineer)
    now = timezone.now()
    Escalation.objects.create(
        company_id=owned.id, engineer=engineer, opened_by=owned_operator(owned),
        opened_at=now - DAY, due_at=now + DAY,
    )  # fmt: skip
    codes(engineer, ticket)

    entries = AuditEntry.objects.filter(actor_id=engineer.pk, company_id=owned.id)

    assert entries.exists() and not any("byTickets" in e.details for e in entries)


def test_operator_access_loads_no_tickets(owned: ClientCompany) -> None:
    operator = owned_operator(owned)

    with CaptureQueriesContext(connection) as queries:
        access_for(operator, timezone.now())

    assert not any("support_ticket" in q["sql"] for q in queries.captured_queries)
    assert owned.id in access_for(operator, timezone.now()).scope  # type: ignore[operator]


def test_blocked_engineer_sees_nothing(owned: ClientCompany) -> None:
    blocked = staff(StaffRole.ENGINEER, is_blocked=True)
    assigned(owned, blocked)

    assert access_for(blocked, timezone.now()).scope == frozenset()
