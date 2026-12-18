"""Показатели заявок на дашборде: получено, первый контакт в срок, из заявок — «Активирована»,
итог и очередь внимания (#120, ADR-0013 с дополнением ADR-0015)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from support import dashboard
from support.models import (
    Application,
    ApplicationEvent,
    ClientCompany,
    CompanyAssignment,
    CompanyStage,
    StaffMember,
    Substitution,
)
from support.services.funnel import Stage
from support.services.visibility import StaffRole
from tests.integration.test_dashboard import LONG_AGO, NOW, company, staff, ticket, utc

pytestmark = pytest.mark.django_db

Event = ApplicationEvent.Kind
EARLY = NOW - timedelta(days=40)  # до начала периода


def app(
    received: datetime = utc(10, 9),
    due: datetime | None = utc(10, 12),
    contact: datetime | None = None,
    status: str = "new",
    **over: Any,
) -> Application:
    made = Application(
        source="phone", received_at=received, organization="ИП Секретов Иван", inn="7707083893",
        contact_name="Контакт", contact_phone="+7 900", status=status,
        first_contact_due_at=due, first_contact_at=contact, **over,
    )  # fmt: skip
    if status in {"rejected", "spam", "duplicate"}:
        made.closed_at = received
        made.reject_reason = "no_answer" if status == "rejected" else None
    made.save()
    return made


def event(of: Application, kind: str, at: datetime, **details: Any) -> None:
    made = ApplicationEvent.objects.create(application=of, kind=kind, details=details)
    ApplicationEvent.objects.filter(pk=made.pk).update(created_at=at)


def assigned(of: Application, to: StaffMember, at: datetime, reason: str = "load") -> None:
    event(of, Event.ASSIGNED, at, assignee=str(to.pk), reason=reason)
    Application.objects.filter(pk=of.pk).update(assignee=to, assigned_at=at)


def reassigned(of: Application, to: StaffMember, at: datetime) -> None:
    event(of, Event.REASSIGNED, at, to=str(to.pk))
    Application.objects.filter(pk=of.pk).update(assignee=to, assigned_at=at)


def left_open(of: Application, at: datetime, to: str = "linked") -> None:
    event(of, Event.STATUS, at, to=to)


def row(body: dict[str, Any], member: StaffMember) -> dict[str, Any]:
    found = next(r for r in body["operators"] if r["id"] == str(member.pk))
    keys = ("applicationsReceived", "contactOnTime", "contactTotal", "applicationsActivated")
    return {key: found[key] for key in keys}


@pytest.fixture
def lead() -> StaffMember:
    return staff(StaffRole.LEAD, "Руководитель")


# --- получено ---


def test_received_counts_assignments_in_the_period_and_follows_reassignment(
    lead: StaffMember,
) -> None:
    anna, boris = staff(StaffRole.OPERATOR, "Анна"), staff(StaffRole.OPERATOR, "Борис")
    moved = app(due=None)
    assigned(moved, anna, utc(10, 9))
    reassigned(moved, boris, utc(11, 9))  # засчитывается обоим
    old = app(received=EARLY, due=None)
    assigned(old, anna, EARLY)  # назначение до периода
    queued = app(due=None)
    reassigned(queued, boris, utc(12, 9))  # из очереди руководителя
    for noise in (app(due=None, status="spam"),
                  app(due=None, status="duplicate", duplicate_of=moved)):  # fmt: skip
        assigned(noise, anna, utc(10, 10))

    body = dashboard.build(lead, NOW)

    assert row(body, anna)["applicationsReceived"] == 1
    assert row(body, boris)["applicationsReceived"] == 2


# --- первый контакт в срок ---


def test_contact_on_time_and_late_go_to_the_owner_at_the_contact(lead: StaffMember) -> None:
    anna, boris = staff(StaffRole.OPERATOR, "Анна"), staff(StaffRole.OPERATOR, "Борис")
    on_time = app(contact=utc(10, 11))
    assigned(on_time, anna, utc(10, 9))
    late = app(contact=utc(10, 15))
    assigned(late, anna, utc(10, 9))
    reassigned(late, boris, utc(10, 14))  # контакт уже у Бориса — ему и засчитан

    body = dashboard.build(lead, NOW)

    assert row(body, anna) | {"applicationsReceived": 0} == {
        "applicationsReceived": 0, "contactOnTime": 1, "contactTotal": 1,
        "applicationsActivated": 0,
    }  # fmt: skip
    assert (row(body, boris)["contactOnTime"], row(body, boris)["contactTotal"]) == (0, 1)


def test_no_contact_after_the_due_is_counted_against_the_owner_at_the_due(
    lead: StaffMember,
) -> None:
    anna, boris = staff(StaffRole.OPERATOR, "Анна"), staff(StaffRole.OPERATOR, "Борис")
    missed = app()
    assigned(missed, anna, utc(10, 9))
    reassigned(missed, boris, utc(11, 9))  # после срока: просрочка остаётся у Анны

    body = dashboard.build(lead, NOW)

    assert (row(body, anna)["contactOnTime"], row(body, anna)["contactTotal"]) == (0, 1)
    assert row(body, boris)["contactTotal"] == 0


def test_left_open_before_the_due_without_contact_is_not_overdue(lead: StaffMember) -> None:
    anna = staff(StaffRole.OPERATOR, "Анна")
    linked = app()
    assigned(linked, anna, utc(10, 9))
    left_open(linked, utc(10, 10))  # связана до срока без контакта
    rejected = app(status="rejected")
    assigned(rejected, anna, utc(10, 9))
    left_open(rejected, utc(10, 12), to="rejected")  # ровно в срок — тоже не просрочка
    closed_late = app()
    assigned(closed_late, anna, utc(10, 9))
    left_open(closed_late, utc(10, 10), to="in_work")  # переход внутри открытых — не выход
    left_open(closed_late, utc(10, 13), to="rejected")  # после срока — просрочка

    body = dashboard.build(lead, NOW)

    assert (row(body, anna)["contactOnTime"], row(body, anna)["contactTotal"]) == (0, 1)


def test_own_application_no_due_queue_and_outside_period_are_not_counted(
    lead: StaffMember,
) -> None:
    anna = staff(StaffRole.OPERATOR, "Анна")
    own = app(contact=utc(10, 9))
    assigned(own, anna, utc(10, 9), reason="author")
    no_due = app(due=None, contact=utc(10, 11))
    assigned(no_due, anna, utc(10, 9))
    in_queue = app()  # срок прошёл, пока заявка была в очереди руководителя
    reassigned(in_queue, anna, utc(11, 9))
    old = app(received=EARLY, due=EARLY + timedelta(hours=3), contact=EARLY + timedelta(hours=1))
    assigned(old, anna, EARLY)
    future = app(due=NOW + timedelta(hours=2))
    assigned(future, anna, utc(17, 9))

    body = dashboard.build(lead, NOW)

    assert row(body, anna) == {
        "applicationsReceived": 4, "contactOnTime": 0, "contactTotal": 0,
        "applicationsActivated": 0,
    }  # fmt: skip


def test_contact_in_the_period_with_the_due_ahead_counts_as_on_time(lead: StaffMember) -> None:
    anna = staff(StaffRole.OPERATOR, "Анна")
    early = app(due=NOW + timedelta(hours=2), contact=NOW - timedelta(hours=1))
    assigned(early, anna, NOW - timedelta(hours=3))

    body = dashboard.build(lead, NOW)

    assert (row(body, anna)["contactOnTime"], row(body, anna)["contactTotal"]) == (1, 1)


# --- из заявок — «Активирована» ---


def link(of: Application, to: ClientCompany, by: StaffMember) -> None:
    Application.objects.filter(pk=of.pk).update(
        status="linked", company_id=to.id, assignee=by, assigned_at=of.received_at
    )


def test_activated_from_applications_only_after_the_application_arrived(
    lead: StaffMember,
) -> None:
    anna = staff(StaffRole.OPERATOR, "Анна")
    by_app, before_app, without_app = company("А"), company("Б"), company("В")
    for of in (by_app, before_app, without_app):
        CompanyAssignment.objects.create(company_id=of.id, operator=anna, starts_at=LONG_AGO)
        CompanyStage.objects.create(company_id=of.id, stage=Stage.ACTIVATED,
                                    reached_at=utc(12, 9), source="events")  # fmt: skip
    first, second = app(received=utc(5, 9), due=None), app(received=utc(14, 9), due=None)
    link(first, by_app, anna)
    link(second, by_app, anna)  # самая ранняя заявка — 5-го, активация 12-го
    link(app(received=utc(13, 9), due=None), before_app, anna)  # активирована до заявки

    body = dashboard.build(lead, NOW)

    found = next(r for r in body["operators"] if r["id"] == str(anna.pk))
    assert (found["companiesActivated"], found["applicationsActivated"]) == (3, 1)


# --- итог и очередь внимания ---


def test_summary_and_attention_for_the_lead(lead: StaffMember) -> None:
    anna = staff(StaffRole.OPERATOR, "Анна")
    second = app(due=utc(10, 12))
    assigned(second, anna, utc(10, 9))
    first = app(due=utc(9, 12))  # в очереди руководителя, срок раньше
    app(due=NOW + timedelta(hours=1))  # срок впереди: в итоге есть, в очереди внимания нет
    app(contact=utc(10, 11))  # контакт был
    app(status="spam")

    body = dashboard.build(lead, NOW)

    assert body["summary"]["applicationsWithoutContact"] == 3
    overdue = [a for a in body["attention"] if a["kind"] == "overdue_application"]
    assert overdue == [
        {"id": f"overdue_application:{first.pk}", "kind": "overdue_application",
         "title": f"Заявка №{first.number}", "link": f"/applications/{first.pk}",
         "operatorName": None},
        {"id": f"overdue_application:{second.pk}", "kind": "overdue_application",
         "title": f"Заявка №{second.number}", "link": f"/applications/{second.pk}",
         "operatorName": "Анна"},
    ]  # fmt: skip
    assert "Секретов" not in str(body)


def test_account_manager_sees_own_and_substituted_engineer_none() -> None:
    anna, boris = staff(StaffRole.OPERATOR, "Анна"), staff(StaffRole.OPERATOR, "Борис")
    vera = staff(StaffRole.OPERATOR, "Вера")
    engineer = staff(StaffRole.ENGINEER, "Инженер")
    for owner in (anna, boris, vera):
        assigned(app(), owner, utc(10, 9))
    Substitution.objects.create(absent=boris, substitute=anna, starts_at=NOW - timedelta(days=1),
                                ends_at=NOW + timedelta(days=1))  # fmt: skip

    own = dashboard.build(anna, NOW)
    nothing = dashboard.build(engineer, NOW)

    assert own["summary"]["applicationsWithoutContact"] == 2
    assert len([a for a in own["attention"] if a["kind"] == "overdue_application"]) == 2
    assert nothing["summary"]["applicationsWithoutContact"] == 0
    assert not [a for a in nothing["attention"] if a["kind"] == "overdue_application"]


def test_attention_order_tickets_then_applications_then_companies(
    lead: StaffMember,
) -> None:
    orphan = company("Без ответственного")  # без этапов давно — ещё и застряла
    ticket(orphan, None, utc(9, 9), first_response_due_at=utc(9, 12))
    app()

    kinds = [a["kind"] for a in dashboard.build(lead, NOW)["attention"]]

    assert kinds == ["overdue_ticket", "overdue_application", "stuck_company", "no_owner"]


# --- число запросов ---


def queries(lead: StaffMember) -> int:
    with CaptureQueriesContext(connection) as captured:
        dashboard.build(lead, NOW)
    return len(captured.captured_queries)


def test_query_count_does_not_grow_with_applications(lead: StaffMember) -> None:
    anna, boris = staff(StaffRole.OPERATOR, "Анна"), staff(StaffRole.OPERATOR, "Борис")
    one = app(contact=utc(10, 11))
    assigned(one, anna, utc(10, 9))
    single = queries(lead)

    for n in range(4):
        more = app(contact=utc(10, 11) if n % 2 else None)
        assigned(more, anna, utc(10, 9))
        reassigned(more, boris, utc(10, 10))
        left_open(more, utc(11, 9))

    assert queries(lead) == single


def test_owner_at_before_any_assignment_is_none() -> None:
    history = dashboard._ApplicationHistory([(utc(10, 9), uuid4())])

    assert history.owner_at(utc(10, 8)) is None
    assert history.owner_at(timezone.now()) is not None
