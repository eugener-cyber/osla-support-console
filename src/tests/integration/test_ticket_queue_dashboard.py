"""Отбор «Очередь», сроки без чужих тем и переводы на дашборде (#285, П6, ADR-0013, ADR-0025)."""

from __future__ import annotations

from datetime import datetime, timedelta
from itertools import count
from typing import Any
from unittest.mock import patch as patch_object
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from support import tickets as ops
from support.dashboard import build
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    StaffMember,
    Substitution,
    Ticket,
)
from support.queue import overdue
from support.services.tickets import CLOSE_REASONS, DUPLICATE_REASON, TicketStatus, TicketType
from support.services.visibility import StaffRole
from tests.integration.test_applications_service import company_of, staff
from tests.integration.test_contacts import member
from tests.integration.test_ticket_reassign import give
from tests.integration.test_ticket_routing import DAY, away, client_of, new
from tests.integration.test_ticket_transfer import named, patch

pytestmark = pytest.mark.django_db

NOTE = "Не моя тема"
CONSULTATION, TECHNICAL, COMMERCIAL = (
    TicketType.CONSULTATION, TicketType.TECHNICAL, TicketType.COMMERCIAL,
)  # fmt: skip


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
def engineer() -> StaffMember:
    return named("Инженер Пётр", StaffRole.ENGINEER)


@pytest.fixture
def commercial() -> StaffMember:
    return named("Коммерческий Кира", StaffRole.COMMERCIAL)


def page(who: StaffMember, **query: str) -> dict[str, Any]:
    response = client_of(who).get("/api/v1/tickets/", query)
    assert response.status_code == 200, response.content
    body: dict[str, Any] = response.json()
    return body


def shown(who: StaffMember, **query: str) -> set[str]:
    return {row["id"] for row in page(who, **query)["results"]}


def late(ticket: Ticket) -> Ticket:
    """Просрочено и пришло ночью: попадает в оба отбора по сроку."""
    Ticket.objects.filter(pk=ticket.pk).update(
        first_response_due_at=timezone.now() - timedelta(hours=1), arrived_after_hours=True
    )
    return ticket


def dashboard(who: StaffMember) -> dict[str, Any]:
    response = client_of(who).get("/api/v1/dashboard/")
    assert response.status_code == 200, response.content
    body: dict[str, Any] = response.json()
    return body


def overdue_on_dashboard(who: StaffMember) -> set[str]:
    body = dashboard(who)
    rows = {r["link"][-36:] for r in body["attention"] if r["kind"] == "overdue_ticket"}
    assert len(rows) == body["summary"]["overdueTickets"]
    return rows


def move(who: StaffMember, ticket: Ticket, kind: TicketType) -> None:
    response = patch(who, ticket, type=kind.value, transferNote=NOTE)
    assert response.status_code == 200, response.content


def finish(ticket: Ticket, status: TicketStatus = TicketStatus.RESOLVED) -> None:
    ops.change_status(ticket.id, status, CLOSE_REASONS[1])


def row_of(who: StaffMember, member: StaffMember) -> dict[str, Any]:
    rows: list[dict[str, Any]] = dashboard(who)["specialists"]
    return next(row for row in rows if row["id"] == str(member.pk))


# --- отбор «Очередь» ---


def test_queue_filter(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember,
    commercial: StaffMember,
) -> None:  # fmt: skip
    own, technical, money = (late(new(owned, t)) for t in (CONSULTATION, TECHNICAL, COMMERCIAL))
    expected = {"owner": own, "technical": technical, "commercial": money}

    for queue, ticket in expected.items():
        assert shown(lead, queue=queue) == {str(ticket.id)}
        assert page(lead, queue=queue)["counts"]["overdue"] == 1
    assert shown(lead, queue="owner", assignee=str(engineer.pk)) == set()
    assert shown(company_owner_elsewhere(), queue="technical") == set()
    assert client_of(lead).get("/api/v1/tickets/", {"queue": "other"}).status_code == 400
    viewed = AuditEntry.objects.filter(action=AuditAction.TICKET_QUEUE_VIEWED).order_by("seq")[0]
    assert viewed.details["filters"] == {"queue": "owner"}


def company_owner_elsewhere() -> StaffMember:
    other = staff()
    company_of(other)
    return other


# --- сроки аккаунт-менеджера без чужих тем ---


def test_manager_deadlines_exclude_other_queues(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember,
    commercial: StaffMember,
) -> None:  # fmt: skip
    own, technical, money = (late(new(owned, t)) for t in (CONSULTATION, TECHNICAL, COMMERCIAL))
    everything = {str(t.id) for t in (own, technical, money)}

    assert shown(operator) == everything
    counts = page(operator)["counts"]
    for view in ("overdue", "night"):
        assert shown(operator, view=view) == {str(own.id)}
        assert counts[view] == 1
        assert shown(operator, view=view, queue="technical") == {str(technical.id)}
        assert shown(lead, view=view) == everything
        assert shown(engineer, view=view) == everything  # компания видна по его обращению
    assert overdue_on_dashboard(operator) == {str(own.id)}
    assert dashboard(operator)["summary"]["openTickets"] == 3
    assert overdue_on_dashboard(lead) == everything


def test_manager_sees_deadlines_of_own_and_substituted_technical_tickets(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    ticket = late(new(owned, TECHNICAL))
    assert give(lead, ticket, operator).status_code == 200
    substitute = staff()
    away(operator, substitute)

    for person in (operator, substitute):
        assert shown(person, view="overdue") == {str(ticket.id)}
        assert overdue_on_dashboard(person) == {str(ticket.id)}

    # Замещение кончилось, а компания перешла к нему: чужая техническая тема ушла из счётчика.
    now = timezone.now()
    record = Substitution.objects.get()
    record.ends_at = now - timedelta(seconds=1)
    record.save()
    assert shown(substitute, view="overdue") == set()
    assert overdue_on_dashboard(substitute) == set()


def test_deadline_is_overdue_at_its_very_moment(lead: StaffMember, owned: ClientCompany) -> None:
    """Граница одна у списка и дашборда: срок наступил — просрочено."""
    ticket = new(owned, CONSULTATION)
    due = timezone.now()
    Ticket.objects.filter(pk=ticket.pk).update(first_response_due_at=due)

    for moment, expected in ((due, 1), (due - timedelta(microseconds=1), 0)):
        assert Ticket.objects.filter(overdue(moment)).count() == expected
        assert build(lead, moment)["summary"]["overdueTickets"] == expected


def test_manager_norm_row_counts_only_own_tickets(
    operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    late(new(owned, CONSULTATION))
    late(new(owned, TECHNICAL))

    [row] = dashboard(operator)["operators"]

    assert (row["normMet"], row["normTotal"], row["openTickets"]) == (0, 1, 1)


# --- «Переведено в другую очередь» ---


def test_two_of_ten_were_transferred(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember,
    commercial: StaffMember,
) -> None:  # fmt: skip
    """Критерий 17. Даты не подменяются: первое обращение и открывает историю."""
    group = [new(owned, CONSULTATION) for _ in range(9)] + [new(owned, TicketType.BLOCKING)]
    move(operator, group[0], TECHNICAL)
    move(operator, group[9], TECHNICAL)  # та же очередь: не перевод
    move(operator, group[9], COMMERCIAL)

    body = dashboard(lead)["transfers"]

    assert (body["count"], body["total"]) == (2, 10)
    assert datetime.fromisoformat(body["since"]) == group[0].created_at
    assert body["rows"] == [
        {"type": "blocking", "from": "technical", "to": "commercial", "count": 1},
        {"type": "consultation", "from": "owner", "to": "technical", "count": 1},
    ]


def test_what_is_not_a_transfer(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    back_and_forth, manual, solved, closed, duplicate = (new(owned, CONSULTATION) for _ in range(5))
    move(operator, back_and_forth, TECHNICAL)
    move(operator, back_and_forth, CONSULTATION)
    assert give(lead, manual, engineer).status_code == 200
    finish(solved)
    move(operator, solved, TECHNICAL)
    finish(closed, TicketStatus.CLOSED)
    move(operator, duplicate, TECHNICAL)
    finish(duplicate, TicketStatus.CLOSED)
    Ticket.objects.filter(pk=duplicate.pk).update(merged_into=manual, close_reason=DUPLICATE_REASON)

    body = dashboard(lead)["transfers"]

    assert (body["count"], body["total"]) == (1, 4)
    assert body["rows"] == [
        {"type": "consultation", "from": "owner", "to": "technical", "count": 1}
    ]


def clock(moment: datetime) -> Any:
    """История только дописывается: чтобы событие стало давним, оно создаётся в тот момент."""
    return patch_object("django.utils.timezone.now", return_value=moment)


def running_clock(start: datetime) -> Any:
    """Идущие часы: порядок событий одного действия в истории — по времени записи."""
    ticks = count()
    return patch_object(
        "django.utils.timezone.now",
        side_effect=lambda: start + timedelta(microseconds=next(ticks)),
    )


def test_period_and_history_start(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    assert dashboard(lead)["transfers"] == {"since": None, "count": 0, "total": 0, "rows": []}
    now = timezone.now()
    # До П4 событий исполнителя не было: обращение есть, истории нет.
    author = member(owned)
    for days in (40, 20):
        with clock(now - days * DAY):
            old = Ticket.objects.create(
                company=owned, author=author, subject="Давнее", type="consultation",
                assignee=operator, queue="owner",
            )  # fmt: skip
    # Историю открыла ручная передача старого обращения: само оно в счёт не входит.
    start = now - 10 * DAY
    with clock(start):
        assert give(lead, old, engineer).status_code == 200
    new(owned, CONSULTATION)

    body = dashboard(lead)["transfers"]

    assert (body["total"], datetime.fromisoformat(body["since"])) == (1, start)


def test_manual_assignment_of_an_unassigned_ticket_starts_history_at_that_moment(
    lead: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    now = timezone.now()
    with clock(now - 20 * DAY):
        old = Ticket.objects.create(
            company=owned, author=member(owned), subject="Давнее", type="technical",
            queue="technical",
        )  # fmt: skip
    start = now - 10 * DAY
    with clock(start):
        assert give(lead, old, engineer).status_code == 200

    body = dashboard(lead)["transfers"]

    assert (body["total"], datetime.fromisoformat(body["since"])) == (0, start)


def test_long_history_needs_no_start_date(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    now = timezone.now()
    for days in (35, 20):
        with clock(now - days * DAY):
            ticket = new(owned, TECHNICAL)
    move(operator, ticket, CONSULTATION)

    body = dashboard(lead)["transfers"]

    assert (body["count"], body["total"], body["since"]) == (1, 1, None)


# --- строки специалистов ---


def test_specialist_rows(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember,
    commercial: StaffMember,
) -> None:  # fmt: skip
    staff(StaffRole.ENGINEER, is_blocked=True)
    soon = timezone.now() + DAY
    answered, silent, money = new(owned, TECHNICAL), new(owned, TECHNICAL), new(owned, COMMERCIAL)
    Ticket.objects.filter(pk__in=[answered.pk, money.pk]).update(first_response_due_at=soon)
    late(silent)
    ops.operator_reply(answered.id, engineer, "Смотрим")
    ops.operator_reply(money.id, commercial, "Счёт готов")
    finish(answered)
    finish(money)

    rows = dashboard(lead)["specialists"]

    assert rows == [
        {
            "id": str(engineer.pk), "name": "Инженер Пётр", "role": "engineer",
            "received": 2, "normMet": 1, "normTotal": 2, "resolved": 1, "movedAway": 0,
        },
        {
            "id": str(commercial.pk), "name": "Коммерческий Кира", "role": "commercial",
            "received": 1, "normMet": 1, "normTotal": 1, "resolved": 1, "movedAway": 0,
        },
    ]  # fmt: skip


def test_specialist_row_ignores_what_happened_before_the_period(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    now = timezone.now()
    with running_clock(now - 40 * DAY):
        solved, moved = new(owned, TECHNICAL), new(owned, TECHNICAL)
        finish(solved)
        move(lead, moved, CONSULTATION)
    # Срок ответа — в периоде: обращение остаётся в выборке строки.
    Ticket.objects.filter(pk=solved.pk).update(first_response_due_at=now - DAY)
    assert Ticket.objects.get(pk=solved.pk).resolved_at < now - 30 * DAY  # type: ignore[operator]

    row = row_of(lead, engineer)

    assert [row[k] for k in ("received", "normTotal", "resolved", "movedAway")] == [0, 1, 0, 0]


def test_moved_away_counts_tickets_per_person(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    ticket = new(owned, TECHNICAL)
    move(operator, ticket, COMMERCIAL)  # коммерческих нет: исполнителя не стало
    assert Ticket.objects.get(pk=ticket.pk).assignee is None
    assert (row_of(lead, engineer)["received"], row_of(lead, engineer)["movedAway"]) == (1, 1)

    move(operator, ticket, TECHNICAL)  # от никого — снова инженеру
    move(operator, ticket, CONSULTATION)  # второй раз от него же: то же обращение
    assert (row_of(lead, engineer)["received"], row_of(lead, engineer)["movedAway"]) == (1, 1)


def test_moved_away_follows_the_manual_assignee(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    ticket = new(owned, TECHNICAL)
    other = named("Инженер Яков", StaffRole.ENGINEER)
    assert give(lead, ticket, other).status_code == 200
    assert row_of(lead, engineer)["movedAway"] == 0
    commercial = named("Коммерческий Кира", StaffRole.COMMERCIAL)

    move(operator, ticket, COMMERCIAL)
    move(operator, ticket, CONSULTATION)

    moved = {r["name"]: r["movedAway"] for r in dashboard(lead)["specialists"]}
    assert moved == {"Инженер Пётр": 0, "Инженер Яков": 1, commercial.full_name: 1}


def test_manual_handover_after_a_transfer_is_not_moving_away(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    ticket = new(owned, CONSULTATION)
    move(operator, ticket, TECHNICAL)
    other = named("Инженер Яков", StaffRole.ENGINEER)

    assert give(lead, ticket, other).status_code == 200

    assert row_of(lead, engineer)["movedAway"] == 0
    assert row_of(lead, other)["received"] == 1


def test_transfer_to_the_same_person_is_not_received_twice(
    lead: StaffMember, operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    with clock(timezone.now() - 40 * DAY):
        ticket = new(owned, CONSULTATION)
        assert give(lead, ticket, engineer).status_code == 200
    move(operator, ticket, TECHNICAL)  # исполнитель прежний: в событии «было» = «стало»
    assert Ticket.objects.get(pk=ticket.pk).assignee == engineer

    assert row_of(lead, engineer)["received"] == 0


def test_removed_company_is_in_no_column(
    lead: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    ticket = late(new(owned, TECHNICAL))
    finish(ticket)
    ClientCompany.objects.filter(pk=owned.pk).update(removed_at=timezone.now())

    row = row_of(lead, engineer)

    assert [row[k] for k in ("received", "normTotal", "resolved", "movedAway")] == [0, 0, 0, 0]


def test_manager_gets_neither_rows_nor_share(operator: StaffMember, owned: ClientCompany) -> None:
    body = dashboard(operator)

    assert body["specialists"] is None and body["transfers"] is None


def test_query_count_does_not_grow(
    lead: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    def cost() -> int:
        with CaptureQueriesContext(connection) as queries:
            dashboard(lead)
        return len(queries)

    new(owned, TECHNICAL)
    first = cost()
    for number in range(4):
        named(f"Инженер {number} {uuid4()}", StaffRole.ENGINEER)
        new(owned, TECHNICAL)

    assert cost() == first
