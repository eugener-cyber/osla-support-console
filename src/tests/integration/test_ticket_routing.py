"""Исполнитель нового обращения по очереди его типа (#285, ADR-0025)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from support import tickets
from support.models import ClientCompany, StaffMember, Substitution, Ticket
from support.routing_rules import change_routes
from support.services.routing import DEFAULT_ROUTES, TicketQueue
from support.services.tickets import TicketStatus, TicketType
from support.services.visibility import StaffRole
from tests.integration.test_applications_service import company_of, staff
from tests.integration.test_contacts import member

pytestmark = pytest.mark.django_db

DAY = timedelta(days=1)


@pytest.fixture
def operator() -> StaffMember:
    return staff()


@pytest.fixture
def owned(operator: StaffMember) -> ClientCompany:
    return company_of(operator)


def new(company: ClientCompany, kind: TicketType = TicketType.TECHNICAL) -> Ticket:
    return tickets.open_ticket(
        company=company, author=member(company), subject="Вопрос", ticket_type=kind,
        text="Текст", context={},
    )  # fmt: skip


def loaded(engineer: StaffMember, company: ClientCompany, open_: int, done: int = 0) -> None:
    for n in range(open_ + done):
        ticket = Ticket.objects.create(
            company=company, author=member(company), subject="Нагрузка",
            type=TicketType.TECHNICAL, assignee=engineer,
        )  # fmt: skip
        if n >= open_:
            tickets.change_status(ticket.id, TicketStatus.RESOLVED, "Дана инструкция")


def away(absent: StaffMember, substitute: StaffMember) -> None:
    now = timezone.now()
    Substitution.objects.create(
        absent=absent, substitute=substitute,
        starts_at=now - DAY, ends_at=now + DAY,
    )  # fmt: skip


def client_of(who: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=who)  # type: ignore[arg-type]
    return api


@pytest.mark.parametrize("kind", [TicketType.TECHNICAL, TicketType.BLOCKING])
def test_technical_goes_to_engineer(
    kind: TicketType, operator: StaffMember, owned: ClientCompany
) -> None:
    engineer = staff(StaffRole.ENGINEER)

    ticket = new(owned, kind)

    assert (ticket.queue, ticket.assignee) == (TicketQueue.TECHNICAL, engineer)
    mine = client_of(operator).get("/api/v1/tickets/", {"view": "mine"}).json()["results"]
    company = client_of(operator).get(f"/api/v1/companies/{owned.id}/contacts/").json()
    assert ticket.number not in [t["number"] for t in mine]
    assert ticket.number in [t["number"] for t in company["tickets"]]


@pytest.mark.parametrize(
    "kind", [TicketType.CONSULTATION, TicketType.PROPOSAL, TicketType.COMMERCIAL]
)
def test_business_goes_to_account_manager(
    kind: TicketType, operator: StaffMember, owned: ClientCompany
) -> None:
    staff(StaffRole.ENGINEER)

    ticket = new(owned, kind)

    assert (ticket.queue, ticket.assignee) == (TicketQueue.OWNER, operator)


def test_least_loaded_engineer_wins(owned: ClientCompany) -> None:
    busy, free = staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER)
    loaded(busy, owned, open_=3)
    loaded(free, owned, open_=1, done=5)

    assert new(owned).assignee == free


def test_tie_goes_to_who_waited_longest(owned: ClientCompany) -> None:
    recent, never = staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER)
    loaded(recent, owned, open_=0, done=1)

    assert new(owned).assignee == never


def test_substitute_gets_ticket_of_absent_engineer(owned: ClientCompany) -> None:
    absent, substitute = staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER)
    loaded(substitute, owned, open_=2)
    away(absent, substitute)

    assert new(owned).assignee == substitute


def test_blocked_engineer_is_skipped(owned: ClientCompany) -> None:
    staff(StaffRole.ENGINEER, is_blocked=True)
    working = staff(StaffRole.ENGINEER)
    loaded(working, owned, open_=2)

    assert new(owned).assignee == working


def test_no_engineer_leaves_ticket_to_lead(owned: ClientCompany) -> None:
    only, substitute = staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER)
    away(only, substitute)
    substitute.is_blocked, substitute.blocked_at = True, timezone.now()
    substitute.save()

    ticket = new(owned)

    assert (ticket.queue, ticket.assignee) == (TicketQueue.TECHNICAL, None)
    lead = client_of(staff(StaffRole.LEAD))
    unassigned = lead.get("/api/v1/tickets/", {"assignee": "none"}).json()["results"]
    assert ticket.number in [t["number"] for t in unassigned]


def test_other_roles_are_not_engineers(operator: StaffMember, owned: ClientCompany) -> None:
    staff(StaffRole.LEAD)

    assert new(owned).assignee is None


def test_commercial_queue_picks_least_loaded_specialist(owned: ClientCompany) -> None:
    """Коммерческая очередь по правилам (#285, П3а): то же правило выбора, что у инженеров."""
    busy, free = staff(StaffRole.COMMERCIAL), staff(StaffRole.COMMERCIAL)
    loaded(busy, owned, open_=2)
    change_routes(
        staff(StaffRole.ADMIN),
        {str(t): str(q) for t, q in DEFAULT_ROUTES.items()} | {"commercial": "commercial"},
    )

    ticket = new(owned, TicketType.COMMERCIAL)

    assert (ticket.queue, ticket.assignee) == (TicketQueue.COMMERCIAL, free)


def test_commercial_substitute_gets_ticket(owned: ClientCompany) -> None:
    absent, substitute = staff(StaffRole.COMMERCIAL), staff(StaffRole.COMMERCIAL)
    away(absent, substitute)
    change_routes(
        staff(StaffRole.LEAD),
        {str(t): str(q) for t, q in DEFAULT_ROUTES.items()} | {"commercial": "commercial"},
    )

    assert new(owned, TicketType.COMMERCIAL).assignee == substitute


def test_commercial_stays_with_account_manager_by_default(
    operator: StaffMember, owned: ClientCompany
) -> None:
    """До П3б значение по умолчанию прежнее (ревью плана П3а, R1)."""
    staff(StaffRole.COMMERCIAL)

    ticket = new(owned, TicketType.COMMERCIAL)

    assert (ticket.queue, ticket.assignee) == (TicketQueue.OWNER, operator)


def test_commercial_queue_without_specialists_is_unassigned(owned: ClientCompany) -> None:
    """Очередь включена, а специалистов нет — «Не назначен» у руководителя (ТЗ §3.1, п. 4)."""
    change_routes(
        staff(StaffRole.LEAD),
        {str(t): str(q) for t, q in DEFAULT_ROUTES.items()} | {"commercial": "commercial"},
    )

    ticket = new(owned, TicketType.COMMERCIAL)

    assert (ticket.queue, ticket.assignee) == (TicketQueue.COMMERCIAL, None)
