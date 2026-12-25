"""Раздел продукта у обращения, справочник разделов и история обращения (#224)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from support import tickets
from support.audit import acting_as
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    ProductSection,
    StaffMember,
    Ticket,
    TicketEvent,
    TicketMessage,
)
from support.models.audit import AuditBypassError
from support.services.tickets import CLOSE_REASONS, TicketStatus, TicketType
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

SECTIONS = "/api/v1/product-sections/"


def staff(role: StaffRole = StaffRole.OPERATOR) -> StaffMember:
    uid = uuid4().hex[:8]
    return StaffMember.objects.create(
        full_name=f"Сотрудник {uid}", yandex_login=f"{uid}@osla.example", role=role
    )


def api(member: StaffMember) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=member)  # type: ignore[arg-type]
    return client


@pytest.fixture
def operator() -> StaffMember:
    return staff()


@pytest.fixture
def ticket(operator: StaffMember) -> Ticket:
    now = timezone.now()
    company = ClientCompany.objects.create(
        id=uuid4(), name="СК Монолит", type="CUSTOMER", core_created_at=now, core_updated_at=now
    )
    CompanyAssignment.objects.create(
        company_id=company.id, operator=operator, starts_at=now - timedelta(days=1)
    )
    author = ClientUser.objects.create(
        id=uuid4(), full_name="Петров Пётр", email="p@example.test", is_active=True,
        is_blocked=False, core_created_at=now,
    )  # fmt: skip
    made = Ticket.objects.create(
        company=company, author=author, subject="Не открывается папка",
        type=TicketType.TECHNICAL, queue="technical", context={},
    )  # fmt: skip
    TicketMessage.objects.create(ticket=made, sender="user", user=author, text="Ошибка")
    return made


def put_section(client: APIClient, ticket: Ticket, code: str | None) -> Any:
    return client.put(f"/api/v1/tickets/{ticket.id}/section/", {"section": code}, format="json")


def test_seeded_sections_are_listed_to_any_staff() -> None:
    response = api(staff(StaffRole.ENGINEER)).get(SECTIONS)

    assert response.status_code == 200
    codes = [row["code"] for row in response.json()]
    assert codes[:4] == ["disk", "cde", "tasks", "messenger"]
    assert codes[-1] == "other"
    assert str(ProductSection.objects.get(code="cde")) == "СОД"


def test_operator_sets_section_history_and_audit(operator: StaffMember, ticket: Ticket) -> None:
    client = api(operator)

    response = put_section(client, ticket, "disk")

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["section"] == {"code": "disk", "name": "Диск"}
    assert body["history"][-1] | {"at": None} == {
        "at": None, "kind": "section", "before": "", "after": "disk",
        "staffName": operator.full_name, "note": "",
    }  # fmt: skip
    entry = AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED).latest("seq")
    assert entry.details == {"section": "disk"}
    assert put_section(client, ticket, None).json()["section"] is None
    assert TicketEvent.objects.filter(ticket=ticket, kind="section").count() == 2


def test_same_section_twice_writes_one_event(operator: StaffMember, ticket: Ticket) -> None:
    put_section(api(operator), ticket, "cde")
    put_section(api(operator), ticket, "cde")

    assert TicketEvent.objects.filter(ticket=ticket).count() == 1


def test_foreign_ticket_is_404_and_unknown_section_400(ticket: Ticket) -> None:
    assert put_section(api(staff()), ticket, "disk").status_code == 404
    response = put_section(api(staff(StaffRole.LEAD)), ticket, "nope")
    assert response.status_code == 400
    assert response.json()["detail"] == "Такого раздела нет или он скрыт"


def test_hidden_section_stays_but_cannot_be_chosen(operator: StaffMember, ticket: Ticket) -> None:
    put_section(api(operator), ticket, "billing")
    admin = api(staff(StaffRole.ADMIN))
    assert admin.patch(f"{SECTIONS}billing/", {"active": False}, format="json").status_code == 200

    other = Ticket.objects.create(
        company=ticket.company, author=ticket.author, subject="Счёт", type=TicketType.COMMERCIAL
    )
    assert put_section(api(operator), other, "billing").status_code == 400
    assert put_section(api(operator), ticket, "billing").status_code == 200
    queue = api(operator).get("/api/v1/tickets/", {"section": "billing"}).json()
    assert [row["id"] for row in queue["results"]] == [str(ticket.id)]
    without = api(operator).get("/api/v1/tickets/", {"section": "none"}).json()
    assert [row["id"] for row in without["results"]] == [str(other.id)]


def test_admin_manages_the_directory_others_cannot() -> None:
    admin = api(staff(StaffRole.ADMIN))
    admin.default_format = "json"

    made = admin.post(SECTIONS, {"code": "lms", "name": "Обучение", "position": 75})
    assert made.status_code == 201, made.content
    renamed = admin.patch(f"{SECTIONS}lms/", {"name": "Академия", "code": "academy"})
    assert renamed.json() == {"code": "lms", "name": "Академия", "position": 75, "active": True}
    assert admin.post(SECTIONS, {"code": "lms", "name": "Ещё"}).json() == {
        "code": "Раздел с таким кодом уже есть"
    }
    assert "name" in admin.post(SECTIONS, {"code": "lms2", "name": "Диск"}).json()
    form = admin.post(SECTIONS, {"code": "f", "name": "Ф"}, format="multipart")
    assert form.status_code == 415
    assert admin.patch(f"{SECTIONS}missing/", {"active": False}).status_code == 404
    entry = AuditEntry.objects.filter(action=AuditAction.SECTION_CHANGED).latest("seq")
    assert entry.details == {"op": "updated", "fields": ["name"]}
    for role in (StaffRole.LEAD, StaffRole.OPERATOR, StaffRole.AUDITOR):
        client = api(staff(role))
        client.default_format = "json"
        assert client.post(SECTIONS, {"code": "x", "name": "X"}).status_code == 403
        assert client.patch(f"{SECTIONS}lms/", {"active": False}).status_code == 403


def test_race_on_duplicate_name_is_400(monkeypatch: pytest.MonkeyPatch) -> None:
    from django.db import IntegrityError

    def clash(*_: object, **__: object) -> None:
        raise IntegrityError("duplicate")

    monkeypatch.setattr(ProductSection, "save", clash)
    response = api(staff(StaffRole.ADMIN)).post(
        SECTIONS, {"code": "new", "name": "Новый"}, format="json"
    )

    assert response.status_code == 400


def test_status_type_and_replies_write_history(
    operator: StaffMember, ticket: Ticket, make_due: Callable[..., Any] = lambda *_: None
) -> None:
    with acting_as(operator):
        tickets.operator_reply(ticket.id, operator, "Смотрим")
        tickets.change_type(ticket.id, TicketType.BLOCKING, make_due, operator)
        tickets.change_status(ticket.id, TicketStatus.RESOLVED, CLOSE_REASONS[0], operator)
    tickets.user_reply(ticket.id, ticket.author, "Не помогло")

    rows = list(TicketEvent.objects.filter(ticket=ticket).values_list("kind", "before", "after"))
    assert rows == [
        ("status", "new", "in_progress"),
        ("type", "technical", "blocking"),
        ("status", "in_progress", "resolved"),
        ("status", "resolved", "in_progress"),
    ]
    assert TicketEvent.objects.filter(ticket=ticket).last().staff is None  # type: ignore[union-attr]


def test_history_is_append_only(operator: StaffMember, ticket: Ticket) -> None:
    put_section(api(operator), ticket, "disk")
    event = TicketEvent.objects.get(ticket=ticket)

    with pytest.raises(AuditBypassError):
        event.save()
    with pytest.raises(AuditBypassError):
        event.delete()
    with pytest.raises(DatabaseError), transaction.atomic():
        TicketEvent.objects.filter(pk=event.pk).update(after="cde")
    with pytest.raises(DatabaseError), transaction.atomic():
        ProductSection.objects.filter(code="other").delete()


def test_same_section_is_not_audited_again(operator: StaffMember, ticket: Ticket) -> None:
    put_section(api(operator), ticket, "cde")
    put_section(api(operator), ticket, "cde")

    assert AuditEntry.objects.filter(action=AuditAction.TICKET_CHANGED).count() == 1
