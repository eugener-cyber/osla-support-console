"""Коммерческий специалист: только свои незакрытые обращения и краткая карточка их компаний
(#285, П3а, ТЗ §3.2–3.3, §6; ADR-0025)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from support import applications, tickets
from support.api.portfolio import company_row
from support.audit import acting_as
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    ClientUser,
    StaffMember,
    Ticket,
    TicketEvent,
)
from support.services.tickets import TicketStatus, TicketType
from support.services.visibility import StaffRole
from tests.integration.test_problems import api, company_ticket, staff

pytestmark = pytest.mark.django_db
URL = "/api/v1/tickets/"
Kind = TicketEvent.Kind
LINKED = {
    "problem": {"title": "Не грузятся файлы"},
    "incident": {
        "title": "Сбой входа", "severity": 2, "notice": "Чиним", "template": "Чиним сбой",
    },
}  # fmt: skip


@pytest.fixture
def operator() -> StaffMember:
    return staff()


@pytest.fixture
def foreign(operator: StaffMember) -> Ticket:
    """Чужое обращение компании: у аккаунт-менеджера."""
    return company_ticket(operator, "Альфа")


@pytest.fixture
def specialist() -> StaffMember:
    return staff(StaffRole.COMMERCIAL)


@pytest.fixture
def own(foreign: Ticket, specialist: StaffMember) -> Ticket:
    return Ticket.objects.create(
        company=foreign.company, author=foreign.author, subject="Счёт на оплату",
        type=TicketType.COMMERCIAL, queue="commercial", assignee=specialist,
    )  # fmt: skip


def company_of(ticket: Ticket) -> ClientCompany:
    return ClientCompany.objects.get(pk=ticket.company_id)


def test_queue_shows_only_own_open_tickets(
    specialist: StaffMember, own: Ticket, foreign: Ticket
) -> None:
    body = api(specialist).get(URL).json()

    assert [row["id"] for row in body["results"]] == [str(own.id)]


def test_detail_is_trimmed_and_has_company_card(
    specialist: StaffMember, own: Ticket, operator: StaffMember
) -> None:
    lead = staff(StaffRole.LEAD)
    ClientCompany.objects.filter(pk=own.company_id).update(inn="7707083893")
    own.context = {"role": "admin", "device": "desktop", "events": [{"step": "upload"}]}
    with acting_as(lead):
        own.save()
    for kind, after in [
        (Kind.PROBLEM, "P-4"), (Kind.INCIDENT, "INC-2"), (Kind.MERGE, "+#9"),
        (Kind.SECTION, "files"),
    ]:  # fmt: skip
        TicketEvent.objects.create(ticket=own, kind=kind, before="", after=after, staff=lead)

    body = api(specialist).get(f"{URL}{own.id}/").json()
    full = api(lead).get(f"{URL}{own.id}/").json()

    assert body["context"] == {"role": "", "device": "", "events": []}
    assert (body["problem"], body["incident"], body["mergedInto"], body["merged"]) == (
        None, None, None, []
    )  # fmt: skip
    assert [e["kind"] for e in body["history"]] == ["section"]
    assert {e["kind"] for e in full["history"]} == {"problem", "incident", "merge", "section"}
    assert full["context"]["device"] == "desktop"
    row = company_row(company_of(own), timezone.now())  # тот же этап, что в портфеле
    assert body["companyCard"] == full["companyCard"] == {
        "name": "Альфа", "inn": "7707083893", "stage": row["stage"],
        "operatorName": operator.full_name,
    }  # fmt: skip


@pytest.mark.parametrize("kind", ["problem", "incident"])
def test_link_numbers_do_not_leak_through_history(
    specialist: StaffMember, own: Ticket, operator: StaffMember, kind: str
) -> None:
    """Привязка пишет номер и в заметку смены статуса; заметка сотрудника остаётся (#304 R1)."""
    lead = staff(StaffRole.LEAD)
    tickets.change_status(own.id, TicketStatus.WAITING_STAFF, None, specialist, "Ждём бухгалтерию")
    tickets.change_status(own.id, TicketStatus.IN_PROGRESS, None, specialist)
    created = api(lead).post(f"/api/v1/{kind}s/", LINKED[kind], format="json")
    assert created.status_code == 201
    link = f"{URL}{own.id}/{kind}/"
    number = {"problem": "P-", "incident": "INC-"}[kind]

    assert api(operator).put(link, {kind: created.json()["id"]}, format="json").status_code == 200
    linked = api(specialist).get(f"{URL}{own.id}/")
    full = api(lead).get(f"{URL}{own.id}/")
    assert api(operator).put(link, {kind: None}, format="json").status_code == 200
    unlinked = api(specialist).get(f"{URL}{own.id}/")

    assert number in full.content.decode()
    for response in (linked, unlinked):
        assert number not in response.content.decode()
        assert "Ждём бухгалтерию" in [e["note"] for e in response.json()["history"]]
    assert [e["after"] for e in linked.json()["history"]].count("waiting_staff") == 2


def test_company_card_without_assignment_has_no_operator(specialist: StaffMember) -> None:
    now = timezone.now()
    company = ClientCompany.objects.create(
        id=uuid4(), name="Бета", type="CUSTOMER", core_created_at=now, core_updated_at=now
    )
    author = ClientUser.objects.create(
        id=uuid4(), full_name="Петров Пётр", email="beta@example.test",
        is_active=True, is_blocked=False, core_created_at=now,
    )  # fmt: skip
    ticket = Ticket.objects.create(
        company=company, author=author, subject="Счёт", type=TicketType.COMMERCIAL,
        assignee=specialist,
    )  # fmt: skip

    body = api(specialist).get(f"{URL}{ticket.id}/").json()

    assert body["companyCard"]["operatorName"] is None


def test_resolved_own_ticket_refuses_changes(specialist: StaffMember, own: Ticket) -> None:
    tickets.change_status(own.id, TicketStatus.RESOLVED, "Дана инструкция", specialist)
    client = api(specialist)

    reply = client.post(f"{URL}{own.id}/reply/", {"text": "Ещё"}, format="json")
    patch = client.patch(f"{URL}{own.id}/", {"type": "proposal"}, format="json")

    assert (reply.status_code, patch.status_code) == (404, 404)


def test_view_is_journaled_by_ticket_number(specialist: StaffMember, own: Ticket) -> None:
    api(specialist).get(f"{URL}{own.id}/")

    [entry] = AuditEntry.objects.filter(action=AuditAction.TICKET_VIEWED, actor_id=specialist.pk)
    assert entry.details == {"byTickets": [own.number]}
    assert entry.company_id == own.company_id


def test_foreign_ticket_of_same_company_is_404(specialist: StaffMember, foreign: Ticket) -> None:
    client = api(specialist)

    assert client.get(f"{URL}{foreign.id}/").status_code == 404
    assert client.get(f"{URL}{uuid4()}/").status_code == 404
    assert client.post(f"{URL}{foreign.id}/reply/", {"text": "Да"}).status_code == 404
    assert client.get(f"{URL}{foreign.id}/kb-suggestions/").status_code == 404


def test_access_ends_with_resolution_and_returns_on_reopen(
    specialist: StaffMember, own: Ticket
) -> None:
    client = api(specialist)
    tickets.change_status(own.id, TicketStatus.RESOLVED, "Дана инструкция", specialist)
    assert client.get(f"{URL}{own.id}/").status_code == 404

    tickets.user_reply(own.id, own.author, "Счёт не пришёл")  # повторное открытие

    assert client.get(f"{URL}{own.id}/").status_code == 200


def test_reply_status_with_note_and_kb_pass(specialist: StaffMember, own: Ticket) -> None:
    client = api(specialist)

    replied = client.post(f"{URL}{own.id}/reply/", {"text": "Счёт отправлен"}, format="json")
    waiting = client.patch(
        f"{URL}{own.id}/", {"status": "waiting_staff", "waitingNote": "Бухгалтерия"},
        format="json",
    )  # fmt: skip

    assert replied.status_code == 200 and waiting.status_code == 200
    assert waiting.json()["status"] == "waiting_staff"
    assert client.get(f"{URL}{own.id}/kb-suggestions/").status_code == 200


def test_specialist_transfers_ticket_and_loses_it(
    specialist: StaffMember, own: Ticket, operator: StaffMember
) -> None:
    """Смена типа — действие роли по ТЗ §3.3; другая очередь — перевод (П4)."""
    changed = api(specialist).patch(
        f"{URL}{own.id}/", {"type": "consultation", "transferNote": "Не счёт"}, format="json"
    )

    assert changed.status_code == 200 and changed.json()["type"] == "consultation"
    assert changed.json()["assigneeId"] == str(operator.pk)
    assert changed.json()["context"]["events"] == []  # ответ после потери доступа — урезанный
    assert api(specialist).get(f"{URL}{own.id}/").status_code == 404


def company_urls(ticket: Ticket) -> list[tuple[str, str]]:
    c = ticket.company_id
    return [
        ("get", f"/api/v1/companies/{c}/"),
        ("get", f"/api/v1/companies/{c}/permissions/"),
        ("get", f"/api/v1/companies/{c}/users/{ticket.author_id}/feed/"),
        ("get", f"/api/v1/companies/{c}/contacts/"),
        ("post", f"/api/v1/companies/{c}/notes/"),
        ("get", f"/api/v1/companies/{c}/escalations/"),
    ]


def test_company_data_is_404(specialist: StaffMember, own: Ticket) -> None:
    client = api(specialist)

    for method, url in company_urls(own):
        assert getattr(client, method)(url, {}, format="json").status_code == 404, url


def test_sections_without_the_role_are_403(specialist: StaffMember, own: Ticket) -> None:
    client = api(specialist)
    refused: list[tuple[str, str, dict[str, Any]]] = [
        ("put", f"/api/v1/companies/{own.company_id}/stages/1/", {}),
        ("get", "/api/v1/problems/", {}),
        ("get", "/api/v1/incidents/", {}),
        ("get", "/api/v1/incidents/active/", {}),
        ("get", "/api/v1/dashboard/", {}),
        ("get", "/api/v1/applications/", {}),
        ("post", f"{URL}bulk/", {"ids": [str(own.id)], "action": "status"}),
        ("post", f"{URL}{own.id}/unmerge/", {}),
        ("put", f"{URL}{own.id}/problem/", {"problem": None}),
        ("put", f"{URL}{own.id}/incident/", {"incident": None}),
    ]

    for method, url, body in refused:
        assert getattr(client, method)(url, body, format="json").status_code == 403, url


def test_company_lists_are_empty(specialist: StaffMember, own: Ticket) -> None:
    client = api(specialist)

    assert client.get("/api/v1/companies/").json() == []
    assert client.get("/api/v1/portfolio/").json() == []


def test_blocked_specialist_sees_nothing(specialist: StaffMember, own: Ticket) -> None:
    specialist.is_blocked, specialist.blocked_at = True, timezone.now()
    with acting_as(staff(StaffRole.ADMIN)):
        specialist.save()

    assert api(specialist).get(f"{URL}{own.id}/").status_code == 403


def test_applications_are_not_distributed_to_specialist(specialist: StaffMember) -> None:
    """Критерий 18: заявки распределяются только между аккаунт-менеджерами."""
    manager = staff()

    assert {c.id for c in applications.candidates(timezone.now())} == {manager.pk}


def test_lead_still_sees_specialist_ticket(own: Ticket) -> None:
    client = APIClient()
    client.force_authenticate(user=staff(StaffRole.LEAD))  # type: ignore[arg-type]

    assert client.get(f"{URL}{own.id}/").json()["companyCard"]["name"] == "Альфа"
