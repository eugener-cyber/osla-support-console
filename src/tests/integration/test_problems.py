"""Проблемы продукта и привязка обращений (#226, часть 1)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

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


def attach(ticket: Ticket, problem_id: str) -> None:
    """Привязка напрямую: операция привязки — во второй части (#226)."""
    Ticket.objects.filter(id=ticket.id).update(problem_id=problem_id)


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


def test_foreign_tickets_are_shown_only_as_counts(
    operator: StaffMember, lead: StaffMember, ticket: Ticket
) -> None:
    foreign = company_ticket(staff(), "СК Чужая", subject="Секретная тема")
    problem = create(api(operator)).json()
    attach(ticket, problem["id"])
    attach(foreign, problem["id"])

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
