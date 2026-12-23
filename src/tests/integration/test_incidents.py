"""Инциденты SEV: объявление, правка, отмена, привязка обращений и баннер (#249, часть 1)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from django.db import DatabaseError, transaction
from rest_framework.test import APIClient

from support import tickets
from support.models import AuditAction, AuditEntry, Incident, IncidentUpdate, StaffMember, Ticket
from support.models.audit import AuditBypassError
from support.services.tickets import (
    INCIDENT_TARGETS,
    IncidentStatus,
    TicketRuleError,
    TicketStatus,
    check_incident_transition,
)
from support.services.visibility import StaffRole
from tests.integration.test_problems import api, company_ticket, staff

pytestmark = pytest.mark.django_db

INCIDENTS = "/api/v1/incidents/"
ACTIVE = "/api/v1/incidents/active/"
PROBLEMS = "/api/v1/problems/"


@pytest.fixture
def operator() -> StaffMember:
    return staff()


@pytest.fixture
def lead() -> StaffMember:
    return staff(StaffRole.LEAD)


@pytest.fixture
def engineer() -> StaffMember:
    return staff(StaffRole.ENGINEER)


@pytest.fixture
def ticket(operator: StaffMember) -> Ticket:
    return company_ticket(operator, "СК Монолит")


def declare(client: APIClient, **body: Any) -> Any:
    payload = {
        "severity": 2, "title": "Не открываются файлы Диска",
        "notice": "Файлы Диска временно не открываются. Мы уже исправляем.", **body,
    }  # fmt: skip
    return client.post(INCIDENTS, payload, format="json")


def link(client: APIClient, ticket: Ticket, incident: str | None) -> Any:
    url = f"/api/v1/tickets/{ticket.id}/incident/"
    return client.put(url, {"incident": incident}, format="json")


def link_problem(client: APIClient, ticket: Ticket, problem: str | None) -> Any:
    return client.put(f"/api/v1/tickets/{ticket.id}/problem/", {"problem": problem}, format="json")


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.AUDITOR, StaffRole.SALES])
def test_roles_without_client_data_get_403(role: StaffRole) -> None:
    client = api(staff(role))
    assert client.get(INCIDENTS).status_code == 403
    assert client.get(ACTIVE).status_code == 403
    assert declare(client).status_code == 403


def test_lead_and_engineer_declare_operator_only_reads(
    operator: StaffMember, lead: StaffMember, engineer: StaffMember
) -> None:
    assert declare(api(operator)).status_code == 403
    first = declare(api(engineer), section="disk")
    assert first.status_code == 201, first.content
    body = first.json()
    assert body["status"] == "investigating" and body["severity"] == 2
    assert body["section"]["code"] == "disk" and body["problem"] is None
    assert body["updates"] == [] and body["tickets"] == [] and body["endedAt"] is None
    assert declare(api(lead), severity=1).status_code == 201
    listed = api(operator).get(INCIDENTS).json()
    assert [row["number"] for row in listed] == [body["number"] + 1, body["number"]]
    assert api(operator).get(f"{INCIDENTS}{body['id']}/").status_code == 200
    assert (
        api(operator).patch(f"{INCIDENTS}{body['id']}/", {"severity": 1}, format="json").status_code
        == 403
    )
    created = AuditEntry.objects.filter(action=AuditAction.INCIDENT_CHANGED)
    assert [e.details["op"] for e in created] == ["created", "created"]
    viewed = AuditEntry.objects.filter(action=AuditAction.INCIDENT_VIEWED)
    assert [e.actor_id for e in viewed] == [operator.id]  # после объявления просмотр не пишется


@pytest.mark.parametrize(
    "body,field",
    [
        ({"severity": 5}, "severity"), ({"notice": ""}, "notice"), ({"title": ""}, "title"),
        ({"notice": "x" * 501}, "notice"), ({"section": "nope"}, "detail"),
        ({"problem": str(uuid4())}, "detail"),
    ],  # fmt: skip
)
def test_declare_rejects_bad_input(lead: StaffMember, body: dict[str, Any], field: str) -> None:
    response = declare(api(lead), **body)
    assert response.status_code == 400
    assert field in response.json()


def test_change_by_transition_table_and_without_noise(lead: StaffMember) -> None:
    incident = declare(api(lead)).json()
    url = f"{INCIDENTS}{incident['id']}/"
    client = api(lead)
    problem = client.post(PROBLEMS, {"title": "Ошибка чтения файлов"}, format="json").json()

    changed = client.patch(url, {"status": "identified", "problem": problem["id"]}, format="json")
    assert changed.status_code == 200, changed.content
    assert changed.json()["problem"]["number"] == problem["number"]
    assert client.patch(url, {"status": "investigating"}, format="json").status_code == 400
    assert client.patch(url, {"status": "resolved"}, format="json").status_code == 400
    assert client.patch(url, {}, format="json").status_code == 400
    before = AuditEntry.objects.filter(action=AuditAction.INCIDENT_CHANGED).count()
    assert (
        client.patch(url, {"status": "identified", "severity": 2}, format="json").status_code == 200
    )
    assert AuditEntry.objects.filter(action=AuditAction.INCIDENT_CHANGED).count() == before
    body = client.patch(
        url, {"severity": 1, "section": None, "template": "Шаблон"}, format="json"
    ).json()
    assert body["severity"] == 1 and body["template"] == "Шаблон" and body["section"] is None
    assert client.patch(url, {"problem": None}, format="json").json()["problem"] is None


@pytest.mark.parametrize("current", list(IncidentStatus))
@pytest.mark.parametrize("target", list(IncidentStatus))
def test_incident_transition_table(current: IncidentStatus, target: IncidentStatus) -> None:
    if target in INCIDENT_TARGETS[current]:
        check_incident_transition(current, target)
    else:
        with pytest.raises(TicketRuleError, match="Нельзя перевести инцидент"):
            check_incident_transition(current, target)


def test_link_moves_ticket_to_waiting_staff_and_back(
    operator: StaffMember, lead: StaffMember, ticket: Ticket
) -> None:
    incident = declare(api(lead), template="Мы знаем о сбое и исправляем его.").json()
    client = api(operator)

    linked = link(client, ticket, incident["id"])

    assert linked.status_code == 200, linked.content
    body = linked.json()
    assert body["status"] == "waiting_staff"
    assert body["incident"] == {
        "id": incident["id"], "number": incident["number"], "title": incident["title"],
        "severity": 2, "status": "investigating", "template": "Мы знаем о сбое и исправляем его.",
    }  # fmt: skip
    events = [(e["kind"], e["before"], e["after"], e["note"]) for e in body["history"]]
    assert ("incident", "", f"INC-{incident['number']}", "") in events
    assert ("status", "new", "waiting_staff", f"Инцидент INC-{incident['number']}") in events
    assert link(client, ticket, incident["id"]).status_code == 200  # повтор — без изменений
    changes = AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED)
    assert [e.details for e in changes] == [
        {"incident": f"INC-{incident['number']}", "number": incident["number"]}
    ]
    card = client.get(f"{INCIDENTS}{incident['id']}/").json()
    assert [row["number"] for row in card["tickets"]] == [ticket.number]

    unlinked = link(client, ticket, None).json()
    assert unlinked["status"] == "in_progress" and unlinked["incident"] is None
    assert link(client, ticket, None).status_code == 200  # уже отвязано — без изменений
    assert AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED).count() == 2


def test_problem_or_incident_never_both(
    operator: StaffMember, lead: StaffMember, ticket: Ticket
) -> None:
    client = api(operator)
    incident = declare(api(lead)).json()
    problem = client.post(PROBLEMS, {"title": "Дефект"}, format="json").json()

    link(client, ticket, incident["id"])
    refused = link_problem(client, ticket, problem["id"])
    assert refused.status_code == 400 and "инциденту" in refused.json()["detail"]

    other = company_ticket(operator, "СК Восток")
    link_problem(client, other, problem["id"])
    refused = link(client, other, incident["id"])
    assert refused.status_code == 400 and "проблеме" in refused.json()["detail"]
    with pytest.raises(DatabaseError), transaction.atomic():
        Ticket.objects.filter(id=other.id).update(incident_id=incident["id"])


def test_link_rules_and_unlink_from_ended(
    operator: StaffMember, lead: StaffMember, ticket: Ticket
) -> None:
    client = api(operator)
    first = declare(api(lead)).json()
    second = declare(api(lead), title="Второй сбой").json()
    link(client, ticket, first["id"])
    assert "другому инциденту" in link(client, ticket, second["id"]).json()["detail"]

    done = company_ticket(operator, "СК Север")
    tickets.change_status(done.id, TicketStatus.RESOLVED, "Дана инструкция", operator)
    assert "Решённое или закрытое" in link(client, done, second["id"]).json()["detail"]
    assert link(client, done, str(uuid4())).status_code == 404

    api(lead).post(
        f"{INCIDENTS}{second['id']}/cancel/", {"reason": "Ложная тревога"}, format="json"
    )
    fresh = company_ticket(operator, "СК Юг")
    assert "Инцидент завершён" in link(client, fresh, second["id"]).json()["detail"]
    # От завершённого инцидента отвязать можно, затем — привязать к проблеме.
    Ticket.objects.filter(id=ticket.id).update(status=TicketStatus.IN_PROGRESS)
    Incident.objects.filter(id=first["id"]).update(
        status="resolved", ended_by=lead, ended_at=ticket.created_at
    )
    assert link(client, ticket, None).json()["incident"] is None


def test_foreign_ticket_shown_only_as_counts(
    operator: StaffMember, lead: StaffMember, engineer: StaffMember, ticket: Ticket
) -> None:
    other_operator = staff()
    foreign = company_ticket(other_operator, "СК Чужая", subject="Секретная тема")
    incident = declare(api(lead)).json()
    link(api(operator), ticket, incident["id"])
    assert link(api(operator), foreign, incident["id"]).status_code == 404
    link(api(other_operator), foreign, incident["id"])

    for member in (operator, engineer):
        response = api(member).get(f"{INCIDENTS}{incident['id']}/")
        body = response.json()
        assert body["hiddenTickets"] + len(body["tickets"]) == 2
        assert "СК Чужая" not in response.content.decode()
        assert "Секретная" not in response.content.decode()
    assert api(engineer).get(f"{INCIDENTS}{incident['id']}/").json()["hiddenCompanies"] == 2
    everything = api(lead).get(f"{INCIDENTS}{incident['id']}/").json()
    assert len(everything["tickets"]) == 2 and everything["hiddenTickets"] == 0


def test_cancel_only_without_open_tickets_and_silently(
    operator: StaffMember, engineer: StaffMember, ticket: Ticket
) -> None:
    incident = declare(api(engineer)).json()
    url = f"{INCIDENTS}{incident['id']}/cancel/"
    link(api(operator), ticket, incident["id"])
    messages = ticket.messages.count()

    assert api(operator).post(url, {"reason": "Ошибка"}, format="json").status_code == 403
    refused = api(engineer).post(url, {"reason": "Ошибка"}, format="json")
    assert refused.status_code == 400 and "отвяжите" in refused.json()["detail"]
    assert api(engineer).post(url, {}, format="json").status_code == 400

    link(api(operator), ticket, None)
    cancelled = api(engineer).post(url, {"reason": "Ложная тревога мониторинга"}, format="json")
    assert cancelled.status_code == 200, cancelled.content
    body = cancelled.json()
    assert body["status"] == "cancelled" and body["endedAt"] is not None
    assert [(u["kind"], u["text"], u["sent"]) for u in body["updates"]] == [
        ("cancel", "Ложная тревога мониторинга", 0)
    ]
    assert ticket.messages.count() == messages  # клиентам ничего не ушло
    assert (
        "завершён" in api(engineer).post(url, {"reason": "Ещё раз"}, format="json").json()["detail"]
    )
    patch = api(engineer).patch(f"{INCIDENTS}{incident['id']}/", {"severity": 1}, format="json")
    assert patch.status_code == 400


def test_banner_lists_active_only_and_is_not_journaled(
    operator: StaffMember, lead: StaffMember
) -> None:
    low = declare(api(lead), severity=3, title="Медленно грузится лента").json()
    high = declare(api(lead), severity=1, title="Недоступен вход").json()
    gone = declare(api(lead), severity=1, title="Ложный").json()
    api(lead).post(f"{INCIDENTS}{gone['id']}/cancel/", {"reason": "Ошибка"}, format="json")
    journal = AuditEntry.objects.count()

    banner = api(operator).get(ACTIVE)

    assert banner.status_code == 200
    assert banner.json() == [
        {"id": high["id"], "number": high["number"], "severity": 1, "title": "Недоступен вход"},
        {"id": low["id"], "number": low["number"], "severity": 3,
         "title": "Медленно грузится лента"},
    ]  # fmt: skip
    assert AuditEntry.objects.count() == journal
    active = api(operator).get(INCIDENTS, {"active": "true"}).json()
    assert {row["number"] for row in active} == {low["number"], high["number"]}
    cancelled = api(operator).get(INCIDENTS, {"status": "cancelled"}).json()
    assert [row["number"] for row in cancelled] == [gone["number"]]


def test_incident_and_feed_are_never_deleted_or_rewritten(lead: StaffMember) -> None:
    incident = declare(api(lead)).json()
    api(lead).post(f"{INCIDENTS}{incident['id']}/cancel/", {"reason": "Ошибка"}, format="json")
    row = Incident.objects.get()
    update = IncidentUpdate.objects.get()

    with pytest.raises(AuditBypassError):
        row.delete()
    with pytest.raises(AuditBypassError):
        update.save()
    with pytest.raises(AuditBypassError):
        update.delete()
    with pytest.raises(DatabaseError), transaction.atomic():
        Incident.objects.filter(id=row.id).delete()
    with pytest.raises(DatabaseError), transaction.atomic():
        IncidentUpdate.objects.filter(id=update.id).update(text="Подмена")


def test_incident_reads_as_its_number(lead: StaffMember) -> None:
    declare(api(lead))
    row = Incident.objects.get()
    assert str(row) == f"INC-{row.number}"
