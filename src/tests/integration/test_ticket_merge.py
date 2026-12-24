"""Объединение дублей обращений одного клиента и его отмена (#277, ADR-0024)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from support import dashboard, tickets
from support.models import (
    AuditAction,
    AuditEntry,
    ClientUser,
    CompanyMembership,
    Problem,
    StaffMember,
    Ticket,
    TicketEvent,
    TicketMessage,
)
from support.notifications import tasks
from support.services.tickets import (
    CLOSE_REASONS,
    DUPLICATE_REASON,
    TicketRuleError,
    TicketStatus,
    TicketType,
)
from support.services.visibility import StaffRole
from tests.integration.test_client_tickets_api import jwt_client
from tests.integration.test_problems import api, company_ticket, staff

pytestmark = pytest.mark.django_db

BULK = "/api/v1/tickets/bulk/"
S = TicketStatus


def unmerge_url(ticket: Ticket) -> str:
    return f"/api/v1/tickets/{ticket.id}/unmerge/"


@pytest.fixture
def operator() -> StaffMember:
    return staff()


@pytest.fixture
def lead() -> StaffMember:
    return staff(StaffRole.LEAD)


@pytest.fixture
def delays(mocker: MockerFixture) -> dict[str, Any]:
    return {
        "in_app": mocker.patch.object(tasks.send_in_app, "delay"),
        "email": mocker.patch.object(tasks.send_email, "delay"),
    }


def same_author(main: Ticket, count: int, subject: str = "Повтор") -> list[Ticket]:
    """Ещё ``count`` обращений того же автора в той же компании."""
    made = []
    for _ in range(count):
        ticket = Ticket.objects.create(
            company=main.company, author=main.author, subject=subject,
            type=TicketType.TECHNICAL, context={},
        )  # fmt: skip
        TicketMessage.objects.create(ticket=ticket, sender="user", user=main.author, text="Снова")
        made.append(ticket)
    return made


def merge(client: APIClient, main: Ticket, dups: list[Any]) -> Any:
    return client.post(
        BULK,
        {"ids": [str(getattr(d, "id", d)) for d in dups], "action": "merge", "main": str(main.id)},
        format="json",
    )


def visible_all(_: object) -> bool:
    return True


def fresh(ticket: Ticket) -> Ticket:
    return Ticket.objects.get(id=ticket.id)


# --- сервис ------------------------------------------------------------------------------


def test_merge_closes_duplicates_and_links_them(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    first, second = same_author(main, 2)
    with transaction.atomic():
        merged = tickets.merge_tickets(main.id, [first.id, second.id], operator, visible_all)
    assert [d.number for d in merged.result.done] == [first.number, second.number]
    assert merged.result.failed == []
    for dup in (first, second):
        dup = fresh(dup)
        assert (dup.status, dup.close_reason, dup.merged_into_id) == (
            S.CLOSED, DUPLICATE_REASON, main.id,
        )  # fmt: skip
        assert dup.resolved_at is not None
        kinds = list(dup.events.order_by("created_at").values_list("kind", "before", "after"))
        assert kinds == [("merge", "", f"#{main.number}"), ("status", "new", "closed")]
    main = fresh(main)
    assert main.status == S.NEW
    assert set(main.events.values_list("kind", "after")) == {
        ("merge", f"+#{first.number}"), ("merge", f"+#{second.number}"),
    }  # fmt: skip
    assert merged.message is not None
    assert merged.message.ticket_id == main.id
    assert merged.message.sender == TicketMessage.Sender.SYSTEM
    assert f"№{first.number}, №{second.number}" in merged.message.text
    # Системное сообщение — не первый ответ: норматив основного идёт дальше.
    assert main.first_responded_at is None
    # Сообщения дублей остаются в своих обращениях.
    assert first.messages.count() == 1 and main.messages.count() == 2


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        ("other_author", "Другой автор"),
        ("resolved", "Решённое или закрытое"),
        ("closed", "Решённое или закрытое"),
        ("main_of_others", "уже присоединены другие"),
        ("other_problem", "сначала отвяжите"),
        ("problem_without_main", "сначала отвяжите"),
    ],
)
def test_merge_refusals(operator: StaffMember, prepare: str, reason: str) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    if prepare == "other_author":
        other = ClientUser.objects.create(
            id=uuid4(), full_name="Иванов", email="i@example.test", is_active=True,
            is_blocked=False, core_created_at=timezone.now(),
        )  # fmt: skip
        Ticket.objects.filter(id=dup.id).update(author=other)
    elif prepare in ("resolved", "closed"):
        Ticket.objects.filter(id=dup.id).update(
            status=prepare, close_reason=CLOSE_REASONS[0], resolved_at=timezone.now()
        )
    elif prepare == "main_of_others":
        (child,) = same_author(main, 1)
        with transaction.atomic():
            tickets.merge_tickets(dup.id, [child.id], operator, visible_all)
    else:
        problem = Problem.objects.create(title="Сбой загрузки", author=operator)
        Ticket.objects.filter(id=dup.id).update(problem=problem)
        if prepare == "other_problem":
            elsewhere = Problem.objects.create(title="Другое", author=operator)
            Ticket.objects.filter(id=main.id).update(problem=elsewhere)
    with transaction.atomic():
        merged = tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    assert merged.result.done == [] and merged.message is None
    (failed,) = merged.result.failed
    assert failed.number == dup.number and reason in failed.reason
    assert fresh(dup).merged_into_id is None


def test_same_problem_as_main_is_merged(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    problem = Problem.objects.create(title="Сбой загрузки", author=operator)
    Ticket.objects.filter(id__in=[main.id, dup.id]).update(problem=problem)
    with transaction.atomic():
        merged = tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    assert len(merged.result.done) == 1


def test_partial_success_keeps_the_rest(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    good, bad = same_author(main, 2)
    Ticket.objects.filter(id=bad.id).update(
        status=S.RESOLVED, close_reason=CLOSE_REASONS[0], resolved_at=timezone.now()
    )
    with transaction.atomic():
        merged = tickets.merge_tickets(main.id, [good.id, bad.id], operator, visible_all)
    assert [d.ticket_id for d in merged.result.done] == [good.id]
    assert [f.ticket_id for f in merged.result.failed] == [bad.id]
    assert fresh(bad).close_reason == CLOSE_REASONS[0]  # исходная причина не затёрта


@pytest.mark.parametrize("state", ["resolved", "closed", "invisible"])
def test_unusable_main_refuses_whole_request(operator: StaffMember, state: str) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    if state != "invisible":
        Ticket.objects.filter(id=main.id).update(
            status=state, close_reason=CLOSE_REASONS[0], resolved_at=timezone.now()
        )
    with pytest.raises(TicketRuleError), transaction.atomic():
        tickets.merge_tickets(main.id, [dup.id], operator, lambda _: state != "invisible")
    assert fresh(dup).status == S.NEW


def test_lock_order_is_by_id(operator: StaffMember, mocker: MockerFixture) -> None:
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    main = company_ticket(operator, "Монолит")
    dups = same_author(main, 3)
    with CaptureQueriesContext(connection) as queries, transaction.atomic():
        tickets.merge_tickets(main.id, [d.id for d in reversed(dups)], operator, visible_all)
    first_lock = next(q["sql"] for q in queries if "FOR UPDATE" in q["sql"])
    assert "ORDER BY" in first_lock and '"support_ticket"."id" ASC' in first_lock


def test_constraint_requires_closed_duplicate(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    with pytest.raises(IntegrityError), transaction.atomic():
        Ticket.objects.filter(id=dup.id).update(merged_into=main)
    with pytest.raises(IntegrityError), transaction.atomic():
        Ticket.objects.filter(id=dup.id).update(
            status=S.CLOSED, close_reason=DUPLICATE_REASON, resolved_at=timezone.now(),
            merged_into=dup,
        )  # fmt: skip


def test_unmerge_returns_duplicate_to_work(operator: StaffMember, lead: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    with transaction.atomic():
        tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    unmerged = tickets.unmerge_ticket(dup.id, lead)
    assert unmerged.main.id == main.id
    dup = fresh(dup)
    assert (dup.status, dup.close_reason, dup.resolved_at, dup.merged_into_id, dup.rating) == (
        S.IN_PROGRESS, None, None, None, None,
    )  # fmt: skip
    assert list(dup.events.order_by("created_at").values_list("kind", "before", "after"))[-2:] == [
        ("merge", f"#{main.number}", ""),
        ("status", "closed", "in_progress"),
    ]
    assert main.events.filter(kind="merge", before=f"+#{dup.number}", after="").exists()
    assert main.messages.filter(sender="system", text__contains="отсоединено").exists()


def test_unmerge_only_merged(operator: StaffMember, lead: StaffMember) -> None:
    ticket = company_ticket(operator, "Монолит")
    Ticket.objects.filter(id=ticket.id).update(
        status=S.CLOSED, close_reason=DUPLICATE_REASON, resolved_at=timezone.now()
    )
    with pytest.raises(TicketRuleError, match="не объединено"):
        tickets.unmerge_ticket(ticket.id, lead)


# --- API сотрудников ----------------------------------------------------------------------


def test_bulk_merge_api_journal_and_card(
    operator: StaffMember,
    delays: dict[str, Any],
    django_capture_on_commit_callbacks: Callable[..., Any],
) -> None:
    main = company_ticket(operator, "Монолит")
    first, second = same_author(main, 2)
    with django_capture_on_commit_callbacks(execute=True):
        response = merge(api(operator), main, [first, second])
    assert response.status_code == 200, response.content
    body = response.json()
    assert [d["number"] for d in body["done"]] == [first.number, second.number]
    changed = AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED)
    assert {e.object_id: e.details for e in changed} == {
        str(first.id): {"merged_into": main.number, "bulk": body["operation"]},
        str(second.id): {"merged_into": main.number, "bulk": body["operation"]},
        str(main.id): {"merged": [first.number, second.number], "bulk": body["operation"]},
    }
    (summary,) = AuditEntry.objects.filter(action=AuditAction.TICKET_BULK_CHANGED)
    assert summary.details == {
        "action": "merge", "main": main.number, "selected": 2, "done": 2, "failed": 0,
    }  # fmt: skip
    # Одно письмо и одно уведомление на операцию — по системному сообщению основного.
    message = TicketMessage.objects.get(ticket=main, sender="system")
    for channel in ("in_app", "email"):
        delays[channel].assert_called_once_with("merge", str(message.id))
    card = api(operator).get(f"/api/v1/tickets/{main.id}/").json()
    assert card["mergedInto"] is None
    assert card["merged"] == [
        {"id": str(t.id), "number": t.number, "subject": t.subject} for t in (first, second)
    ]
    dup_card = api(operator).get(f"/api/v1/tickets/{first.id}/").json()
    assert dup_card["mergedInto"] == {"id": str(main.id), "number": main.number}
    assert dup_card["history"][0]["kind"] == "merge"


def test_no_notice_when_nothing_merged(
    operator: StaffMember,
    delays: dict[str, Any],
    django_capture_on_commit_callbacks: Callable[..., Any],
) -> None:
    main = company_ticket(operator, "Монолит")
    other = company_ticket(operator, "Другая")
    with django_capture_on_commit_callbacks(execute=True):
        response = merge(api(operator), main, [other])
    assert response.status_code == 200
    assert response.json()["done"] == []
    delays["email"].assert_not_called()


def test_merge_notice_text(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    with transaction.atomic():
        merged = tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    assert merged.message is not None
    notice = tasks._notice(tasks.Kind.MERGE, str(merged.message.id))
    assert notice.recipient_id == main.author_id
    assert notice.title == f"Ваши обращения объединены в №{main.number}"
    assert f"№{dup.number}" in notice.text and notice.data == {"ticket_id": str(main.id)}


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"action": "merge"}, "main"),
        ({"action": "merge", "main": "SELF"}, "main"),
        ({"action": "merge", "main": "SELF", "status": "closed"}, "status"),
    ],
)
def test_bulk_merge_form_errors(operator: StaffMember, body: dict[str, Any], field: str) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    if body.get("main") == "SELF":
        body = body | {"main": str(dup.id)}
    response = api(operator).post(BULK, {"ids": [str(dup.id)], **body}, format="json")
    assert response.status_code == 400
    assert field in response.json()


def test_bulk_merge_closed_main_is_400(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    Ticket.objects.filter(id=main.id).update(
        status=S.CLOSED, close_reason=CLOSE_REASONS[0], resolved_at=timezone.now()
    )
    response = merge(api(operator), main, [dup])
    assert response.status_code == 400
    assert "Основное обращение" in response.json()["detail"]
    assert not AuditEntry.objects.filter(action=AuditAction.TICKET_BULK_CHANGED).exists()


def test_other_operator_cannot_merge_foreign(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    response = merge(api(staff()), main, [dup])
    assert response.status_code == 400
    assert fresh(dup).merged_into_id is None


@pytest.mark.parametrize("role", [StaffRole.OPERATOR, StaffRole.ENGINEER])
def test_unmerge_only_lead(operator: StaffMember, role: StaffRole) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    with transaction.atomic():
        tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    assert api(operator).post(unmerge_url(dup)).status_code == 403
    assert api(staff(role)).post(unmerge_url(dup)).status_code == 403


def test_unmerge_api(operator: StaffMember, lead: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    with transaction.atomic():
        tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    response = api(lead).post(unmerge_url(dup))
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "in_progress"
    assert response.json()["mergedInto"] is None
    details = {
        e.object_id: e.details for e in AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED)
    }
    assert details == {
        str(dup.id): {"unmerged_from": main.number}, str(main.id): {"unmerged": dup.number},
    }  # fmt: skip
    again = api(lead).post(unmerge_url(dup))
    assert again.status_code == 400


# --- клиентский API -----------------------------------------------------------------------


def client_of(ticket: Ticket) -> APIClient:
    CompanyMembership.objects.get_or_create(
        company_id=ticket.company_id, user=ticket.author,
        defaults={"type": "USER", "core_created_at": timezone.now(),
                  "core_updated_at": timezone.now()},
    )  # fmt: skip
    return jwt_client(ticket.author_id, ticket.company_id)


def test_client_sees_merge_and_cannot_reply_or_rate(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    with transaction.atomic():
        tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    client = client_of(main)
    base = "/api/v1/client/tickets/"
    shown = client.get(f"{base}{dup.id}/").json()
    assert shown["status"] == "closed" and shown["closeReason"] == DUPLICATE_REASON
    assert shown["mergedInto"] == {"id": str(main.id), "number": main.number}
    listed = {row["id"]: row for row in client.get(base).json()}
    assert listed[str(dup.id)]["mergedInto"]["number"] == main.number
    assert listed[str(main.id)]["mergedInto"] is None
    reply = client.post(f"{base}{dup.id}/reply/", {"text": "Ну что?"}, format="json")
    assert reply.status_code == 400
    assert reply.json()["detail"] == f"Обращение объединено с №{main.number}: напишите в нём"
    rating = client.post(f"{base}{dup.id}/rating/", {"value": 5}, format="json")
    assert rating.status_code == 400 and f"№{main.number}" in rating.json()["detail"]
    lead_view = client.get(f"{base}{main.id}/").json()
    system = [m for m in lead_view["messages"] if f"№{dup.number}" in m["text"]]
    assert len(system) == 1 and system[0]["mine"] is False


# --- отчёты и счётчики --------------------------------------------------------------------


def test_dashboard_ignores_merged_duplicates(operator: StaffMember, lead: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    Ticket.objects.filter(id=main.id).update(assignee=operator)
    now = timezone.now()
    before = dashboard.build(lead, now)
    answered, silent = same_author(main, 2)
    Ticket.objects.filter(id__in=[answered.id, silent.id]).update(
        assignee=operator, first_response_due_at=now, first_responded_at=None
    )
    Ticket.objects.filter(id=answered.id).update(first_responded_at=now)
    with transaction.atomic():
        tickets.merge_tickets(main.id, [answered.id, silent.id], operator, visible_all)
    after = dashboard.build(lead, now)
    assert after["operators"] == before["operators"]
    assert after["summary"] == before["summary"]
    # historySince — время первого события истории вообще: появилось с событиями объединения.
    after["quality"].pop("historySince"), before["quality"].pop("historySince")
    assert after["quality"] == before["quality"]


def test_queue_views_skip_merged(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    Ticket.objects.filter(id=dup.id).update(
        first_response_due_at=timezone.now(), arrived_after_hours=True, assignee=operator
    )
    with transaction.atomic():
        tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    counts = api(operator).get("/api/v1/tickets/").json()["counts"]
    for view in ("overdue", "night", "mine"):
        ids = [
            r["id"] for r in api(operator).get(f"/api/v1/tickets/?view={view}").json()["results"]
        ]
        assert str(dup.id) not in ids
    assert counts["overdue"] == 0 and counts["night"] == 0


def test_problem_counts_skip_merged(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    problem = Problem.objects.create(title="Сбой загрузки", author=operator)
    Ticket.objects.filter(id__in=[main.id, dup.id]).update(problem=problem)
    with transaction.atomic():
        tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    card = api(operator).get(f"/api/v1/problems/{problem.id}/").json()
    assert card["ticketCount"] == 1
    assert card["hiddenTickets"] == 0
    assert [t["id"] for t in card["tickets"]] == [str(main.id)]
    listed = api(operator).get("/api/v1/problems/").json()
    rows = listed["results"] if isinstance(listed, dict) else listed
    assert [r["ticketCount"] for r in rows if r["id"] == str(problem.id)] == [1]


def test_contacts_mark_merged(operator: StaffMember) -> None:
    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    with transaction.atomic():
        tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    body = api(operator).get(f"/api/v1/companies/{main.company_id}/contacts/").json()
    marks = {t["id"]: t["mergedInto"] for t in body["tickets"]}
    assert marks == {str(main.id): None, str(dup.id): main.number}


def test_merge_event_in_schema(operator: StaffMember) -> None:
    schema = api(staff(StaffRole.LEAD)).get("/api/v1/schema/?format=json").json()
    assert "/api/v1/tickets/{ticket_id}/unmerge/" in schema["paths"]
    assert "merge" in str(schema["components"]["schemas"])
    assert TicketEvent.Kind.MERGE.value == "merge"


def test_incident_counts_skip_merged(operator: StaffMember, lead: StaffMember) -> None:
    from support.models import Incident

    main = company_ticket(operator, "Монолит")
    (dup,) = same_author(main, 1)
    incident = Incident.objects.create(
        severity=2, title="Не открываются файлы", notice="Файлы недоступны.", declared_by=lead
    )
    Ticket.objects.filter(id__in=[main.id, dup.id]).update(incident=incident)
    with transaction.atomic():
        tickets.merge_tickets(main.id, [dup.id], operator, visible_all)
    card = api(lead).get(f"/api/v1/incidents/{incident.id}/").json()
    assert card["ticketCount"] == 1 and card["hiddenTickets"] == 0
