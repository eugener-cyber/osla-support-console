"""Обращения в базе: номер, ограничения, действия под блокировкой строки (WP8a, #63)."""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from support import tickets
from support.models import (
    CalendarDayCopy,
    CalendarYear,
    ClientCompany,
    ClientUser,
    StaffMember,
    Ticket,
    TicketMessage,
)
from support.services.routing import DEFAULT_ROUTES
from support.services.tickets import CLOSE_REASONS, TicketRuleError, TicketStatus, TicketType
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

S = TicketStatus
REASON = CLOSE_REASONS[0]
T0 = datetime(2026, 12, 15, 9, tzinfo=UTC)


@pytest.fixture
def author() -> ClientUser:
    return ClientUser.objects.create(
        id=uuid4(),
        full_name="Петров Пётр",
        email="petrov@example.test",
        is_active=True,
        is_blocked=False,
        core_created_at=T0,
    )


@pytest.fixture
def operator() -> StaffMember:
    return StaffMember.objects.create(
        full_name="Оператор", yandex_login="op@osla.example", role=StaffRole.OPERATOR
    )


@pytest.fixture
def make_ticket(author: ClientUser) -> Callable[..., Ticket]:
    company = ClientCompany.objects.create(
        id=uuid4(), name="СК Монолит", type="CUSTOMER", core_created_at=T0, core_updated_at=T0
    )

    def make(**over: Any) -> Ticket:
        fields: dict[str, Any] = {
            "company": company,
            "author": author,
            "subject": "Не загружается файл",
            "type": TicketType.TECHNICAL,
        }
        fields |= over
        fields.setdefault("queue", DEFAULT_ROUTES[fields["type"]])  # очередь — как при создании
        return Ticket.objects.create(**fields)

    return make


def test_numbers_grow_and_blocking_follows_type(make_ticket: Callable[..., Ticket]) -> None:
    first, second = make_ticket(), make_ticket(type=TicketType.BLOCKING)

    assert second.number == first.number + 1
    assert (first.blocking, second.blocking) == (False, True)
    assert str(first) == f"№{first.number} Не загружается файл"


@pytest.mark.parametrize(
    "fields",
    [
        {"status": S.CLOSED},
        {"status": S.NEW, "close_reason": REASON},
        {"status": S.CLOSED, "close_reason": REASON, "rating": 6},
        {"status": S.IN_PROGRESS, "rating": 5},
        {"status": S.RESOLVED, "close_reason": REASON},
        {"status": S.IN_PROGRESS, "resolved_at": T0},
    ],
    ids=[
        "final-without-reason", "reason-while-open", "rating-6", "rating-while-open",
        "final-without-resolved-at", "resolved-at-while-open",
    ],  # fmt: skip
)
def test_database_guards_the_rules(
    make_ticket: Callable[..., Ticket], fields: dict[str, Any]
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        make_ticket(**fields)


def test_message_author_must_match_sender(
    make_ticket: Callable[..., Ticket], author: ClientUser, operator: StaffMember
) -> None:
    ticket = make_ticket()
    for bad in (
        {"sender": "user", "staff": operator},
        {"sender": "operator", "user": author},
        {"sender": "system", "user": author},
        {"sender": "user", "user": author, "text": ""},
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            TicketMessage.objects.create(ticket=ticket, **({"text": "x"} | bad))


def test_operator_flow_to_closure_and_reopen(
    make_ticket: Callable[..., Ticket], author: ClientUser, operator: StaffMember
) -> None:
    ticket = make_ticket()

    first = tickets.operator_reply(ticket.id, operator, "Пришлите снимок экрана")
    tickets.operator_reply(ticket.id, operator, "Ещё вопрос")
    ticket.refresh_from_db()
    assert (ticket.status, ticket.first_responded_at) == (S.IN_PROGRESS, first.created_at)

    tickets.change_status(ticket.id, S.RESOLVED, REASON)
    tickets.rate(ticket.id, author, 4)
    tickets.user_reply(ticket.id, author, "Снова не работает")
    ticket.refresh_from_db()

    assert (ticket.status, ticket.reopened) == (S.IN_PROGRESS, 1)
    assert (ticket.close_reason, ticket.rating) == (None, None)
    assert [m.sender for m in ticket.messages.all()] == ["operator", "operator", "user"]


def test_resolution_time_is_set_once_and_cleared_on_reopen(
    make_ticket: Callable[..., Ticket], author: ClientUser
) -> None:
    ticket = make_ticket(status=S.IN_PROGRESS)

    resolved = tickets.change_status(ticket.id, S.RESOLVED, REASON)
    assert resolved.resolved_at is not None
    closed = tickets.change_status(ticket.id, S.CLOSED, REASON)
    assert closed.resolved_at == resolved.resolved_at

    reopened = make_ticket(status=S.RESOLVED, close_reason=REASON, resolved_at=T0)
    tickets.user_reply(reopened.id, author, "Снова не работает")
    reopened.refresh_from_db()
    assert reopened.resolved_at is None


def test_closing_an_open_ticket_sets_resolution_time(
    make_ticket: Callable[..., Ticket],
) -> None:
    ticket = make_ticket(status=S.WAITING_USER)

    closed = tickets.change_status(ticket.id, S.CLOSED, REASON)

    assert closed.resolved_at is not None


def test_user_reply_to_open_ticket_keeps_status(
    make_ticket: Callable[..., Ticket], author: ClientUser
) -> None:
    for status in (S.NEW, S.IN_PROGRESS):
        ticket = make_ticket(status=status)
        tickets.user_reply(ticket.id, author, "Дополню")
        ticket.refresh_from_db()
        assert (ticket.status, ticket.reopened) == (status, 0)


def test_waiting_user_resumes_on_reply(
    make_ticket: Callable[..., Ticket], author: ClientUser
) -> None:
    ticket = make_ticket(status=S.WAITING_USER)

    tickets.user_reply(ticket.id, author, "Вот снимок")
    ticket.refresh_from_db()

    assert ticket.status == S.IN_PROGRESS


def test_closed_ticket_refuses_replies_and_type_change(
    make_ticket: Callable[..., Ticket], author: ClientUser, operator: StaffMember
) -> None:
    ticket = make_ticket(status=S.CLOSED, close_reason=REASON, resolved_at=T0)

    with pytest.raises(TicketRuleError, match="в новом обращении"):
        tickets.user_reply(ticket.id, author, "Ещё")
    with pytest.raises(TicketRuleError, match="через контакт"):
        tickets.operator_reply(ticket.id, operator, "Ещё")
    with pytest.raises(TicketRuleError, match="тип не меняется"):
        tickets.change_type(ticket.id, TicketType.BLOCKING, lambda t, c: None)
    assert not TicketMessage.objects.exists()


def test_only_the_author_replies_and_rates(
    make_ticket: Callable[..., Ticket], author: ClientUser
) -> None:
    ticket = make_ticket(status=S.RESOLVED, close_reason=REASON, resolved_at=T0)
    stranger = ClientUser.objects.create(
        id=uuid4(), full_name="Чужой", email="x@example.test", is_active=True,
        is_blocked=False, core_created_at=T0,
    )  # fmt: skip

    with pytest.raises(TicketRuleError, match="только автору"):
        tickets.rate(ticket.id, stranger, 5)
    with pytest.raises(TicketRuleError, match="только автору"):
        tickets.user_reply(ticket.id, stranger, "Я тоже")


def test_bad_transition_changes_nothing(make_ticket: Callable[..., Ticket]) -> None:
    ticket = make_ticket()

    with pytest.raises(TicketRuleError):
        tickets.change_status(ticket.id, S.CLOSED, None)
    ticket.refresh_from_db()

    assert (ticket.status, ticket.close_reason) == (S.NEW, None)


def test_type_change_recomputes_due_until_first_response(
    make_ticket: Callable[..., Ticket], operator: StaffMember
) -> None:
    ticket = make_ticket(type=TicketType.PROPOSAL)
    calls: list[tuple[TicketType, datetime]] = []

    def due_for(t: TicketType, created: datetime) -> datetime:
        calls.append((t, created))
        return created + timedelta(hours=1)

    tickets.change_type(ticket.id, TicketType.BLOCKING, due_for, note="Сбой")
    ticket.refresh_from_db()
    assert calls == [(TicketType.BLOCKING, ticket.created_at)]
    assert ticket.first_response_due_at == ticket.created_at + timedelta(hours=1)

    tickets.operator_reply(ticket.id, operator, "Смотрим")
    tickets.change_type(ticket.id, TicketType.PROPOSAL, due_for, note="Идея")
    ticket.refresh_from_db()
    assert len(calls) == 1
    assert ticket.type == TicketType.PROPOSAL


@pytest.mark.parametrize(
    "action",
    [
        lambda t, u, o: tickets.change_status(t.id, S.CLOSED, REASON),
        lambda t, u, o: tickets.change_type(t.id, TicketType.BLOCKING, lambda *_: None),
        lambda t, u, o: tickets.operator_reply(t.id, o, "Смотрим"),
        lambda t, u, o: tickets.user_reply(t.id, u, "Жду"),
        lambda t, u, o: tickets.rate(t.id, u, 5),
    ],
    ids=["status", "type", "operator-reply", "user-reply", "rate"],
)
def test_every_action_reads_the_ticket_for_update(
    make_ticket: Callable[..., Ticket],
    author: ClientUser,
    operator: StaffMember,
    action: Callable[[Ticket, ClientUser, StaffMember], object],
) -> None:
    ticket = make_ticket(status=S.RESOLVED, close_reason=REASON, resolved_at=T0)

    with CaptureQueriesContext(connection) as queries:
        action(ticket, author, operator)

    first_read = next(q["sql"] for q in queries if q["sql"].startswith("SELECT"))
    assert '"support_ticket"' in first_read and first_read.endswith("FOR UPDATE")


def test_app_role_can_create_tickets(make_ticket: Callable[..., Ticket]) -> None:
    """И копировать календарь: таблицы 0006 тоже под правами роли приложения."""
    role = f"support_app_{uuid4().hex[:8]}"
    with connection.cursor() as cursor:
        cursor.execute(f'CREATE ROLE "{role}" NOLOGIN')
    call_command("grant_app_role", role, stdout=io.StringIO())

    with connection.cursor() as cursor:
        cursor.execute(f'SET LOCAL ROLE "{role}"')
        ticket = make_ticket()
        TicketMessage.objects.create(ticket=ticket, sender="system", text="Автоответ")
        CalendarYear.objects.create(year=2027, calendar_id=uuid4(), version=1)
        CalendarDayCopy.objects.create(day=date(2027, 1, 1), is_working=False)
        cursor.execute("RESET ROLE")

    assert Ticket.objects.count() == 1
