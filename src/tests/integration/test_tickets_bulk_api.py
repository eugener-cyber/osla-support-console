"""Групповые действия над обращениями (#267, ADR-0023): статус и привязка к инциденту и проблеме."""

from __future__ import annotations

import time
from typing import Any
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from support.models import AuditAction, AuditEntry, StaffMember, Ticket, TicketEvent
from support.services.tickets import CLOSE_REASONS, TicketStatus
from support.services.visibility import StaffRole
from support.tickets import BULK_LIMIT
from tests.integration.test_problems import api, company_ticket, staff

pytestmark = pytest.mark.django_db

BULK = "/api/v1/tickets/bulk/"
INCIDENTS = "/api/v1/incidents/"
PROBLEMS = "/api/v1/problems/"
REASON = CLOSE_REASONS[1]


@pytest.fixture
def operator() -> StaffMember:
    return staff()


@pytest.fixture
def lead() -> StaffMember:
    return staff(StaffRole.LEAD)


def bulk(client: APIClient, ids: list[Any], **body: Any) -> Any:
    return client.post(BULK, {"ids": [str(i) for i in ids], **body}, format="json")


def tickets_of(operator: StaffMember, count: int) -> list[Ticket]:
    return [company_ticket(operator, f"Компания {n}") for n in range(count)]


def declare(lead: StaffMember) -> dict[str, Any]:
    response = api(lead).post(
        INCIDENTS,
        {"severity": 2, "title": "Не открываются файлы", "notice": "Файлы временно недоступны."},
        format="json",
    )
    assert response.status_code == 201, response.content
    body: dict[str, Any] = response.json()
    return body


def entries(action: AuditAction) -> list[AuditEntry]:
    return list(AuditEntry.objects.filter(action=action).order_by("seq"))


# --- смена статуса -------------------------------------------------------------------------


def test_status_applies_to_each_and_reports_refusals(operator: StaffMember) -> None:
    first, second, closed = tickets_of(operator, 3)
    Ticket.objects.filter(id=closed.id).update(
        status=TicketStatus.CLOSED, close_reason=REASON, resolved_at=closed.created_at
    )
    response = bulk(
        api(operator), [first.id, second.id, closed.id], action="status",
        status="resolved", closeReason=REASON,
    )  # fmt: skip
    assert response.status_code == 200, response.content
    body = response.json()
    assert [d["number"] for d in body["done"]] == [first.number, second.number]
    assert all(d["unchanged"] is False for d in body["done"])
    assert body["failed"] == [
        {
            "id": str(closed.id),
            "number": closed.number,
            "reason": "Нельзя перевести обращение из «closed» в «resolved»",
        }
    ]
    for ticket in (first, second):
        ticket.refresh_from_db()
        assert (ticket.status, ticket.close_reason) == ("resolved", REASON)
    assert not TicketEvent.objects.filter(ticket=closed).exists()


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"status": "waiting_staff"}, "detail"),
        ({"status": "resolved"}, "detail"),
        ({"status": "in_progress", "closeReason": REASON}, "detail"),
        ({}, "status"),
        ({"status": "resolved", "closeReason": REASON, "incident": str(uuid4())}, "incident"),
    ],
)
def test_status_form_errors_reject_whole_request(
    operator: StaffMember, body: dict[str, Any], field: str
) -> None:
    ticket = company_ticket(operator, "СК Монолит")
    response = bulk(api(operator), [ticket.id], action="status", **body)
    assert response.status_code == 400
    assert field in response.json()
    assert not TicketEvent.objects.exists()
    assert not entries(AuditAction.TICKET_BULK_CHANGED)


def test_ids_limits(operator: StaffMember) -> None:
    client = api(operator)
    form = {"action": "status", "status": "in_progress"}
    assert bulk(client, [], **form).status_code == 400
    assert bulk(client, [uuid4()] * 2, **form).status_code == 400
    assert bulk(client, [uuid4() for _ in range(BULK_LIMIT + 1)], **form).status_code == 400


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.AUDITOR, StaffRole.SALES])
def test_roles_without_ticket_scope_get_403(role: StaffRole, operator: StaffMember) -> None:
    ticket = company_ticket(operator, "СК Монолит")
    response = bulk(api(staff(role)), [ticket.id], action="status", status="in_progress")
    assert response.status_code == 403
    assert str(ticket.number) not in response.content.decode()


def test_foreign_and_missing_tickets_look_the_same(operator: StaffMember) -> None:
    foreign = company_ticket(staff(), "Чужая")
    missing = uuid4()
    response = bulk(api(operator), [foreign.id, missing], action="status", status="in_progress")
    assert response.status_code == 200
    assert response.json()["failed"] == [
        {"id": str(foreign.id), "number": None, "reason": "Обращение не найдено"},
        {"id": str(missing), "number": None, "reason": "Обращение не найдено"},
    ]
    foreign.refresh_from_db()
    assert foreign.status == TicketStatus.NEW


# --- привязка к инциденту и проблеме -------------------------------------------------------


def test_link_incident_moves_to_waiting_staff_and_repeat_is_unchanged(
    operator: StaffMember, lead: StaffMember
) -> None:
    incident = declare(lead)
    first, second = tickets_of(operator, 2)
    client = api(operator)
    response = bulk(client, [first.id, second.id], action="incident", incident=incident["id"])
    assert response.status_code == 200, response.content
    first.refresh_from_db()
    assert (first.status, str(first.incident_id)) == ("waiting_staff", incident["id"])
    assert len(entries(AuditAction.TICKET_CHANGED)) == 2

    again = bulk(client, [first.id], action="incident", incident=incident["id"]).json()
    assert again["done"] == [{"id": str(first.id), "number": first.number, "unchanged": True}]
    # Повтор без изменений — без событий и без записи об обращении, как у одиночного PUT.
    assert len(entries(AuditAction.TICKET_CHANGED)) == 2
    assert entries(AuditAction.TICKET_BULK_CHANGED)[-1].details["done"] == 1


def test_link_incident_refusals_are_per_ticket(operator: StaffMember, lead: StaffMember) -> None:
    incident = declare(lead)
    free, with_problem = tickets_of(operator, 2)
    problem = api(operator).post(PROBLEMS, {"title": "Файлы > 2 ГБ"}, format="json").json()
    api(operator).put(
        f"/api/v1/tickets/{with_problem.id}/problem/", {"problem": problem["id"]}, format="json"
    )
    body = bulk(
        api(operator), [free.id, with_problem.id], action="incident", incident=incident["id"]
    ).json()
    assert [d["id"] for d in body["done"]] == [str(free.id)]
    assert body["failed"][0]["reason"] == "Обращение привязано к проблеме: сначала отвяжите"


def test_ended_incident_refuses_every_ticket(operator: StaffMember, lead: StaffMember) -> None:
    incident = declare(lead)
    api(lead).post(
        f"{INCIDENTS}{incident['id']}/cancel/", {"reason": "Ложная тревога"}, format="json"
    )
    ticket = company_ticket(operator, "СК Монолит")
    body = bulk(api(operator), [ticket.id], action="incident", incident=incident["id"]).json()
    assert body["done"] == []
    assert body["failed"][0]["reason"] == "Инцидент завершён: привязать нельзя"


@pytest.mark.parametrize("action", ["incident", "problem"])
def test_missing_target_is_404_for_whole_request(operator: StaffMember, action: str) -> None:
    ticket = company_ticket(operator, "СК Монолит")
    response = bulk(api(operator), [ticket.id], action=action, **{action: str(uuid4())})
    assert response.status_code == 404
    assert not TicketEvent.objects.exists()
    assert not entries(AuditAction.TICKET_BULK_CHANGED)


def test_link_problem(operator: StaffMember) -> None:
    problem = api(operator).post(PROBLEMS, {"title": "Файлы > 2 ГБ"}, format="json").json()
    ticket = company_ticket(operator, "СК Монолит")
    body = bulk(api(operator), [ticket.id], action="problem", problem=problem["id"]).json()
    assert body["done"][0]["unchanged"] is False
    ticket.refresh_from_db()
    assert str(ticket.problem_id) == problem["id"]
    entry = entries(AuditAction.TICKET_CHANGED)[-1]
    assert entry.details["problem"] == f"P-{problem['number']}"


# --- журнал ---------------------------------------------------------------------------------


def test_journal_one_record_per_ticket_and_one_bulk_record_last(operator: StaffMember) -> None:
    group = tickets_of(operator, 3)
    response = bulk(
        api(operator), [t.id for t in group], action="status", status="waiting_staff",
        waitingNote="Ждём Иванова из ООО Ромашка",
    )  # fmt: skip
    operation = response.json()["operation"]
    changed = entries(AuditAction.TICKET_CHANGED)
    summary = entries(AuditAction.TICKET_BULK_CHANGED)
    assert {e.object_id for e in changed} == {str(t.id) for t in group}
    assert {e.details["bulk"] for e in changed} == {operation}
    assert len(summary) == 1
    assert summary[0].object_id == operation
    assert summary[0].seq > max(e.seq for e in changed)
    assert summary[0].details == {
        "action": "status", "status": "waiting_staff", "selected": 3, "done": 3, "failed": 0,
    }  # fmt: skip
    # Заметка может назвать клиента — в журнал не попадает (#225).
    assert all("Ромашка" not in str(e.details) for e in [*changed, *summary])


@pytest.mark.parametrize("action", ["status", "incident"])
def test_journal_is_written_only_after_every_row_lock(
    operator: StaffMember, lead: StaffMember, action: str
) -> None:
    group = tickets_of(operator, 3)
    ids = sorted((t.id for t in group), reverse=True)
    form: dict[str, Any] = {"status": "in_progress"}
    if action == "incident":
        form = {"incident": declare(lead)["id"]}
    with CaptureQueriesContext(connection) as captured:
        response = bulk(api(operator), ids, action=action, **form)
    assert response.status_code == 200, response.content
    sql = [q["sql"] for q in captured.captured_queries]
    locks = [i for i, q in enumerate(sql) if "FOR UPDATE" in q]
    journal = [i for i, q in enumerate(sql) if "pg_advisory_xact_lock" in q or "support_audit" in q]
    assert locks and journal
    assert max(locks) < min(journal), "журнал пишется до последней блокировки строки"
    # Первая блокировка — все обращения сразу, по возрастанию id (как incidents._deliver).
    first = sql[locks[0]]
    assert '"support_ticket"' in first and 'ORDER BY "support_ticket"."id" ASC' in first
    if action == "incident":
        assert '"support_incident"' in sql[locks[1]]


def test_hundred_tickets_with_journal_chain_fit_two_seconds(operator: StaffMember) -> None:
    group = [company_ticket(operator, "СК Монолит") for _ in range(BULK_LIMIT)]
    started = time.perf_counter()
    response = bulk(
        api(operator), [t.id for t in group], action="status", status="closed",
        closeReason=REASON,
    )  # fmt: skip
    elapsed = time.perf_counter() - started
    assert response.status_code == 200
    assert len(response.json()["done"]) == BULK_LIMIT
    assert len(entries(AuditAction.TICKET_CHANGED)) == BULK_LIMIT
    assert elapsed < 2, f"{elapsed:.2f} с"


def test_schema_describes_bulk(operator: StaffMember) -> None:
    schema = api(operator).get("/api/v1/schema/?format=json").json()
    operation = schema["paths"]["/api/v1/tickets/bulk/"]["post"]
    assert operation["operationId"] == "tickets_bulk"
    result = schema["components"]["schemas"]["BulkResult"]["properties"]
    assert set(result) == {"operation", "done", "failed"}
