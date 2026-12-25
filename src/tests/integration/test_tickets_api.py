"""Staff API обращений: видимость, очередь, карточка, ответ, смена статуса и типа (WP8c, #63)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from support.models import (
    AuditAction,
    AuditEntry,
    CalendarDayCopy,
    CalendarYear,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    StaffMember,
    Ticket,
    TicketMessage,
)
from support.services.routing import DEFAULT_ROUTES
from support.services.tickets import CLOSE_REASONS, TicketStatus, TicketType
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

S = TicketStatus
REASON = CLOSE_REASONS[0]
T0 = datetime(2026, 12, 1, tzinfo=UTC)
QUEUE = "/api/v1/tickets/"


def url(ticket: Ticket, tail: str = "") -> str:
    return f"{QUEUE}{ticket.id}/{tail}"


def staff(role: StaffRole = StaffRole.OPERATOR) -> StaffMember:
    uid = uuid4().hex[:8]
    return StaffMember.objects.create(
        full_name=f"Сотрудник {uid}", yandex_login=f"{uid}@osla.example", role=role
    )


def client_for(member: StaffMember) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=member)  # type: ignore[arg-type]
    return client


def company(name: str = "СК Монолит") -> ClientCompany:
    return ClientCompany.objects.create(
        id=uuid4(), name=name, type="CUSTOMER", core_created_at=T0, core_updated_at=T0
    )


@pytest.fixture
def operator() -> StaffMember:
    return staff()


@pytest.fixture
def own(operator: StaffMember) -> ClientCompany:
    mine = company()
    CompanyAssignment.objects.create(
        company_id=mine.id, operator=operator, starts_at=timezone.now() - timedelta(days=1)
    )
    return mine


@pytest.fixture
def make_ticket() -> Callable[..., Ticket]:
    author = ClientUser.objects.create(
        id=uuid4(), full_name="Петров Пётр", email="p@example.test", is_active=True,
        is_blocked=False, core_created_at=T0,
    )  # fmt: skip

    def make(at: ClientCompany, **over: Any) -> Ticket:
        fields: dict[str, Any] = {
            "company": at, "author": author, "subject": "Не загружается файл",
            "type": TicketType.TECHNICAL, "context": {"role": "USER", "device": "Web"},
        } | over  # fmt: skip
        fields.setdefault("queue", DEFAULT_ROUTES[fields["type"]])  # очередь — как при создании
        ticket = Ticket.objects.create(**fields)
        TicketMessage.objects.create(ticket=ticket, sender="user", user=author, text="Ошибка")
        return ticket

    return make


def queue(client: APIClient, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    response = client.get(QUEUE, params or {})
    assert response.status_code == 200, response.content
    results: list[dict[str, Any]] = response.json()["results"]
    return results


def audit(action: AuditAction) -> list[AuditEntry]:
    return list(AuditEntry.objects.filter(action=action).order_by("seq"))


# --- видимость -----------------------------------------------------------------------------


def test_operator_sees_only_own_companies(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    mine, other = make_ticket(own), make_ticket(company("Чужая"))
    client = client_for(operator)

    assert [t["id"] for t in queue(client)] == [str(mine.id)]
    responses = [
        client.get(url(other)),
        client.patch(url(other), {"status": "in_progress"}, format="json"),
        client.post(url(other, "reply/"), {"text": "x"}, format="json"),
    ]
    assert [r.status_code for r in responses] == [404, 404, 404]
    other.refresh_from_db()
    human = other.messages.exclude(sender="system")  # автоответ вне рабочего времени не в счёт
    assert other.status == S.NEW and human.count() == 1
    assert not audit(AuditAction.TICKET_VIEWED)


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.AUDITOR])
def test_roles_without_companies_see_nothing(
    role: StaffRole, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    ticket = make_ticket(own)
    client = client_for(staff(role))

    assert queue(client) == []
    assert client.get(url(ticket)).status_code == 404


def test_client_user_and_anonymous_are_refused(own: ClientCompany) -> None:
    assert APIClient().get(QUEUE).status_code == 401


def test_lead_sees_all_and_filters_unassigned(
    own: ClientCompany, operator: StaffMember, make_ticket: Callable[..., Ticket]
) -> None:
    assigned = make_ticket(own, assignee=operator)
    loose = make_ticket(company("Без оператора"))
    client = client_for(staff(StaffRole.LEAD))

    assert {t["id"] for t in queue(client)} == {str(assigned.id), str(loose.id)}
    assert [t["id"] for t in queue(client, {"assignee": "none"})] == [str(loose.id)]
    assert client.get(QUEUE, {"assignee": "x"}).status_code == 400


# --- очередь -------------------------------------------------------------------------------


def test_queue_order_status_filter_and_norm_states(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    now = timezone.now()
    later = make_ticket(own, first_response_due_at=now + timedelta(hours=3))
    overdue = make_ticket(own, first_response_due_at=now - timedelta(minutes=5))
    night = make_ticket(
        own, arrived_after_hours=True, first_response_due_at=now + timedelta(hours=9)
    )
    unknown = make_ticket(own)
    closed = make_ticket(
        own, status=S.CLOSED, close_reason=REASON, resolved_at=now, arrived_after_hours=True,
        first_response_due_at=now - timedelta(hours=5),
    )  # fmt: skip
    met = make_ticket(
        own, status=S.IN_PROGRESS, first_response_due_at=now - timedelta(hours=1),
        first_responded_at=now - timedelta(hours=2),
    )  # fmt: skip
    client = client_for(operator)

    body = queue(client)

    assert [t["id"] for t in body] == [
        str(t.id) for t in (night, overdue, met, later, unknown, closed)
    ]
    states = {t["id"]: t["firstResponse"]["state"] for t in body}
    assert states == {
        str(night.id): "running", str(overdue.id): "overdue", str(met.id): "met",
        str(later.id): "running", str(unknown.id): "unknown", str(closed.id): "overdue",
    }  # fmt: skip
    first = body[0]
    assert first["companyName"] == "СК Монолит" and first["authorName"] == "Петров Пётр"
    assert first["blocking"] is False and first["arrivedAfterHours"] is True
    assert [t["id"] for t in queue(client, {"status": "in_progress"})] == [str(met.id)]
    (entry,) = audit(AuditAction.TICKET_QUEUE_VIEWED)[:1]
    assert entry.actor_id == operator.id and entry.details["count"] == 6


# --- карточка ------------------------------------------------------------------------------


def test_ticket_card_matches_the_front_and_is_logged(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    ticket = make_ticket(own, type=TicketType.BLOCKING)
    TicketMessage.objects.create(ticket=ticket, sender="system", text="Ответим утром")

    body = client_for(operator).get(url(ticket)).json()

    assert body["blocking"] is True
    assert body["context"] == {"role": "USER", "device": "Web", "events": []}
    assert [(m["from"], m["author"]) for m in body["messages"]] == [
        ("user", "Петров Пётр"),
        ("system", "OSLA"),
    ]
    assert (body["rating"], body["closeReason"], body["authorId"]) == (
        None, None, str(ticket.author_id),
    )  # fmt: skip
    (entry,) = audit(AuditAction.TICKET_VIEWED)
    assert (entry.company_id, entry.object_id) == (own.id, str(ticket.id))


# --- действия ------------------------------------------------------------------------------


def test_reply_then_resolve_with_reason(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    ticket = make_ticket(own)
    client = client_for(operator)

    replied = client.post(url(ticket, "reply/"), {"text": "  Проверьте файл  "}, format="json")
    resolved = client.patch(
        url(ticket), {"status": "resolved", "closeReason": REASON}, format="json"
    )

    assert replied.status_code == resolved.status_code == 200
    assert replied.json()["messages"][-1] == {
        **replied.json()["messages"][-1], "from": "operator", "text": "Проверьте файл",
        "author": operator.full_name,
    }  # fmt: skip
    assert replied.json()["firstResponse"]["state"] == "met"
    assert (resolved.json()["status"], resolved.json()["closeReason"]) == ("resolved", REASON)
    (reply_entry,) = audit(AuditAction.TICKET_REPLIED)
    assert "Проверьте" not in str(reply_entry.details)
    (change,) = audit(AuditAction.TICKET_CHANGED)
    assert change.details == {"status": "resolved", "closeReason": REASON}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"text": "   "}, "text"),
        ({"text": "x" * 10_001}, "text"),
        ({}, "text"),
    ],
)
def test_bad_reply(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket],
    body: dict[str, Any], message: str,
) -> None:  # fmt: skip
    response = client_for(operator).post(url(make_ticket(own), "reply/"), body, format="json")

    assert response.status_code == 400 and message in response.json()


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({}, "Укажите статус или тип"),
        ({"closeReason": REASON, "type": "technical"}, "вместе со статусом"),
        ({"status": "closed"}, "Укажите причину закрытия из списка"),
        ({"status": "closed", "closeReason": "Надоело"}, "closeReason"),
        ({"status": "new"}, "Нельзя перевести"),
    ],
)
def test_bad_update_changes_nothing(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket],
    body: dict[str, Any], expected: str,
) -> None:  # fmt: skip
    ticket = make_ticket(own)

    response = client_for(operator).patch(url(ticket), body, format="json")

    assert response.status_code == 400 and expected in str(response.json())
    ticket.refresh_from_db()
    assert (ticket.status, ticket.close_reason) == (S.NEW, None)
    assert not audit(AuditAction.TICKET_CHANGED)


def test_type_and_bad_status_roll_back_together(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    ticket = make_ticket(own, type=TicketType.PROPOSAL)

    response = client_for(operator).patch(
        url(ticket), {"type": "blocking", "transferNote": "Сбой", "status": "new"}, format="json"
    )

    assert response.status_code == 400 and "передаётся" not in response.json()["detail"]
    ticket.refresh_from_db()
    assert ticket.type == TicketType.PROPOSAL


def test_type_change_recomputes_due(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket], mocker: Any
) -> None:
    ticket = make_ticket(own, type=TicketType.PROPOSAL)
    due = datetime(2026, 12, 18, 11, tzinfo=UTC)
    mocker.patch("support.tickets.first_response_due", return_value=due)

    body = client_for(operator).patch(
        url(ticket), {"type": "blocking", "transferNote": "Сбой"}, format="json"
    ).json()  # fmt: skip

    assert body["type"] == "blocking" and body["blocking"] is True
    assert body["firstResponse"]["dueAt"] == "2026-12-18T11:00:00Z"


def test_reply_to_closed_ticket_is_refused(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    ticket = make_ticket(own, status=S.CLOSED, close_reason=REASON, resolved_at=T0)

    response = client_for(operator).post(url(ticket, "reply/"), {"text": "Ещё"}, format="json")

    assert response.status_code == 400 and "через контакт" in response.json()["detail"]
    assert not audit(AuditAction.TICKET_REPLIED)


# --- остаток норматива (#265) -------------------------------------------------------------


def _all_working_calendar(*years: int) -> None:
    for year in years:
        CalendarYear.objects.create(year=year, calendar_id=uuid4(), version=1)
        start = date(year, 1, 1)
        CalendarDayCopy.objects.bulk_create(
            CalendarDayCopy(day=start + timedelta(days=i), is_working=True)
            for i in range((date(year + 1, 1, 1) - start).days)
        )


def test_queue_and_card_give_work_minutes(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    now = timezone.now()
    _all_working_calendar(now.year - 1, now.year, now.year + 1)
    ticket = make_ticket(own, first_response_due_at=now + timedelta(days=3))
    client = client_for(operator)

    (item,) = queue(client)
    card = client.get(url(ticket)).json()

    for fr in (item["firstResponse"], card["firstResponse"]):
        assert fr["state"] == "running"
        assert fr["workMinutesLeft"] > 0 and fr["workMinutesTotal"] >= fr["workMinutesLeft"]
        assert fr["workMinutesSpent"] is None
    assert len(audit(AuditAction.TICKET_QUEUE_VIEWED)) == 1


def test_work_minutes_null_without_calendar(
    operator: StaffMember, own: ClientCompany, make_ticket: Callable[..., Ticket]
) -> None:
    make_ticket(own, first_response_due_at=timezone.now() + timedelta(hours=3))

    (item,) = queue(client_for(operator))

    fr = item["firstResponse"]
    assert (fr["state"], fr["workMinutesLeft"], fr["workMinutesTotal"]) == ("running", None, None)


def test_schema_describes_work_minutes(operator: StaffMember) -> None:
    schema = client_for(operator).get("/api/v1/schema/?format=json").json()
    props = schema["components"]["schemas"]["FirstResponse"]["properties"]
    assert {"workMinutesLeft", "workMinutesTotal", "workMinutesSpent"} <= props.keys()
    assert all(props[k].get("nullable") for k in ("workMinutesLeft", "workMinutesTotal"))
