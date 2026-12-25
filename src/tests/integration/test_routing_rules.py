"""Правила «тип → очередь» с историей (#285, ADR-0025, критерий 15 ТЗ)."""

from __future__ import annotations

import json

import pytest
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from support import tickets
from support.audit import acting_as
from support.models import AuditEntry, ClientCompany, StaffMember, Ticket, TicketRoutingChange
from support.models.audit import AuditAction, AuditBypassError
from support.routing_rules import change_routes, current_routes
from support.services.routing import DEFAULT_ROUTES, RoutingError, TicketQueue
from support.services.tickets import TicketType
from support.services.visibility import StaffRole
from support.work_hours import NotAllowedError
from tests.integration.test_applications_service import company_of, staff
from tests.integration.test_contacts import member

pytestmark = pytest.mark.django_db

URL = "/api/v1/ticket-routing/"
DEFAULTS = {t.value: q.value for t, q in DEFAULT_ROUTES.items()}
PROPOSALS_TO_ENGINEER = DEFAULTS | {"proposal": "technical"}
REFUSED = "Правила очередей меняют руководитель и администратор"


def client_of(who: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=who)  # type: ignore[arg-type]
    return api


def body(routes: dict[str, str]) -> dict[str, list[dict[str, str]]]:
    return {"routes": [{"type": t, "queue": q} for t, q in routes.items()]}


def new(company: ClientCompany, kind: TicketType) -> Ticket:
    return tickets.open_ticket(
        company=company, author=member(company), subject="Вопрос", ticket_type=kind,
        text="Текст", context={},
    )  # fmt: skip


def test_defaults_until_first_change() -> None:
    response = client_of(staff(StaffRole.LEAD)).get(URL).json()

    assert current_routes() == DEFAULT_ROUTES
    assert response["source"] == "default" and response["changedBy"] is None
    assert {r["type"]: r["queue"] for r in response["routes"]} == DEFAULTS


def test_versions_grow_and_the_same_rules_write_nothing() -> None:
    lead, admin = staff(StaffRole.LEAD), staff(StaffRole.ADMIN)

    first = change_routes(lead, PROPOSALS_TO_ENGINEER)
    same = change_routes(admin, PROPOSALS_TO_ENGINEER)
    second = change_routes(admin, DEFAULTS)

    assert first is not None and second is not None and same is None
    assert (first.version, second.version) == (1, 2)
    assert current_routes() == DEFAULT_ROUTES


def test_new_rules_apply_to_new_tickets_only() -> None:
    operator, engineer = staff(), staff(StaffRole.ENGINEER)
    owned = company_of(operator)
    before = new(owned, TicketType.PROPOSAL)

    response = client_of(staff(StaffRole.ADMIN)).put(
        URL, body(PROPOSALS_TO_ENGINEER), format="json"
    )
    after = new(owned, TicketType.PROPOSAL)
    before.refresh_from_db()

    assert response.status_code == 200 and response.json()["source"] == "console"
    assert (after.queue, after.assignee) == (TicketQueue.TECHNICAL, engineer)
    assert (before.queue, before.assignee) == (TicketQueue.OWNER, operator)
    [entry] = AuditEntry.objects.filter(action=AuditAction.TICKET_ROUTING_CHANGED)
    assert entry.actor_role == "admin" and entry.details == {"op": "created", "fields": []}


def test_owner_queue_still_works_after_a_change() -> None:
    operator, engineer = staff(), staff(StaffRole.ENGINEER)
    owned = company_of(operator)
    change_routes(staff(StaffRole.LEAD), PROPOSALS_TO_ENGINEER)

    consultation, technical = new(owned, TicketType.CONSULTATION), new(owned, TicketType.TECHNICAL)

    assert (consultation.queue, consultation.assignee) == (TicketQueue.OWNER, operator)
    assert (technical.queue, technical.assignee) == (TicketQueue.TECHNICAL, engineer)


@pytest.mark.parametrize("role", [StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.AUDITOR])
def test_other_roles_are_refused(role: StaffRole) -> None:
    api = client_of(staff(role))

    got, put = api.get(URL), api.put(URL, body(PROPOSALS_TO_ENGINEER), format="json")

    assert (got.status_code, put.status_code) == (403, 403)
    assert put.json()["detail"] == REFUSED
    assert not TicketRoutingChange.objects.exists()


def test_blocked_lead_is_refused_under_the_lock() -> None:
    lead = staff(StaffRole.LEAD, is_blocked=True)

    with pytest.raises(NotAllowedError, match=REFUSED):
        change_routes(lead, PROPOSALS_TO_ENGINEER)


def test_bad_rules_are_400() -> None:
    api = client_of(staff(StaffRole.LEAD))
    commercial = api.put(URL, body(DEFAULTS | {"commercial": "commercial"}), format="json")
    twice = api.put(
        URL, {"routes": body(DEFAULTS)["routes"] + [{"type": "proposal", "queue": "technical"}]},
        format="json",
    )  # fmt: skip
    short = api.put(URL, {"routes": body(DEFAULTS)["routes"][:4]}, format="json")

    assert commercial.status_code == twice.status_code == short.status_code == 400
    assert "Коммерческая" in commercial.json()["detail"]
    assert "один раз" in twice.json()["detail"] and "каждого типа" in short.json()["detail"]


def test_model_refuses_incomplete_rules_written_around_the_service() -> None:
    lead = staff(StaffRole.LEAD)
    change = TicketRoutingChange(
        version=1, routes={"technical": "technical"}, changed_at=timezone.now(), changed_by=lead
    )

    with acting_as(lead), pytest.raises(ValidationError, match="каждого типа"):
        change.save()


def test_history_cannot_be_edited_or_deleted() -> None:
    change = change_routes(staff(StaffRole.LEAD), PROPOSALS_TO_ENGINEER)
    assert change is not None
    with acting_as(change.changed_by), pytest.raises(AuditBypassError):
        change.save()
    with pytest.raises(AuditBypassError):
        change.delete()
    for sql in ("UPDATE support_ticketroutingchange SET version = 7",
                "DELETE FROM support_ticketroutingchange"):  # fmt: skip
        with pytest.raises(Exception, match="запрещён"), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(sql)


@pytest.mark.parametrize("broken", [{"technical": "owner"}, DEFAULTS | {"technical": "night"}])
def test_broken_stored_version_fails_loudly_and_is_replaced(broken: dict[str, str]) -> None:
    lead = staff(StaffRole.LEAD)
    change_routes(lead, PROPOSALS_TO_ENGINEER)
    with connection.cursor() as cursor:  # в обход модели: триггер запрещает UPDATE, но не INSERT
        cursor.execute(
            "INSERT INTO support_ticketroutingchange (id, created_at, updated_at, version, routes,"
            " changed_at, changed_by_id) SELECT gen_random_uuid(), now(), now(), 2,"
            " %s::jsonb, now(), %s",
            [json.dumps(broken), str(lead.pk)],
        )

    with pytest.raises(RoutingError):
        current_routes()
    fixed = change_routes(lead, DEFAULTS)  # восстановление по ADR-0025

    assert fixed is not None and fixed.version == 3
    assert current_routes() == DEFAULT_ROUTES


def test_blocked_admin_is_refused_by_the_api() -> None:
    admin = staff(StaffRole.ADMIN)
    api = client_of(admin)
    fresh = StaffMember.objects.get(pk=admin.pk)
    fresh.is_blocked, fresh.blocked_at = True, timezone.now()
    with acting_as(staff(StaffRole.ADMIN)):
        fresh.save()

    response = api.put(URL, body(PROPOSALS_TO_ENGINEER), format="json")

    assert response.status_code == 403 and response.json()["detail"] == REFUSED
