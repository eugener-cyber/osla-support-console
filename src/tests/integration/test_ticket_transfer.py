"""Перевод обращения при смене типа (#285, П4, ADR-0025)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from support import tickets
from support.api.tickets import TicketUpdateSerializer
from support.applications import link_application
from support.models import (
    AuditEntry,
    ClientCompany,
    Escalation,
    StaffMember,
    Ticket,
    TicketEvent,
)
from support.routing_rules import change_routes
from support.services.routing import DEFAULT_ROUTES
from support.services.tickets import TicketStatus, TicketType
from support.services.visibility import StaffRole
from support.staff_admin import StaffChanges, update_staff
from support.staffing import assign_company
from tests.integration.test_applications_service import company_of, create, staff
from tests.integration.test_ticket_routing import away, client_of, loaded, new

pytestmark = pytest.mark.django_db

NOTE = "Не входит в систему"


def named(name: str, role: StaffRole = StaffRole.OPERATOR) -> StaffMember:
    """``staff`` даёт всем одно имя, а здесь важно, чьё имя в ответе."""
    who = staff(role)
    who.full_name = name
    who.save(update_fields=["full_name"])
    return who


@pytest.fixture
def operator() -> StaffMember:
    return named("Менеджер Анна")


@pytest.fixture
def owned(operator: StaffMember) -> ClientCompany:
    return company_of(operator)


@pytest.fixture
def engineer() -> StaffMember:
    return named("Инженер Пётр", StaffRole.ENGINEER)


def patch(who: StaffMember, ticket: Ticket, **body: Any) -> Any:
    return client_of(who).patch(f"/api/v1/tickets/{ticket.id}/", body, format="json")


def preview(who: StaffMember, ticket: Ticket, kind: str) -> Any:
    return client_of(who).get(f"/api/v1/tickets/{ticket.id}/transfer/", {"type": kind})


def history(ticket: Ticket) -> list[tuple[str, str, str, str]]:
    return list(
        TicketEvent.objects.filter(ticket=ticket).values_list("kind", "before", "after", "note")
    )


def rules(**changed: str) -> None:
    current = {str(t): str(q) for t, q in DEFAULT_ROUTES.items()}
    change_routes(staff(StaffRole.LEAD), current | changed)


def link(ticket: Ticket, kind: str) -> None:
    body = {
        "problem": {"title": "Не грузятся файлы"},
        "incident": {
            "title": "Сбой входа", "severity": 2, "notice": "Чиним", "template": "Чиним сбой",
        },
    }[kind]  # fmt: skip
    lead = client_of(staff(StaffRole.LEAD))
    created = lead.post(f"/api/v1/{kind}s/", body, format="json").json()
    linked = lead.put(
        f"/api/v1/tickets/{ticket.id}/{kind}/", {f"{kind}": created["id"]}, format="json"
    )
    assert linked.status_code == 200, linked.content


def test_first_assignment_is_in_history(operator: StaffMember, owned: ClientCompany) -> None:
    ticket = new(owned, TicketType.CONSULTATION)

    assert history(ticket) == [("assignee", "", operator.pk.hex, "")]
    assert TicketEvent.objects.get(ticket=ticket).staff is None
    assert history(new(owned, TicketType.TECHNICAL)) == []  # инженеров нет — и события нет


def test_consultation_goes_to_engineer(
    operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    """Критерий 9: исполнитель, история с заметкой и именами, срок — от создания."""
    ticket = new(owned, TicketType.CONSULTATION)

    body = patch(operator, ticket, type="blocking", transferNote=f"  {NOTE} ").json()

    ticket.refresh_from_db()
    assert (ticket.queue, ticket.assignee, ticket.status) == ("technical", engineer, "new")
    assert (body["queue"], body["assigneeId"]) == ("technical", str(engineer.pk))
    assert history(ticket)[1:] == [
        ("type", "consultation", "blocking", ""),
        ("queue", "owner", "technical", ""),
        ("assignee", operator.pk.hex, engineer.pk.hex, NOTE),
    ]
    last = body["history"][-1]
    assert (last["before"], last["after"]) == (operator.full_name, engineer.full_name)
    assert last["staffName"] == operator.full_name
    entry = AuditEntry.objects.filter(action="ticket_changed").latest("seq")
    assert entry.details == {
        "type": "blocking",
        "queue": {"from": "owner", "to": "technical"},
        "assignee": {"from": str(operator.pk), "to": str(engineer.pk)},
    }


@pytest.mark.parametrize("note", [{}, {"transferNote": ""}, {"transferNote": "   "}])
def test_transfer_without_note_leaves_no_trace(
    note: dict[str, str], operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    """Критерий 10."""
    ticket = new(owned, TicketType.CONSULTATION)
    before = history(ticket)

    response = patch(operator, ticket, type="technical", **note)

    assert response.status_code == 400
    assert response.json()["detail"] == "Укажите, почему обращение передаётся"
    due = ticket.first_response_due_at
    ticket.refresh_from_db()
    assert (ticket.type, ticket.queue, ticket.assignee) == ("consultation", "owner", operator)
    assert ticket.first_response_due_at == due and history(ticket) == before
    assert not AuditEntry.objects.filter(action="ticket_changed").exists()


def test_same_queue_keeps_assignee(engineer: StaffMember, owned: ClientCompany) -> None:
    """Критерий 11; заметка без перевода остаётся в событии «Тип»."""
    ticket = new(owned, TicketType.TECHNICAL)
    staff(StaffRole.ENGINEER)  # менее загружен, но выбора нет

    body = patch(engineer, ticket, type="blocking", transferNote="Срочно").json()

    assert body["assigneeId"] == str(engineer.pk)
    assert history(ticket)[1:] == [("type", "technical", "blocking", "Срочно")]


@pytest.mark.parametrize("kind", ["problem", "incident"])
def test_linked_ticket_does_not_go_to_commercial(
    kind: str, operator: StaffMember, owned: ClientCompany
) -> None:
    """Критерий 12: отказ и при сохранении, и в предпросмотре; в другие очереди — можно."""
    ticket = new(owned, TicketType.CONSULTATION)
    link(ticket, kind)

    refused = [
        patch(operator, ticket, type="commercial", transferNote=NOTE),
        preview(operator, ticket, "commercial"),
    ]

    for response in refused:
        assert response.status_code == 400
        assert response.json()["detail"] == "Сначала отвяжите обращение от проблемы или инцидента"
    moved = patch(operator, ticket, type="technical", transferNote=NOTE).json()
    assert moved["queue"] == "technical" and moved[kind] is not None


def test_linked_ticket_changes_type_inside_commercial(
    operator: StaffMember, owned: ClientCompany
) -> None:
    """В коммерческую очередь ведут два типа: смена внутри неё — не передача, отказа нет."""
    rules(proposal="commercial")
    ticket = new(owned, TicketType.CONSULTATION)
    link(ticket, "problem")
    Ticket.objects.filter(pk=ticket.pk).update(type="commercial", queue="commercial")

    assert patch(operator, ticket, type="proposal").status_code == 200


def test_note_is_kept_without_any_assignee(operator: StaffMember, owned: ClientCompany) -> None:
    """Исполнителя нет ни до, ни после: событие с заметкой всё равно есть."""
    ticket = new(owned, TicketType.TECHNICAL)

    patch(operator, ticket, type="commercial", transferNote=NOTE)

    assert history(ticket)[-1] == ("assignee", "", "", NOTE)


def test_back_to_the_account_manager(
    operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    """Инженер передал обращение и потерял компанию; с эскалацией — не потерял бы."""
    ticket = new(owned, TicketType.TECHNICAL)
    company = f"/api/v1/companies/{owned.id}/"
    assert client_of(engineer).get(company).status_code == 200

    body = patch(engineer, ticket, type="consultation", transferNote=NOTE).json()

    assert body["assigneeId"] == str(operator.pk)
    assert client_of(engineer).get(company).status_code == 404
    assert client_of(engineer).get(f"/api/v1/tickets/{ticket.id}/").status_code == 404
    assert patch(engineer, ticket, status="resolved").status_code == 404


def test_escalation_keeps_access(owned: ClientCompany, engineer: StaffMember) -> None:
    ticket = new(owned, TicketType.TECHNICAL)
    now = timezone.now()
    Escalation.objects.create(
        company_id=owned.id, engineer=engineer, opened_by=staff(StaffRole.LEAD),
        opened_at=now, due_at=now + timedelta(days=5),
    )  # fmt: skip

    patch(engineer, ticket, type="consultation", transferNote=NOTE)

    assert client_of(engineer).get(f"/api/v1/tickets/{ticket.id}/").status_code == 200


def test_assignee_is_chosen_for_the_moment_of_transfer(
    operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    """Обращение старое, а отсутствует инженер сейчас: берёт замещающий.

    Замещающий загружен больше: выбор на дату создания всегда отдал бы обращение инженеру."""
    ticket = new(owned, TicketType.CONSULTATION)
    Ticket.objects.filter(pk=ticket.pk).update(created_at=timezone.now() - timedelta(days=30))
    substitute = named("Инженер Ольга", StaffRole.ENGINEER)
    loaded(substitute, owned, 1)
    away(engineer, substitute)

    assert preview(operator, ticket, "technical").json()["assigneeName"] == substitute.full_name
    body = patch(operator, ticket, type="technical", transferNote=NOTE).json()

    assert body["assigneeId"] == str(substitute.pk)


def test_preview_writes_nothing(
    operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    ticket = new(owned, TicketType.CONSULTATION)
    before, entries = history(ticket), AuditEntry.objects.count()

    with CaptureQueriesContext(connection) as queries:
        body = preview(operator, ticket, "technical").json()

    assert body == {"moves": True, "queue": "technical", "assigneeName": engineer.full_name}
    assert not any("advisory" in q["sql"] or "FOR UPDATE" in q["sql"] for q in queries)
    ticket.refresh_from_db()
    assert ticket.queue == "owner" and history(ticket) == before
    assert AuditEntry.objects.count() == entries


def test_preview_of_same_queue_and_without_candidates(
    operator: StaffMember, owned: ClientCompany
) -> None:
    ticket = new(owned, TicketType.CONSULTATION)

    same = preview(operator, ticket, "proposal").json()
    nobody = preview(operator, ticket, "commercial").json()

    assert same == {"moves": False, "queue": "owner", "assigneeName": operator.full_name}
    assert nobody == {"moves": True, "queue": "commercial", "assigneeName": None}


def test_preview_refusals(operator: StaffMember, owned: ClientCompany) -> None:
    ticket = new(owned, TicketType.CONSULTATION)

    assert preview(staff(), ticket, "technical").status_code == 404
    assert preview(staff(StaffRole.COMMERCIAL), ticket, "technical").status_code == 404
    assert preview(operator, ticket, "unknown").status_code == 400
    patch(operator, ticket, status="closed", closeReason="Дана инструкция")
    closed = preview(operator, ticket, "technical")
    assert closed.status_code == 400 and "закрыто" in closed.json()["detail"]


def test_unchanged_type_never_transfers(
    operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    """Правила с тех пор сменились: тот же тип обращение не переводит, заметка — отказ."""
    ticket = new(owned, TicketType.CONSULTATION)
    rules(consultation="technical")

    assert preview(operator, ticket, "consultation").json()["moves"] is False
    assert patch(operator, ticket, type="consultation").json()["assigneeId"] == str(operator.pk)
    noted = patch(operator, ticket, type="consultation", transferNote=NOTE)

    assert noted.status_code == 400 and noted.json()["detail"] == "Обращение уже этого типа"


def test_rules_changed_after_preview(
    operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    ticket = new(owned, TicketType.CONSULTATION)
    rules(proposal="technical")

    stale = patch(operator, ticket, type="proposal", transferQueue="owner")

    assert stale.status_code == 400 and "Правила очередей изменились" in stale.json()["detail"]
    fresh = patch(operator, ticket, type="proposal", transferNote=NOTE, transferQueue="technical")
    assert fresh.json()["assigneeId"] == str(engineer.pk)


def test_transfer_fields_need_a_type(operator: StaffMember, owned: ClientCompany) -> None:
    ticket = new(owned, TicketType.CONSULTATION)

    alone = patch(operator, ticket, status="in_progress", transferNote=NOTE)

    assert alone.status_code == 400 and "вместе с типом" in str(alone.json())
    long = patch(operator, ticket, type="technical", transferNote="а" * 301)
    assert long.status_code == 400


def test_type_and_status_together(
    operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    ticket = new(owned, TicketType.CONSULTATION)

    body = patch(
        operator, ticket, type="technical", transferNote=NOTE,
        status="resolved", closeReason="Дана инструкция",
    ).json()  # fmt: skip

    assert (body["status"], body["assigneeId"]) == ("resolved", str(engineer.pk))


def test_access_is_checked_again_under_the_lock(
    owned: ClientCompany, engineer: StaffMember, mocker: Any
) -> None:
    """Пока запрос инженера разбирался, обращение передали: изменить его уже нельзя."""
    ticket = new(owned, TicketType.TECHNICAL)
    original = TicketUpdateSerializer.is_valid

    def transferred_meanwhile(self: Any, **kwargs: Any) -> bool:
        tickets.change_type(ticket.id, TicketType.CONSULTATION, lambda *_: None, note=NOTE)
        return original(self, **kwargs)

    mocker.patch.object(TicketUpdateSerializer, "is_valid", transferred_meanwhile)

    assert patch(engineer, ticket, status="in_progress").status_code == 404
    ticket.refresh_from_db()
    assert ticket.status == TicketStatus.NEW


def test_company_handover_is_in_history(operator: StaffMember, owned: ClientCompany) -> None:
    ticket, lead, successor = new(owned, TicketType.CONSULTATION), staff(StaffRole.LEAD), staff()

    assign_company(lead, owned.id, successor.pk)

    event = TicketEvent.objects.filter(ticket=ticket).last()
    assert event is not None and event.staff == lead
    assert history(ticket)[-1] == ("assignee", operator.pk.hex, successor.pk.hex, "")


def test_linked_application_is_in_history(operator: StaffMember, owned: ClientCompany) -> None:
    """Чужую компанию связывает руководитель: он и есть автор, а не новый исполнитель."""
    ticket, lead, successor = new(owned, TicketType.CONSULTATION), staff(StaffRole.LEAD), staff()
    app = create(by=successor)

    link_application(app.pk, owned.id, lead)

    event = TicketEvent.objects.filter(ticket=ticket).last()
    assert event is not None and event.staff == lead
    assert history(ticket)[-1] == ("assignee", operator.pk.hex, successor.pk.hex, "")


def test_role_change_is_in_history(operator: StaffMember, owned: ClientCompany) -> None:
    """Автор — администратор, а не тот, чью роль меняют."""
    ticket, admin = new(owned, TicketType.CONSULTATION), staff(StaffRole.ADMIN)
    ClientCompany.objects.filter(pk=owned.pk).update(removed_at=timezone.now())

    update_staff(admin, operator.pk, StaffChanges(role="engineer"))

    event = TicketEvent.objects.filter(ticket=ticket).last()
    assert event is not None and event.staff == admin
    assert history(ticket)[-1] == ("assignee", operator.pk.hex, "", "")


def test_names_in_history_cost_one_query(
    operator: StaffMember, owned: ClientCompany, engineer: StaffMember
) -> None:
    ticket = new(owned, TicketType.CONSULTATION)

    def cost() -> int:
        with CaptureQueriesContext(connection) as queries:
            assert client_of(operator).get(f"/api/v1/tickets/{ticket.id}/").status_code == 200
        return len(queries)

    def there_and_back() -> None:
        for kind in ("technical", "consultation"):
            assert patch(operator, ticket, type=kind, transferNote=NOTE).status_code == 200

    there_and_back()
    first = cost()
    there_and_back()
    there_and_back()

    assert cost() == first
