"""Портфель компаний и карточка компании (#84, 3b-2)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from support.api.portfolio import hint, threshold
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    CompanyMembership,
    CompanyStage,
    CompanyUserActivity,
    ContactEntry,
    ProductEvent,
    StaffMember,
    Ticket,
    TicketMessage,
)
from support.services.funnel import CalendarDays, CompanySignal, Position, Stage, StuckCheck
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

NOW = timezone.now()


def ago(days: float) -> Any:
    return NOW - timedelta(days=days)


def staff(role: StaffRole) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role}", yandex_login=f"{role}@osla.example", role=role
    )


def client_for(member: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=member)  # type: ignore[arg-type]
    return api


@pytest.fixture
def lead() -> APIClient:
    return client_for(staff(StaffRole.LEAD))


def company(name: str, created_days_ago: float = 0.1, inn: str | None = "7701000001",
            **over: Any) -> ClientCompany:  # fmt: skip
    created = ago(created_days_ago)
    return ClientCompany.objects.create(
        **({"id": uuid4(), "name": name, "type": "CUSTOMER", "inn": inn,
            "core_created_at": created, "core_updated_at": created} | over)
    )  # fmt: skip


def stage(of: ClientCompany, at: Stage, days_ago: float) -> None:
    CompanyStage.objects.create(
        company_id=of.id, stage=at, reached_at=ago(days_ago), source="events"
    )


def member(of: ClientCompany, name: str, removed: bool = False) -> ClientUser:
    user = ClientUser.objects.create(
        id=uuid4(), full_name=name, email=f"{uuid4().hex}@example.test", is_active=True,
        is_blocked=False, core_created_at=ago(30),
    )  # fmt: skip
    CompanyMembership.objects.create(
        company_id=of.id, user=user, type="USER", core_created_at=ago(30),
        core_updated_at=ago(30), removed_at=ago(1) if removed else None,
    )  # fmt: skip
    return user


def completed(of: ClientCompany, user: UUID, days_ago: float, status: str = "completed") -> None:
    ProductEvent.objects.create(
        event_id=uuid4(), type="scenario_step", occurred_at=ago(days_ago), company_id=of.id,
        user_id=user, platform="web",
        data={"scenario": "disk", "step": "upload_file", "status": status},
    )  # fmt: skip


def portfolio(api: APIClient, **params: Any) -> list[dict[str, Any]]:
    response = api.get("/api/v1/portfolio/", params)
    assert response.status_code == 200, response.content
    return response.json()  # type: ignore[no-any-return]


def names(rows: list[dict[str, Any]]) -> list[str]:
    return [row["name"] for row in rows]


def test_new_company_without_events_is_on_space_ready(lead: APIClient) -> None:
    # Ревью плана #84, п. 3.
    company("Новая", created_days_ago=0.2)

    (row,) = portfolio(lead)

    assert row | {"id": "-"} == {
        "id": "-", "name": "Новая", "inn": "7701000001", "stage": 2, "daysOnStage": 0,
        "signal": "ok", "signalHint": "Пространство готово: в пределах порога",
        "actions7d": 0, "openTickets": 0, "hasBlockingTicket": False, "lastContact": None,
        "onSubstitution": False,
    }  # fmt: skip


def test_stuck_company_goes_first_and_regular_work_has_no_threshold(lead: APIClient) -> None:
    fresh = company("Свежая")
    stuck = company("Застрявшая", created_days_ago=3)
    regular = company("Регулярная", created_days_ago=60)
    stage(regular, Stage.REGULAR_WORK, 5)

    rows = portfolio(lead)

    assert names(rows) == ["Застрявшая", "Регулярная", "Свежая"]
    assert (rows[0]["signal"], rows[0]["signalHint"], rows[0]["daysOnStage"]) == (
        "stuck", "Пространство готово: дольше порога", 3)  # fmt: skip
    assert (rows[1]["stage"], rows[1]["signalHint"]) == (8, "Регулярная работа: у этапа нет порога")
    assert {fresh.name, stuck.name} <= set(names(rows))


def test_operator_sees_only_own_companies_and_removed_ones_are_hidden() -> None:
    operator = staff(StaffRole.OPERATOR)
    mine, _ = company("Моя"), company("Чужая")
    company("Удалённая", removed_at=ago(1))
    CompanyAssignment.objects.create(company_id=mine.id, operator=operator, starts_at=ago(1))

    assert names(portfolio(client_for(operator))) == ["Моя"]


def test_admin_and_auditor_see_no_companies() -> None:
    company("Монолит")

    for role in (StaffRole.ADMIN, StaffRole.AUDITOR):
        assert portfolio(client_for(staff(role))) == []


def test_filters_by_signal_stage_and_case_insensitive_query(lead: APIClient) -> None:
    company("СК Монолит", inn="7701000001")
    company("Север", created_days_ago=3, inn=None)
    company("Подряд", inn="5402000002")

    assert names(portfolio(lead, signal="stuck")) == ["Север"]
    assert names(portfolio(lead, stage=2, query="монолит")) == ["СК Монолит"]
    assert names(portfolio(lead, query="5402")) == ["Подряд"]
    assert portfolio(lead, query="Север")[0]["inn"] == ""
    assert portfolio(lead, stage=8) == []


@pytest.mark.parametrize(
    "params", [{"signal": "failed?"}, {"stage": "9"}, {"stage": "-1"}, {"stage": "два"}]
)
def test_bad_filters_are_400(lead: APIClient, params: dict[str, str]) -> None:
    assert lead.get("/api/v1/portfolio/", params).status_code == 400


def queries(api: APIClient) -> int:
    with CaptureQueriesContext(connection) as captured:
        portfolio(api)
    return len(captured)


def test_actions_tickets_and_contacts_come_in_one_query_each(lead: APIClient) -> None:
    # Ревью плана #84, п. 5: без N+1 — число запросов не растёт с числом компаний.
    author = staff(StaffRole.OPERATOR)
    counts: list[int] = []
    for n in range(5):
        current = company(f"Компания {n}")
        user = member(current, f"Пользователь {n}")
        completed(current, user.id, 1)
        Ticket.objects.create(company=current, author=user, subject="Вход", type="blocking")
        ContactEntry.objects.create(
            company_id=current.id,
            author=author,
            channel="operator_message",
            recipient=user,
            text="x",
        )
        if n in (0, 4):
            counts.append(queries(lead))

    rows = portfolio(lead)

    assert counts[0] == counts[1]
    assert {(r["actions7d"], r["openTickets"], r["hasBlockingTicket"]) for r in rows} == {
        (1, 1, True)}  # fmt: skip
    assert all(r["lastContact"] for r in rows)


def test_actions7d_counts_completed_steps_of_the_last_seven_days(lead: APIClient) -> None:
    # Ревью плана #84, п. 5: удалённые из компании участники считаются.
    current = company("Монолит")
    active, gone = member(current, "Петров"), member(current, "Бывший", removed=True)
    completed(current, active.id, 1)
    completed(current, gone.id, 6.9)
    completed(current, active.id, 2, status="started")
    completed(current, active.id, 7.1)

    assert portfolio(lead)[0]["actions7d"] == 2


def test_closed_and_resolved_tickets_are_not_open(lead: APIClient) -> None:
    current = company("Монолит")
    user = member(current, "Петров")
    for status in ("resolved", "closed"):
        Ticket.objects.create(
            company=current,
            author=user,
            subject="x",
            type="blocking",
            status=status,
            close_reason="Исправлено",
            resolved_at=NOW,
        )
    Ticket.objects.create(company=current, author=user, subject="x", type="question")

    row = portfolio(lead)[0]

    assert (row["openTickets"], row["hasBlockingTicket"]) == (1, False)


def test_core_date_slightly_in_the_future_does_not_break_the_portfolio(lead: APIClient) -> None:
    company("Спешит", created_days_ago=-0.5)

    assert portfolio(lead)[0]["daysOnStage"] == 0


def test_portfolio_view_is_journaled_with_filters(lead: APIClient) -> None:
    portfolio(lead, signal="ok", query="мон")

    entry = AuditEntry.objects.get(action=AuditAction.PORTFOLIO_VIEWED)
    assert entry.details == {"signal": "ok", "stage": None, "query_length": 3}


def test_company_card(lead: APIClient) -> None:
    current = company("Монолит", created_days_ago=5)
    stage(current, Stage.ADMIN_LOGGED_IN, 4)
    stage(current, Stage.TEAM_CONNECTED, 1)
    petrov, orlova = member(current, "Петров Пётр"), member(current, "Орлова Анна")
    member(current, "Бывший", removed=True)
    CompanyUserActivity.objects.create(
        company_id=current.id, user_id=petrov.id, first_login_at=ago(4), last_login_at=ago(1),
        last_platform="mobile",
    )  # fmt: skip

    response = lead.get(f"/api/v1/companies/{current.id}/")

    assert response.status_code == 200
    card = response.json()
    assert card["name"] == "Монолит" and card["stage"] == Stage.TEAM_CONNECTED
    assert [d is not None for d in card["stageDates"]] == [
        False, False, True, True, False, False, True, False, False]  # fmt: skip
    assert card["threshold"]["kind"] == "due" and card["threshold"]["isStuck"] is False
    assert [(u["name"], u["platform"], u["invite"], u["progress"]) for u in card["users"]] == [
        ("Орлова Анна", None, "none", None), ("Петров Пётр", "mobile", "none", None)]  # fmt: skip
    assert card["users"][1]["lastLoginAt"] is not None and card["activity"] == []
    assert orlova.full_name == card["users"][0]["name"]
    entry = AuditEntry.objects.get(action=AuditAction.COMPANY_VIEWED)
    assert (entry.company_id, entry.object_type) == (current.id, "company_card")


def test_card_of_an_invisible_or_unknown_company_is_404() -> None:
    operator = client_for(staff(StaffRole.OPERATOR))
    other = company("Чужая")

    assert operator.get(f"/api/v1/companies/{other.id}/").status_code == 404
    assert operator.get(f"/api/v1/companies/{uuid4()}/").status_code == 404
    assert not AuditEntry.objects.filter(action=AuditAction.COMPANY_VIEWED).exists()


def test_hint_and_threshold_without_dates_or_anchor() -> None:
    empty = CompanySignal(None, None, None)
    position = Position(Stage.TEAM_CONNECTED, NOW, timedelta(0))
    no_anchor = CompanySignal(None, position, StuckCheck(CalendarDays(1), None, False))

    assert (hint(empty), threshold(empty)) == ("Нет дат этапов", {"kind": "none"})
    assert hint(no_anchor) == "Команда подключена: порог не рассчитан"
    assert threshold(no_anchor) == {"kind": "not_calculated"}


def test_last_contact_is_contact_with_the_client_not_a_note(lead: APIClient) -> None:
    # Решение Архитектора 18.12.2026: заметка — не контакт, ответ в обращении — контакт.
    current = company("Монолит")
    user = member(current, "Петров")
    author = staff(StaffRole.OPERATOR)
    call = ContactEntry.objects.create(
        company_id=current.id, author=author, channel="operator_message", recipient=user, text="x"
    )
    ContactEntry.objects.create(company_id=current.id, author=author, channel="note", text="x")
    ContactEntry.objects.filter(pk=call.pk).update(created_at=ago(3))
    ticket = Ticket.objects.create(company=current, author=user, subject="x", type="question")
    TicketMessage.objects.create(ticket=ticket, sender="user", user=user, text="?")

    assert portfolio(lead)[0]["lastContact"] == ago(3).isoformat().replace("+00:00", "Z")

    reply = TicketMessage.objects.create(ticket=ticket, sender="operator", staff=author, text="!")

    assert portfolio(lead)[0]["lastContact"] == reply.created_at.isoformat().replace("+00:00", "Z")
