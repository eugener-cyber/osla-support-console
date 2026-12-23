"""Проблемы продукта и привязка обращений (#226, часть 1)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from support import tickets
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    Problem,
    StaffMember,
    Ticket,
    TicketEvent,
    TicketMessage,
)
from support.models.audit import AuditBypassError
from support.services.tickets import (
    PROBLEM_TARGETS,
    ProblemStatus,
    TicketRuleError,
    TicketStatus,
    TicketType,
    check_problem_transition,
)
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

PROBLEMS = "/api/v1/problems/"


def staff(role: StaffRole = StaffRole.OPERATOR) -> StaffMember:
    uid = uuid4().hex[:8]
    return StaffMember.objects.create(
        full_name=f"Сотрудник {uid}", yandex_login=f"{uid}@osla.example", role=role
    )


def api(member: StaffMember) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=member)  # type: ignore[arg-type]
    return client


def company_ticket(operator: StaffMember, name: str, subject: str = "Не грузится файл") -> Ticket:
    now = timezone.now()
    company = ClientCompany.objects.create(
        id=uuid4(), name=name, type="CUSTOMER", core_created_at=now, core_updated_at=now
    )
    CompanyAssignment.objects.create(
        company_id=company.id, operator=operator, starts_at=now - timedelta(days=1)
    )
    author = ClientUser.objects.create(
        id=uuid4(), full_name="Петров Пётр", email=f"{uuid4().hex[:6]}@example.test",
        is_active=True, is_blocked=False, core_created_at=now,
    )  # fmt: skip
    made = Ticket.objects.create(
        company=company, author=author, subject=subject, type=TicketType.TECHNICAL, context={}
    )
    TicketMessage.objects.create(ticket=made, sender="user", user=author, text="Ошибка")
    return made


@pytest.fixture
def operator() -> StaffMember:
    return staff()


@pytest.fixture
def lead() -> StaffMember:
    return staff(StaffRole.LEAD)


@pytest.fixture
def ticket(operator: StaffMember) -> Ticket:
    return company_ticket(operator, "СК Монолит")


def create(client: APIClient, **body: Any) -> Any:
    payload = {"title": "Не загружаются файлы больше 2 ГБ", **body}
    return client.post(PROBLEMS, payload, format="json")


def link(client: APIClient, ticket: Ticket, problem: str | None) -> Any:
    return client.put(f"/api/v1/tickets/{ticket.id}/problem/", {"problem": problem}, format="json")


def test_create_list_and_card(operator: StaffMember) -> None:
    client = api(operator)

    made = create(client, description="Ошибка 413", section="disk", devTask="DISK-77")

    assert made.status_code == 201, made.content
    body = made.json()
    assert body["number"] >= 1
    assert body["status"] == "open"
    assert body["section"] == {"code": "disk", "name": "Диск"}
    assert body["devTask"] == "DISK-77"
    assert body["tickets"] == [] and body["hiddenTickets"] == 0
    listed = client.get(PROBLEMS, {"section": "disk"}).json()
    assert [row["id"] for row in listed] == [body["id"]]
    assert listed[0]["ticketCount"] == 0
    assert client.get(PROBLEMS, {"section": "none"}).json() == []
    assert client.get(PROBLEMS, {"status": "fixed"}).json() == []
    assert str(Problem.objects.get()) == f"P-{body['number']}"
    assert AuditEntry.objects.filter(action=AuditAction.PROBLEM_CHANGED).count() == 1
    assert AuditEntry.objects.filter(action=AuditAction.PROBLEM_VIEWED).count() == 0
    client.get(f"{PROBLEMS}{body['id']}/")
    assert AuditEntry.objects.filter(action=AuditAction.PROBLEM_VIEWED).count() == 1


@pytest.mark.parametrize(
    ("body", "field"),
    [({"title": ""}, "title"), ({"section": "missing"}, "detail")],
)
def test_create_rejects_bad_input(operator: StaffMember, body: dict[str, str], field: str) -> None:
    response = create(api(operator), **body)

    assert response.status_code == 400
    assert field in response.json()


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.AUDITOR, StaffRole.SALES])
def test_roles_without_client_data_get_403(role: StaffRole, ticket: Ticket) -> None:
    client = api(staff(role))

    assert client.get(PROBLEMS).status_code == 403
    assert create(client).status_code == 403
    assert link(client, ticket, None).status_code == 403


def test_link_moves_ticket_to_waiting_staff_and_back(operator: StaffMember, ticket: Ticket) -> None:
    client = api(operator)
    problem = create(client).json()

    linked = link(client, ticket, problem["id"])

    assert linked.status_code == 200, linked.content
    body = linked.json()
    assert body["status"] == "waiting_staff"
    assert body["problem"] == {
        "id": problem["id"],
        "number": problem["number"],
        "title": problem["title"],
    }
    events = [(e["kind"], e["before"], e["after"], e["note"]) for e in body["history"]]
    assert ("problem", "", f"P-{problem['number']}", "") in events
    assert ("status", "new", "waiting_staff", f"Проблема P-{problem['number']}") in events
    assert link(client, ticket, problem["id"]).status_code == 200  # повтор — без изменений
    entries = AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED)
    assert [e.details for e in entries] == [
        {"problem": f"P-{problem['number']}", "number": problem["number"]}
    ]

    card = client.get(f"{PROBLEMS}{problem['id']}/").json()
    assert [row["number"] for row in card["tickets"]] == [ticket.number]
    assert card["ticketCount"] == 1 and card["companyCount"] == 1

    unlinked = link(client, ticket, None).json()
    assert unlinked["status"] == "in_progress"
    assert unlinked["problem"] is None
    assert link(client, ticket, None).status_code == 200  # уже отвязано — без изменений
    assert AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED).count() == 2


def test_unlink_keeps_status_set_by_operator(operator: StaffMember, ticket: Ticket) -> None:
    client = api(operator)
    problem = create(client).json()
    link(client, ticket, problem["id"])
    tickets.change_status(ticket.id, TicketStatus.RESOLVED, "Исправлено", operator)

    assert link(client, ticket, None).json()["status"] == "resolved"


def test_link_rules(operator: StaffMember, lead: StaffMember, ticket: Ticket) -> None:
    client = api(operator)
    first = create(client).json()
    second = create(client, title="Второй дефект").json()
    link(client, ticket, first["id"])

    other = link(client, ticket, second["id"])
    assert other.status_code == 400
    assert "другой проблеме" in other.json()["detail"]

    done = company_ticket(operator, "СК Восток")
    tickets.change_status(done.id, TicketStatus.RESOLVED, "Дана инструкция", operator)
    assert "Решённое или закрытое" in link(client, done, second["id"]).json()["detail"]

    api(lead).patch(f"{PROBLEMS}{second['id']}/", {"status": "closed"}, format="json")
    fresh = company_ticket(operator, "СК Север")
    assert "Проблема закрыта" in link(client, fresh, second["id"]).json()["detail"]
    assert link(client, fresh, str(uuid4())).status_code == 404


def test_foreign_ticket_is_404_and_shown_only_as_counts(
    operator: StaffMember, lead: StaffMember, ticket: Ticket
) -> None:
    other_operator = staff()
    foreign = company_ticket(other_operator, "СК Чужая", subject="Секретная тема")
    problem = create(api(operator)).json()
    link(api(operator), ticket, problem["id"])

    assert link(api(operator), foreign, problem["id"]).status_code == 404
    link(api(other_operator), foreign, problem["id"])

    mine = api(operator).get(f"{PROBLEMS}{problem['id']}/")
    body = mine.json()
    assert [row["number"] for row in body["tickets"]] == [ticket.number]
    assert body["hiddenTickets"] == 1 and body["hiddenCompanies"] == 1
    assert "СК Чужая" not in mine.content.decode() and "Секретная" not in mine.content.decode()
    everything = api(lead).get(f"{PROBLEMS}{problem['id']}/").json()
    assert len(everything["tickets"]) == 2 and everything["hiddenTickets"] == 0
    listed = api(operator).get(PROBLEMS).json()[0]
    assert listed["ticketCount"] == 2 and listed["companyCount"] == 2


def test_text_by_author_or_lead_status_by_lead(operator: StaffMember, lead: StaffMember) -> None:
    problem = create(api(operator)).json()
    url = f"{PROBLEMS}{problem['id']}/"
    stranger = api(staff())

    assert stranger.patch(url, {"title": "Чужая правка"}, format="json").status_code == 403
    assert api(operator).patch(url, {"status": "fixed"}, format="json").status_code == 403
    assert api(operator).patch(url, {}, format="json").status_code == 400
    edited = api(operator).patch(
        url, {"title": "Файлы > 2 ГБ", "description": "", "devTask": "DISK-1", "section": None},
        format="json",
    )  # fmt: skip
    assert edited.status_code == 200 and edited.json()["title"] == "Файлы > 2 ГБ"
    lead_client = api(lead)
    assert (
        lead_client.patch(url, {"section": "cde"}, format="json").json()["section"]["code"] == "cde"
    )
    assert (
        lead_client.patch(url, {"status": "in_development"}, format="json").json()["status"]
        == "in_development"
    )
    wrong = lead_client.patch(url, {"status": "open"}, format="json")
    assert wrong.status_code == 400
    assert lead_client.patch(url, {"title": ""}, format="json").status_code == 400
    lead_client.patch(url, {"status": "closed"}, format="json")
    assert "закрыта" in lead_client.patch(url, {"title": "x"}, format="json").json()["detail"]
    assert (
        api(lead).patch(f"{PROBLEMS}{uuid4()}/", {"title": "x"}, format="json").status_code == 404
    )


@pytest.mark.parametrize("current", list(ProblemStatus))
@pytest.mark.parametrize("target", list(ProblemStatus))
def test_problem_transition_table(current: ProblemStatus, target: ProblemStatus) -> None:
    if target in PROBLEM_TARGETS[current]:
        check_problem_transition(current, target)
    else:
        with pytest.raises(TicketRuleError, match="Нельзя перевести проблему"):
            check_problem_transition(current, target)


def test_problem_is_never_deleted(operator: StaffMember) -> None:
    create(api(operator))
    problem = Problem.objects.get()

    with pytest.raises(AuditBypassError):
        problem.delete()
    with pytest.raises(DatabaseError), transaction.atomic():
        Problem.objects.filter(id=problem.id).delete()
    assert TicketEvent.objects.count() == 0


def test_edit_without_changes_is_not_journaled(operator: StaffMember, lead: StaffMember) -> None:
    problem = create(api(operator), devTask="DISK-1").json()
    url = f"{PROBLEMS}{problem['id']}/"
    changed = AuditEntry.objects.filter(action=AuditAction.PROBLEM_CHANGED)

    same = api(lead).patch(url, {"title": problem["title"], "status": "open"}, format="json")

    assert same.status_code == 200
    assert changed.count() == 1
    api(lead).patch(url, {"status": "fixed"}, format="json")
    assert changed.count() == 2
    assert not AuditEntry.objects.filter(action=AuditAction.PROBLEM_VIEWED).exists()


def test_link_from_waiting_staff_keeps_problem_number_in_history(
    operator: StaffMember, ticket: Ticket
) -> None:
    client = api(operator)
    client.patch(
        f"/api/v1/tickets/{ticket.id}/",
        {"status": "waiting_staff", "waitingNote": "L3"},
        format="json",
    )
    problem = create(client).json()

    history = link(client, ticket, problem["id"]).json()["history"]

    assert [(e["kind"], e["after"]) for e in history][-1] == ("problem", f"P-{problem['number']}")
    assert sum(e["kind"] == "status" for e in history) == 1
    unlinked = link(client, ticket, None)
    entry = AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED).latest("seq")
    assert unlinked.json()["status"] == "in_progress"
    assert entry.details == {"problem": "", "number": problem["number"]}


def test_search_by_title_and_number_with_limit(operator: StaffMember, lead: StaffMember) -> None:
    """Поиск на сервере для блока в карточке обращения (#245)."""
    client = api(operator)
    first = create(client, title="Не грузится Диск").json()
    for n in range(21):
        create(client, title=f"Ошибка отчёта {n}")
    closed = create(client, title="Старый ДИСК").json()
    Problem.objects.filter(pk=closed["id"]).update(status=ProblemStatus.CLOSED)

    def titles(**params: Any) -> list[str]:
        response = client.get(PROBLEMS, params)
        assert response.status_code == 200, response.content
        return [row["title"] for row in response.json()]

    assert titles(search="диск") == ["Старый ДИСК", "Не грузится Диск"]
    assert titles(search="диск", open="true") == ["Не грузится Диск"]
    number = first["number"]
    for text in (f"P-{number}", f"p{number}", str(number), f" P-{number} "):
        assert "Не грузится Диск" in titles(search=text)
    many = titles(search="отчёта")
    assert len(many) == 20 and many[0] == "Ошибка отчёта 20"  # новые сверху
    assert titles(search="нет такого") == []
    assert len(titles()) == len(titles(search="  ")) == 23  # пустой поиск — весь список
    assert client.get(PROBLEMS, {"search": "x" * 101}).status_code == 400
