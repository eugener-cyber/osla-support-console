"""Связь заявки с компанией Core по ИНН и вручную (#115, ADR-0015)."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from support import applications as ops
from support.api import portfolio
from support.models import (
    Application,
    AuditEntry,
    ClientCompany,
    CompanyAssignment,
    CompanyStage,
    StaffMember,
    Ticket,
)
from support.services.applications import ApplicationRuleError, ApplicationStatus
from support.services.funnel import Stage
from support.services.tickets import CLOSE_REASONS
from support.services.visibility import StaffRole
from tests.integration.test_applications_api import api
from tests.integration.test_applications_service import INN, INN2, company_of, create, staff
from tests.integration.test_contacts import member

pytestmark = pytest.mark.django_db

S = ApplicationStatus
URL = "/api/v1/applications/"
STAGE1 = Stage.APPLICATION_SUBMITTED.value


def free(inn: str | None = INN, name: str = "Свободная") -> ClientCompany:
    now = timezone.now()
    return ClientCompany.objects.create(
        id=uuid4(), name=name, type="CUSTOMER", inn=inn, core_created_at=now, core_updated_at=now
    )


def named(name: str) -> StaffMember:
    return StaffMember.objects.create(
        full_name=name, yandex_login=f"{uuid4().hex[:8]}@osla.example", role=StaffRole.OPERATOR
    )


def owner_of(company: ClientCompany) -> StaffMember | None:
    row = CompanyAssignment.objects.filter(company_id=company.id, ends_at__isnull=True).first()
    return None if row is None else row.operator


def audit(action: str) -> list[AuditEntry]:
    return list(AuditEntry.objects.filter(action=action).order_by("seq"))


# --- совпадения и поиск ---


def test_inn_matches_normalize_core_inn_and_show_owners() -> None:
    manager = staff()
    mine = company_of(manager, inn="7707 083893")
    spare = free(inn=" 7707083893")
    free(inn=INN2)

    matches = {m.company_id: m.owner for m in ops.inn_matches(INN, timezone.now())}

    assert matches == {mine.id: manager, spare.id: None}


def test_free_companies_search_by_name_or_inn_without_taken_ones() -> None:
    taken = free(name="Альфа занята", inn=INN)
    CompanyAssignment.objects.create(company_id=taken.id, operator=staff(),
                                     starts_at=timezone.now() - timedelta(days=1))  # fmt: skip
    alpha = free(name="Альфа свободная", inn=INN2)
    beta = free(name="Бета", inn="7707083893")

    planned = free(name="Альфа запланирована", inn=None)
    CompanyAssignment.objects.create(company_id=planned.id, operator=staff(),
                                     starts_at=timezone.now() + timedelta(days=1))  # fmt: skip
    by_name = ops.free_companies("альфа", timezone.now())
    by_inn = ops.free_companies("770 708", timezone.now())

    assert [m.company_id for m in by_name] == [alpha.id]
    assert [m.company_id for m in by_inn] == [beta.id]


def test_free_search_is_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ops, "FREE_SEARCH_LIMIT", 2)
    for i in range(3):
        free(name=f"Компания {i}", inn=None)

    assert len(ops.free_companies("Компания", timezone.now())) == 2


def test_flags_show_the_other_owner_and_a_company_match_in_one_pass(
    django_assert_max_num_queries: Any,
) -> None:
    first, second = named("Анна"), named("Борис")
    company_of(first)
    apps = [create(by=second), create(by=second, inn=INN2)]

    with django_assert_max_num_queries(4):
        flags = ops.inn_flags(apps, timezone.now())

    assert flags[apps[0].pk] == ops.InnFlags(elsewhere="Анна", company_match=True)
    assert flags[apps[1].pk] == ops.InnFlags(elsewhere=None, company_match=False)


# --- связь ---


def test_link_by_inn_assigns_the_free_company_and_sets_stage_one() -> None:
    manager = staff()
    app = create()
    company = free()

    result = ops.link_application(app.pk, company.id, manager)

    app.refresh_from_db()
    assert (app.status, app.company_id, result.moved_tickets) == (S.LINKED, company.id, 0)
    assert owner_of(company) == manager
    mark = CompanyStage.objects.get(company_id=company.id, stage=STAGE1)
    assert (mark.reached_at, mark.source) == (app.received_at, "application")
    [linked] = audit("application_linked")
    assert (linked.company_id, linked.details["match"]) == (company.id, "inn")
    [stage] = audit("company_stage_changed")
    assert stage.details == {"stage": 1, "from": None, "to": app.received_at.isoformat(),
                             "source": "application"}  # fmt: skip
    assert len(audit("assignment_changed")) == 1
    assert app.events.get(kind="status").details["match"] == "inn"


def test_earlier_manual_mark_stays_later_one_is_replaced() -> None:
    manager = staff()
    early, late = create(), create()
    first, second = free(), free()
    CompanyStage.objects.create(company_id=first.id, stage=STAGE1, source="manual",
                                reached_at=early.received_at - timedelta(days=3))  # fmt: skip
    CompanyStage.objects.create(company_id=second.id, stage=STAGE1, source="manual",
                                reached_at=late.received_at + timedelta(minutes=1))  # fmt: skip

    ops.link_application(early.pk, first.id, manager)
    ops.link_application(late.pk, second.id, manager)

    kept = CompanyStage.objects.get(company_id=first.id, stage=STAGE1)
    replaced = CompanyStage.objects.get(company_id=second.id, stage=STAGE1)
    assert (kept.source, replaced.source) == ("manual", "application")
    assert replaced.reached_at == late.received_at
    assert len(audit("company_stage_changed")) == 1


def test_manual_choice_of_a_free_company_with_another_inn() -> None:
    manager = staff()
    app = create()
    other = free(inn=INN2)

    ops.link_application(app.pk, other.id, manager)

    assert app.events.get(kind="status").details["match"] == "manual"
    assert owner_of(other) == manager


def test_own_company_keeps_the_assignment() -> None:
    manager = staff()
    company = company_of(manager)
    app = create()

    ops.link_application(app.pk, company.id, manager)

    assert CompanyAssignment.objects.filter(company_id=company.id).count() == 1
    assert len(audit("assignment_changed")) == 1  # только создание в тесте


def test_only_the_lead_links_another_managers_company_and_tickets_follow() -> None:
    old, new, lead = staff(), staff(), staff(StaffRole.LEAD)
    company = company_of(old)
    app = create(by=new)
    user = member(company)
    open_ticket = Ticket.objects.create(company=company, author=user, subject="a", type="technical",
                                        assignee=old)  # fmt: skip
    closed = Ticket.objects.create(company=company, author=user, subject="b", type="technical",
                                   assignee=old, status="closed", close_reason=CLOSE_REASONS[0],
                                   resolved_at=timezone.now())  # fmt: skip
    foreign = Ticket.objects.create(company=company, author=user, subject="c", type="technical",
                                    assignee=lead)  # fmt: skip

    with pytest.raises(ApplicationRuleError, match="связать может руководитель"):
        ops.link_application(app.pk, company.id, new)
    result = ops.link_application(app.pk, company.id, lead)

    assert result.moved_tickets == 1 and owner_of(company) == new
    assert {t.pk: t.assignee for t in Ticket.objects.all()} == {
        open_ticket.pk: new,
        closed.pk: old,
        foreign.pk: lead,
    }
    [moved] = audit("ticket_changed")
    assert moved.details == {"assignee": str(new.pk), "from": str(old.pk), "reason": "link"}
    assert len(audit("assignment_changed")) == 3  # создание в тесте, закрытие, новое


def test_link_locks_the_company_row_like_the_stages_api() -> None:
    manager = staff()
    app = create()
    company = free()

    with CaptureQueriesContext(connection) as queries:
        ops.link_application(app.pk, company.id, manager)

    table = ClientCompany._meta.db_table
    locks = [q["sql"] for q in queries.captured_queries if "FOR NO KEY UPDATE" in q["sql"]]
    assert any(table in sql for sql in locks)


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        ("unassigned", "назначьте"),
        ("closed", "закрыта"),
        ("no_company", "не найдена"),
        ("planned", "запланировано"),
    ],
)
def test_link_refusals(setup: str, message: str) -> None:
    lead = staff(StaffRole.LEAD)
    company = free()
    if setup == "unassigned":
        app = create()  # АМ нет — очередь руководителя
    else:
        manager = staff()
        app = create()
        if setup == "closed":
            ops.change_status(app.pk, manager, S.SPAM)
        if setup == "planned":
            CompanyAssignment.objects.create(company_id=company.id, operator=manager,
                                             starts_at=timezone.now() + timedelta(days=1))  # fmt: skip
    target = uuid4() if setup == "no_company" else company.id

    with pytest.raises(ApplicationRuleError, match=message):
        ops.link_application(app.pk, target, lead)
    assert Application.objects.get(pk=app.pk).company_id is None


# --- API ---


def test_api_matches_hide_another_managers_company_from_the_manager() -> None:
    old = named("Анна")
    taken = company_of(old)
    new = named("Борис")
    app = create(by=new)
    spare = free(name="Свободная")
    lead = staff(StaffRole.LEAD)

    as_manager = api(new).get(f"{URL}{app.pk}/companies/").json()
    as_lead = api(lead).get(f"{URL}{app.pk}/companies/").json()

    assert sorted(as_manager, key=str) == sorted([
        {"id": None, "name": None, "inn": None, "owner": "Анна", "mine": False},
        {"id": str(spare.id), "name": "Свободная", "inn": INN, "owner": None, "mine": False},
    ], key=str)  # fmt: skip
    assert {row["id"] for row in as_lead} == {str(taken.id), str(spare.id)}
    viewed = AuditEntry.objects.filter(action="application_viewed").order_by("seq").last()
    assert viewed is not None and viewed.details["companies"] == "inn"


def test_api_search_returns_free_companies_and_logs_without_the_query() -> None:
    manager = staff()
    app = create()
    free(name="Ромашка-Сервис", inn=INN2)

    short = api(manager).get(f"{URL}{app.pk}/companies/", {"q": " р "})
    rows = api(manager).get(f"{URL}{app.pk}/companies/", {"q": "ромашка"}).json()

    assert short.status_code == 400
    assert [(r["name"], r["inn"], r["owner"]) for r in rows] == [("Ромашка-Сервис", INN2, None)]
    viewed = AuditEntry.objects.filter(action="application_viewed").order_by("seq").last()
    assert viewed is not None and viewed.details == {
        "number": app.number, "companies": "search", "found": 1
    }  # fmt: skip
    assert "ромашка" not in str(viewed.details).lower()


def test_api_link_returns_the_card_and_moved_tickets() -> None:
    manager = staff()
    app = create()
    company = free(name="Ромашка")

    response = api(manager).post(f"{URL}{app.pk}/link/", {"company": str(company.id)},
                                 format="json")  # fmt: skip
    card = api(manager).get(f"{URL}{app.pk}/").json()

    assert response.status_code == 200
    assert response.json()["movedTickets"] == 0
    assert (card["status"], card["company"]) == (
        "linked",
        {"id": str(company.id), "name": "Ромашка"},
    )
    assert card["companyId"] == str(company.id)


def test_api_link_visibility_and_refusals() -> None:
    owner = staff()
    app = create()
    other = staff()  # появился после распределения — заявка не его
    company = free()

    foreign = api(other).post(f"{URL}{app.pk}/link/", {"company": str(company.id)}, format="json")
    engineer = api(staff(StaffRole.ENGINEER)).get(f"{URL}{app.pk}/companies/")
    missing = api(owner).post(f"{URL}{app.pk}/link/", {"company": str(uuid4())}, format="json")

    assert (foreign.status_code, engineer.status_code, missing.status_code) == (404, 403, 400)
    assert missing.json() == {"detail": "Компания не найдена"}


def test_list_shows_inn_flags() -> None:
    first = named("Анна")
    company_of(first)
    second = named("Борис")
    create(by=second)
    lead = staff(StaffRole.LEAD)

    [row] = [r for r in api(lead).get(URL).json() if r["assignee"]["fullName"] == "Борис"]

    assert (row["innElsewhere"], row["companyMatch"], row["companyId"]) == ("Анна", True, None)


# --- ручная отметка этапа 1 после связи ---


def test_stage_one_from_the_application_moves_only_earlier_and_cannot_be_removed() -> None:
    manager = staff()
    company = free()
    app = create()
    ops.link_application(app.pk, company.id, manager)
    stage_url = f"/api/v1/companies/{company.id}/stages/1/"
    received = app.received_at
    client = api(manager)

    def put(moment: Any) -> Any:
        return client.put(stage_url, {"reachedAt": moment.isoformat()}, format="json")

    same = put(received)
    later = put(received + timedelta(minutes=1))
    earlier = put(received - timedelta(days=1))
    removed = client.delete(stage_url)  # после переноса отметка ручная, но заявка осталась
    back = put(received)  # обратно к дате заявки — можно, позже — нет

    mark = CompanyStage.objects.get(company_id=company.id, stage=STAGE1)
    assert same.status_code == 200 and len(audit("company_stage_changed")) == 3
    assert later.status_code == 400 and "только раньше" in str(later.json())
    assert earlier.status_code == 200
    assert removed.status_code == 400 and "снять нельзя" in str(removed.json())
    assert back.status_code == 200 and mark.reached_at == received


def test_stage_one_without_a_linked_application_is_free_to_change() -> None:
    manager = staff()
    company = company_of(manager)
    client = api(manager)
    stage_url = f"/api/v1/companies/{company.id}/stages/1/"

    put = client.put(stage_url, {"reachedAt": timezone.now().isoformat()}, format="json")

    assert put.status_code == 200
    assert client.delete(stage_url).status_code == 204


# --- карточка компании ---


def test_company_card_lists_linked_applications_visible_to_the_staff() -> None:
    manager = staff()
    app = create()
    company = free()
    ops.link_application(app.pk, company.id, manager)

    card = api(manager).get(f"/api/v1/companies/{company.id}/").json()
    hidden = portfolio._applications(
        SimpleNamespace(user=staff(StaffRole.ENGINEER)), company.id, timezone.now()  # type: ignore[arg-type]
    )

    assert card["applications"] == [{"id": str(app.pk), "number": app.number}]
    assert hidden == []
