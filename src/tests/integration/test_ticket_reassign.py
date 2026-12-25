"""Ручное переназначение обращения руководителем (#285, П5, ADR-0025)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from support.api.tickets import TicketAssigneeSerializer
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    CompanyAssignment,
    StaffMember,
    Substitution,
    Ticket,
)
from support.scope import scope_for
from support.services.tickets import TicketStatus, TicketType
from support.services.visibility import StaffRole, can_see
from support.tickets import BULK_LIMIT
from tests.integration.test_applications_service import company_of, staff
from tests.integration.test_contacts import member
from tests.integration.test_ticket_routing import DAY, away, client_of, new
from tests.integration.test_ticket_transfer import history, link, named, patch

pytestmark = pytest.mark.django_db

NOTE = "Клиент просил другого специалиста"
ASSIGNEES = "/api/v1/tickets/assignees/"
NOT_OWNER = "Компания за этим сотрудником не закреплена: передайте компанию"


@pytest.fixture
def lead() -> StaffMember:
    return named("Руководитель", StaffRole.LEAD)


@pytest.fixture
def operator() -> StaffMember:
    return named("Менеджер Анна")


@pytest.fixture
def owned(operator: StaffMember) -> ClientCompany:
    return company_of(operator)


@pytest.fixture
def commercial() -> StaffMember:
    return named("Коммерческий Кира", StaffRole.COMMERCIAL)


def give(who: StaffMember, ticket: Ticket, to: Any, **body: Any) -> Any:
    target = str(getattr(to, "pk", to))
    return client_of(who).put(
        f"/api/v1/tickets/{ticket.id}/assignee/", {"assignee": target, **body}, format="json"
    )


def give_all(who: StaffMember, tickets: list[Ticket], to: Any, **body: Any) -> Any:
    form = {"ids": [str(t.id) for t in tickets], "action": "assignee", "assignee": str(to.pk)}
    return client_of(who).post("/api/v1/tickets/bulk/", form | body, format="json")


def changes() -> list[dict[str, Any]]:
    entries = AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED).order_by("seq")
    return [e.details for e in entries if e.details and e.details.get("reason") == "manual"]


def test_lead_hands_a_ticket_to_the_commercial_specialist(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, commercial: StaffMember
) -> None:
    """Критерий 13: исполнитель сменился, остальное прежнее; след в истории и журнале."""
    ticket = new(owned, TicketType.CONSULTATION)

    body = give(lead, ticket, commercial, assigneeNote=f" {NOTE} ").json()

    assert body["assigneeId"] == str(commercial.pk)
    assert (body["type"], body["queue"], body["status"]) == ("consultation", "owner", "new")
    due = ticket.first_response_due_at
    ticket.refresh_from_db()
    assert ticket.first_response_due_at == due
    assert history(ticket)[1:] == [("assignee", operator.pk.hex, commercial.pk.hex, NOTE)]
    last = body["history"][-1]
    assert (last["before"], last["after"]) == (operator.full_name, commercial.full_name)
    assert last["staffName"] == lead.full_name
    assert changes() == [
        {"assignee": {"from": str(operator.pk), "to": str(commercial.pk)}, "reason": "manual"}
    ]
    assert client_of(commercial).get(f"/api/v1/tickets/{ticket.id}/").status_code == 200


@pytest.mark.parametrize("role", [r for r in StaffRole if r is not StaffRole.LEAD])
def test_only_lead_reassigns(
    role: StaffRole, owned: ClientCompany, operator: StaffMember, commercial: StaffMember
) -> None:
    """Критерий 14: даже владелец компании получает 403, одиночно и группой."""
    ticket = new(owned, TicketType.CONSULTATION)
    who = operator if role is StaffRole.OPERATOR else staff(role)

    with CaptureQueriesContext(connection) as captured:
        single, group = give(who, ticket, commercial), give_all(who, [ticket], commercial)

    assert (single.status_code, group.status_code) == (403, 403)
    assert single.json()["detail"] == "Исполнителя меняет руководитель"
    # Отказ — до общих замков: посторонний не задерживает заявки.
    assert not any("pg_advisory_xact_lock" in q["sql"] for q in captured.captured_queries)
    ticket.refresh_from_db()
    assert ticket.assignee == operator


@pytest.mark.parametrize(
    "loss", [{"role": StaffRole.OPERATOR}, {"is_blocked": True, "blocked_at": timezone.now()}]
)
def test_lead_loses_the_right_during_the_request(
    loss: dict[str, Any],
    lead: StaffMember,
    owned: ClientCompany,
    commercial: StaffMember,
    mocker: Any,
) -> None:
    ticket = new(owned, TicketType.CONSULTATION)
    original = TicketAssigneeSerializer.is_valid

    def loses_meanwhile(self: Any, **kwargs: Any) -> bool:
        fresh = StaffMember.objects.get(pk=lead.pk)
        for name, value in loss.items():
            setattr(fresh, name, value)
        fresh.save()
        return original(self, **kwargs)

    mocker.patch.object(TicketAssigneeSerializer, "is_valid", loses_meanwhile)

    assert give(lead, ticket, commercial).status_code == 403
    assert changes() == []


def test_access_follows_the_assignee(lead: StaffMember, owned: ClientCompany) -> None:
    first, second = staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER)
    ticket = new(owned, TicketType.TECHNICAL)
    old, fresh = (first, second) if ticket.assignee == first else (second, first)
    card = f"/api/v1/companies/{owned.id}/"
    assert client_of(old).get(card).status_code == 200

    give(lead, ticket, fresh)

    assert client_of(old).get(card).status_code == 404
    assert client_of(fresh).get(card).status_code == 200


def test_resolved_ticket_reopens_at_the_new_assignee(
    lead: StaffMember, owned: ClientCompany, commercial: StaffMember
) -> None:
    ticket = new(owned, TicketType.CONSULTATION)
    patch(lead, ticket, status="resolved", closeReason="Дана инструкция")

    assert give(lead, ticket, commercial).status_code == 200

    card = f"/api/v1/tickets/{ticket.id}/"
    assert client_of(commercial).get(card).status_code == 404
    Ticket.objects.filter(pk=ticket.pk).update(
        status=TicketStatus.IN_PROGRESS, close_reason=None, resolved_at=None
    )
    assert client_of(commercial).get(card).status_code == 200


def test_same_queue_type_change_keeps_the_manual_assignee(
    lead: StaffMember, owned: ClientCompany, commercial: StaffMember
) -> None:
    ticket = new(owned, TicketType.CONSULTATION)
    give(lead, ticket, commercial)

    assert patch(lead, ticket, type="proposal").json()["assigneeId"] == str(commercial.pk)


def test_unassigned_and_blocked_assignee_are_replaced(
    lead: StaffMember, owned: ClientCompany
) -> None:
    ticket = new(owned, TicketType.TECHNICAL)  # инженеров нет
    assert ticket.assignee is None
    engineer, other = staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER)

    give(lead, ticket, engineer)
    engineer.is_blocked, engineer.blocked_at = True, timezone.now()
    engineer.save()
    give(lead, ticket, other)

    assert history(ticket) == [
        ("assignee", "", engineer.pk.hex, ""),
        ("assignee", engineer.pk.hex, other.pk.hex, ""),
    ]
    assert changes()[0]["assignee"] == {"from": None, "to": str(engineer.pk)}


def test_same_assignee_changes_nothing(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany
) -> None:
    ticket = new(owned, TicketType.CONSULTATION)
    before = history(ticket)

    assert give(lead, ticket, operator).status_code == 200
    noted = give(lead, ticket, operator, assigneeNote=NOTE)

    assert noted.status_code == 400 and "уже у этого" in noted.json()["detail"]
    assert history(ticket) == before and changes() == []


def _closed(ticket: Ticket) -> None:
    Ticket.objects.filter(pk=ticket.pk).update(
        status=TicketStatus.CLOSED, close_reason="Дана инструкция", resolved_at=timezone.now()
    )


@pytest.mark.parametrize(
    ("spoil", "role", "text"),
    [
        (_closed, StaffRole.ENGINEER, "Обращение закрыто: исполнитель не меняется"),
        (lambda t: link(t, "problem"), StaffRole.COMMERCIAL, "Сначала отвяжите обращение"),
        (lambda t: link(t, "incident"), StaffRole.COMMERCIAL, "Сначала отвяжите обращение"),
        (lambda t: None, StaffRole.OPERATOR, NOT_OWNER),
        (lambda t: None, StaffRole.LEAD, "Нужен действующий"),
        (lambda t: None, StaffRole.ADMIN, "Нужен действующий"),
    ],
)
def test_refusal_leaves_no_trace(
    spoil: Callable[[Ticket], None], role: StaffRole, text: str,
    lead: StaffMember, operator: StaffMember, owned: ClientCompany,
) -> None:  # fmt: skip
    ticket = new(owned, TicketType.CONSULTATION)
    spoil(ticket)
    before = history(ticket)

    response = give(lead, ticket, staff(role), assigneeNote=NOTE)

    assert response.status_code == 400 and text in response.json()["detail"]
    ticket.refresh_from_db()
    assert ticket.assignee == operator
    assert history(ticket) == before and changes() == []


def test_wrong_requests(lead: StaffMember, owned: ClientCompany, commercial: StaffMember) -> None:
    ticket = new(owned, TicketType.CONSULTATION)

    assert give(lead, ticket, uuid4()).status_code == 400
    assert give(lead, ticket, "не-uuid").status_code == 400
    assert give(lead, ticket, commercial, assigneeNote="а" * 301).status_code == 400
    ticket.pk = uuid4()
    assert give(lead, ticket, commercial).status_code == 404


def test_list_matches_what_saving_accepts(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, commercial: StaffMember
) -> None:
    """Список с ``ticket`` — ровно те, кого примет сохранение; для аккаунт-менеджеров это те,
    кто видит компанию."""
    substitute, stranger = staff(), staff()
    away(operator, substitute)
    blocked = staff(StaffRole.ENGINEER, is_blocked=True)
    people = [
        lead, operator, commercial, substitute, stranger, blocked,
        staff(StaffRole.ENGINEER), staff(StaffRole.ADMIN), staff(StaffRole.AUDITOR),
        staff(StaffRole.SALES),
    ]  # fmt: skip
    free, linked = new(owned, TicketType.CONSULTATION), new(owned, TicketType.CONSULTATION)
    link(linked, "problem")

    for ticket in (free, linked):
        rows = client_of(lead).get(ASSIGNEES, {"ticket": str(ticket.id)}).json()
        listed = {row["id"] for row in rows}
        accepted = {str(p.pk) for p in people if give(lead, ticket, p).status_code == 200}
        assert listed == accepted
        assert (str(commercial.pk) in listed) is (ticket is free)

    now = timezone.now()
    for person in (operator, substitute, stranger):
        sees = can_see(scope_for(person, now), owned.id)
        assert (give(lead, free, person).status_code == 200) is sees


def test_manager_outside_the_period_is_refused(lead: StaffMember, operator: StaffMember) -> None:
    """Сроки замещений и закреплений — те же, что у области видимости: иначе обращение получит
    тот, кто его не откроет."""
    now = timezone.now()
    company = company_of(operator, ends_at=now + DAY)
    ticket = new(company, TicketType.CONSULTATION)
    ended, future, cancelled, next_owner = staff(), staff(), staff(), staff()
    for substitute, starts_at, ends_at, cancelled_at in (
        (ended, now - 3 * DAY, now - 2 * DAY, None),
        (future, now + DAY, now + 2 * DAY, None),
        (cancelled, now - DAY, now + DAY / 2, now - DAY),
    ):
        Substitution.objects.create(
            absent=operator, substitute=substitute,
            starts_at=starts_at, ends_at=ends_at, cancelled_at=cancelled_at,
        )  # fmt: skip
    CompanyAssignment.objects.create(
        company_id=company.id, operator=next_owner, starts_at=now + DAY
    )

    for person in (ended, future, cancelled, next_owner):
        assert not can_see(scope_for(person, timezone.now()), company.id)
        assert give(lead, ticket, person).json() == {"detail": NOT_OWNER}


def test_list_by_ticket_errors_and_closed(lead: StaffMember, owned: ClientCompany) -> None:
    ticket = new(owned, TicketType.CONSULTATION)
    _closed(ticket)

    def get(value: Any) -> Any:
        return client_of(lead).get(ASSIGNEES, {"ticket": str(value)})

    assert get(ticket.id).json() == []
    assert get(uuid4()).status_code == 404
    assert get("не-uuid").status_code == 400
    assert client_of(staff()).get(ASSIGNEES, {"ticket": str(ticket.id)}).status_code == 403


def test_list_cost_does_not_grow_with_staff(lead: StaffMember, owned: ClientCompany) -> None:
    ticket = new(owned, TicketType.CONSULTATION)

    def cost() -> int:
        with CaptureQueriesContext(connection) as queries:
            assert client_of(lead).get(ASSIGNEES, {"ticket": str(ticket.id)}).status_code == 200
        return len(queries)

    first = cost()
    for _ in range(5):
        staff()
        staff(StaffRole.ENGINEER)

    assert cost() == first


def test_group_is_partly_done(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, commercial: StaffMember
) -> None:
    """У каждого свой прежний исполнитель в журнале; заметки в журнале нет."""
    engineer = staff(StaffRole.ENGINEER)
    moved, technical = new(owned, TicketType.CONSULTATION), new(owned, TicketType.TECHNICAL)
    already, closed = new(owned, TicketType.COMMERCIAL), new(owned, TicketType.CONSULTATION)
    assert already.assignee == commercial
    _closed(closed)
    missing = Ticket(id=uuid4())

    body = give_all(
        lead, [moved, technical, already, closed, missing], commercial, assigneeNote=NOTE
    ).json()

    assert [(r["id"], r["unchanged"]) for r in body["done"]] == [
        (str(moved.id), False), (str(technical.id), False), (str(already.id), True),
    ]  # fmt: skip
    assert [(r["number"], r["reason"]) for r in body["failed"]] == [
        (closed.number, "Обращение закрыто: исполнитель не меняется"),
        (None, "Обращение не найдено"),
    ]
    assert [c["assignee"]["from"] for c in changes()[:2]] == [str(operator.pk), str(engineer.pk)]
    assert history(moved)[-1][3] == NOTE and history(already)[-1][3] == ""
    summary = AuditEntry.objects.get(action=AuditAction.TICKET_BULK_CHANGED).details
    assert summary == {
        "action": "assignee", "assignee": {"to": str(commercial.pk)}, "reason": "manual",
        "selected": 5, "done": 3, "failed": 2,
    }  # fmt: skip
    assert not any(NOTE in str(e.details) for e in AuditEntry.objects.all())


def test_group_refuses_unfit_employee_as_a_whole(lead: StaffMember, owned: ClientCompany) -> None:
    ticket = new(owned, TicketType.CONSULTATION)

    response = give_all(lead, [ticket], staff(StaffRole.ENGINEER, is_blocked=True))

    assert response.status_code == 400 and "Нужен действующий" in response.json()["detail"]
    assert not AuditEntry.objects.filter(action=AuditAction.TICKET_BULK_CHANGED).exists()


def test_shared_locks_come_before_tickets(
    lead: StaffMember, owned: ClientCompany, commercial: StaffMember
) -> None:
    """Обратный порядок — взаимная блокировка с передачей компании (ревью плана, Б2)."""
    ticket, other = new(owned, TicketType.CONSULTATION), new(owned, TicketType.CONSULTATION)

    calls: list[Callable[[], Any]] = [
        lambda: give(lead, ticket, commercial),
        lambda: give_all(lead, [other], commercial),
    ]
    for call in calls:
        with CaptureQueriesContext(connection) as captured:
            assert call().status_code == 200
        sql = [q["sql"] for q in captured.captured_queries]
        locks = [i for i, q in enumerate(sql) if "pg_advisory_xact_lock" in q]
        rows = [i for i, q in enumerate(sql) if "FOR UPDATE" in q and '"support_ticket"' in q]
        assert locks[1] < rows[0] and max(rows) < locks[2]


def test_hundred_tickets_fit_two_seconds(
    lead: StaffMember, owned: ClientCompany, commercial: StaffMember
) -> None:
    """Группа держит общие замки: столько же ждут заявки, в том числе с сайта."""
    author = member(owned)
    group = [
        Ticket.objects.create(company=owned, author=author, subject="Вопрос", type="consultation")
        for _ in range(BULK_LIMIT)
    ]

    started = time.perf_counter()
    body = give_all(lead, group, commercial).json()
    elapsed = time.perf_counter() - started

    assert len(body["done"]) == BULK_LIMIT
    assert elapsed < 2, f"{elapsed:.2f} с"
