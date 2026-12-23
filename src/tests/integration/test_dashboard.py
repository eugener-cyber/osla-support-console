"""Дашборд руководителя на сервере (#89, WP9 9b).

Показатели считаются на фиксированный момент ``NOW`` (пятница 18.12.2026, 15:00 МСК) по
производственному календарю «пн–пт рабочие»: так проверяются границы периода и рабочее время.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from support import dashboard
from support.models import (
    AuditAction,
    AuditEntry,
    CalendarDayCopy,
    CalendarYear,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    CompanyStage,
    ContactEntry,
    Escalation,
    ProductSection,
    StaffMember,
    Ticket,
    TicketEvent,
    TicketMessage,
)
from support.services.dashboard import PERIOD
from support.services.funnel import Stage
from support.services.tickets import CLOSE_REASONS, TicketStatus, TicketType
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)
LONG_AGO = datetime(2026, 11, 1, tzinfo=UTC)
REASON = CLOSE_REASONS[0]
S = TicketStatus


def utc(day: int, hour: int, minute: int = 0, month: int = 12) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=UTC)


@pytest.fixture
def calendar() -> None:
    """Пн–пт рабочие весь 2026 год."""
    CalendarYear.objects.create(year=2026, calendar_id=uuid4(), version=1)
    first = date(2026, 1, 1)
    CalendarDayCopy.objects.bulk_create(
        CalendarDayCopy(day=day, is_working=day.weekday() < 5)
        for day in (first + timedelta(days=n) for n in range(365))
    )


def staff(role: StaffRole, name: str, blocked: bool = False) -> StaffMember:
    return StaffMember.objects.create(
        full_name=name, yandex_login=f"{uuid4().hex}@osla.example", role=role,
        is_blocked=blocked, blocked_at=NOW if blocked else None,
    )  # fmt: skip


def company(name: str, created: datetime = LONG_AGO, **over: Any) -> ClientCompany:
    return ClientCompany.objects.create(
        **({"id": uuid4(), "name": name, "type": "CUSTOMER", "core_created_at": created,
            "core_updated_at": created} | over)
    )  # fmt: skip


def assign(
    of: ClientCompany, operator: StaffMember, starts: datetime = LONG_AGO, ends: Any = None
) -> None:
    CompanyAssignment.objects.create(
        company_id=of.id, operator=operator, starts_at=starts, ends_at=ends
    )


def stage(of: ClientCompany, at: Stage, reached: datetime) -> None:
    CompanyStage.objects.create(company_id=of.id, stage=at, reached_at=reached, source="events")


def user() -> ClientUser:
    return ClientUser.objects.create(
        id=uuid4(), full_name="Петров", email=f"{uuid4().hex}@example.test", is_active=True,
        is_blocked=False, core_created_at=LONG_AGO,
    )  # fmt: skip


def ticket(
    of: ClientCompany, assignee: StaffMember | None, created: datetime, **over: Any
) -> Ticket:
    made = Ticket.objects.create(
        **({"company": of, "author": user(), "subject": "Секретная тема", "assignee": assignee,
            "type": TicketType.TECHNICAL} | over)
    )  # fmt: skip
    Ticket.objects.filter(pk=made.pk).update(created_at=created)
    return made


def message(of: ClientCompany, author: StaffMember, at: datetime, note: bool = False) -> None:
    entry = ContactEntry.objects.create(
        company_id=of.id, author=author, text="x",
        channel=ContactEntry.Channel.NOTE if note else ContactEntry.Channel.OPERATOR_MESSAGE,
        recipient=None if note else user(),
    )  # fmt: skip
    ContactEntry.objects.filter(pk=entry.pk).update(created_at=at)


def reply(to: Ticket, author: StaffMember, at: datetime) -> None:
    sent = TicketMessage.objects.create(ticket=to, sender="operator", staff=author, text="x")
    TicketMessage.objects.filter(pk=sent.pk).update(created_at=at)


def row(body: dict[str, Any], member: StaffMember) -> dict[str, Any]:
    rows: list[dict[str, Any]] = body["operators"]
    (found,) = [r for r in rows if r["id"] == str(member.pk)]
    return found


def client_for(member: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=member)  # type: ignore[arg-type]
    return api


# --- Доступ и журнал ---


@pytest.mark.parametrize(
    ("role", "status", "scope"),
    [
        (StaffRole.LEAD, 200, "service"),
        (StaffRole.OPERATOR, 200, "own"),
        (StaffRole.ENGINEER, 403, None),
        (StaffRole.ADMIN, 403, None),
        (StaffRole.AUDITOR, 403, None),
    ],
)
def test_only_lead_and_operator_see_dashboard(
    role: StaffRole, status: int, scope: str | None
) -> None:
    member = staff(role, "Сотрудник")

    response = client_for(member).get("/api/v1/dashboard/")

    assert response.status_code == status
    viewed = AuditEntry.objects.filter(action=AuditAction.DASHBOARD_VIEWED)
    if scope is None:
        assert not viewed.exists()
    else:
        assert response.json()["scope"] == scope
        (entry,) = viewed
        assert (entry.actor_id, entry.details) == (member.pk, {"scope": scope})


def test_blocked_lead_is_refused() -> None:
    lead = staff(StaffRole.LEAD, "Руководитель", blocked=True)

    assert client_for(lead).get("/api/v1/dashboard/").status_code == 403


def test_lead_without_data_sees_active_operators_only() -> None:
    lead = staff(StaffRole.LEAD, "Руководитель")
    staff(StaffRole.OPERATOR, "Борис")
    staff(StaffRole.OPERATOR, "Анна")
    staff(StaffRole.OPERATOR, "Уволенный", blocked=True)
    staff(StaffRole.ENGINEER, "Инженер")

    body = dashboard.build(lead, NOW)

    assert body["summary"] == {
        "openTickets": 0, "overdueTickets": 0, "companiesWithoutOwner": 0, "stuckCompanies": 0,
        "applicationsWithoutContact": 0,
    }  # fmt: skip
    assert [r["name"] for r in body["operators"]] == ["Анна", "Борис"]
    assert body["operators"][0] | {"id": "-"} == {
        "id": "-", "name": "Анна", "companies": 0, "openTickets": 0,
        "firstResponseMedianMinutes": None, "normMet": 0, "normTotal": 0,
        "resolvedFirstTime": 0, "reopened": 0, "escalated": 0, "ratingCount": 0, "ratingSum": 0,
        "companiesActivated": 0, "blockersRemoved": 0, "signalsReacted": 0, "signalsTotal": 0,
        "applicationsReceived": 0, "contactOnTime": 0, "contactTotal": 0,
        "applicationsActivated": 0,
    }  # fmt: skip
    assert body["attention"] == []


# --- Итог и очередь внимания ---


@pytest.fixture
def service() -> dict[str, Any]:
    lead = staff(StaffRole.LEAD, "Руководитель")
    anna, boris = staff(StaffRole.OPERATOR, "Анна"), staff(StaffRole.OPERATOR, "Борис")
    stuck = company("Застрявшая", created=NOW - timedelta(days=3))
    calm = company("Спокойная", created=NOW - timedelta(hours=2))
    orphan = company("Без ответственного", created=NOW - timedelta(hours=1))
    removed = company("Удалённая", created=NOW - timedelta(days=3), removed_at=NOW)
    assign(stuck, anna)
    assign(calm, boris)
    assign(removed, anna)
    late = ticket(stuck, anna, utc(17, 7), first_response_due_at=utc(18, 8))
    ticket(calm, boris, utc(17, 7), first_response_due_at=utc(18, 8),
           first_responded_at=utc(17, 8), status=S.IN_PROGRESS)  # fmt: skip
    ticket(calm, boris, utc(18, 7), first_response_due_at=NOW + timedelta(hours=1))
    ticket(stuck, anna, utc(10, 7), status=S.CLOSED, close_reason=REASON, resolved_at=utc(11, 7),
           first_response_due_at=utc(10, 8))  # fmt: skip
    ticket(removed, anna, utc(17, 7), first_response_due_at=utc(18, 8))
    return {"lead": lead, "anna": anna, "boris": boris, "stuck": stuck, "calm": calm,
            "orphan": orphan, "late": late}  # fmt: skip


def test_lead_sees_service_summary_and_attention(service: dict[str, Any]) -> None:
    body = dashboard.build(service["lead"], NOW)

    assert body["scope"] == "service"
    assert body["summary"] == {
        "openTickets": 3, "overdueTickets": 1, "companiesWithoutOwner": 1, "stuckCompanies": 1,
        "applicationsWithoutContact": 0,
    }  # fmt: skip
    late, stuck, orphan = service["late"], service["stuck"], service["orphan"]
    assert body["attention"] == [
        {"id": f"overdue_ticket:{late.id}", "kind": "overdue_ticket",
         "title": f"№{late.number} · Застрявшая", "link": f"/tickets/{late.id}",
         "operatorName": "Анна"},
        {"id": f"stuck_company:{stuck.id}", "kind": "stuck_company", "title": "Застрявшая",
         "link": f"/companies/{stuck.id}", "operatorName": "Анна"},
        {"id": f"no_owner:{orphan.id}", "kind": "no_owner", "title": "Без ответственного",
         "link": f"/companies/{orphan.id}", "operatorName": None},
    ]  # fmt: skip
    assert "Секретная тема" not in str(body)


def test_operator_sees_own_row_and_own_cases(service: dict[str, Any]) -> None:
    body = dashboard.build(service["boris"], NOW)

    assert body["scope"] == "own"
    assert [r["name"] for r in body["operators"]] == ["Борис"]
    assert body["summary"] == {
        "openTickets": 2, "overdueTickets": 0, "companiesWithoutOwner": 0, "stuckCompanies": 0,
        "applicationsWithoutContact": 0,
    }  # fmt: skip
    assert body["attention"] == []
    assert row(body, service["boris"])["companies"] == 1


def test_substitute_sees_cases_of_the_absent_operator(service: dict[str, Any]) -> None:
    from support.models import Substitution

    Substitution.objects.create(
        absent=service["anna"], substitute=service["boris"],
        starts_at=NOW - timedelta(days=1), ends_at=NOW + timedelta(days=1),
    )  # fmt: skip

    body = dashboard.build(service["boris"], NOW)

    assert [a["kind"] for a in body["attention"]] == ["overdue_ticket", "stuck_company"]
    assert [r["name"] for r in body["operators"]] == ["Борис"]


# --- Обращения в строке оператора ---


def test_ticket_metrics_of_the_period(calendar: None) -> None:
    lead = staff(StaffRole.LEAD, "Руководитель")
    anna, boris = staff(StaffRole.OPERATOR, "Анна"), staff(StaffRole.OPERATOR, "Борис")
    engineer = staff(StaffRole.ENGINEER, "Инженер")
    own = company("Своя")
    # Пн 14.12, 10:00 МСК: ответ через час, в срок; решено, оценка 5, блокирующее.
    ticket(own, anna, utc(14, 7), type=TicketType.BLOCKING, first_response_due_at=utc(14, 11),
           first_responded_at=utc(14, 8), status=S.RESOLVED, close_reason=REASON,
           resolved_at=utc(15, 7), rating=5)  # fmt: skip
    # Вт 15.12: ответ через 2 часа, позже срока; открыто повторно и снова в работе.
    ticket(own, anna, utc(15, 7), first_response_due_at=utc(15, 8),
           first_responded_at=utc(15, 9), status=S.IN_PROGRESS, reopened=1)  # fmt: skip
    # Ср 16.12: ответ через 30 минут; решено после двух повторных открытий, оценка 3.
    ticket(own, anna, utc(16, 7), first_response_due_at=utc(16, 8),
           first_responded_at=utc(16, 7, 30), status=S.CLOSED, close_reason=REASON,
           resolved_at=utc(17, 7), reopened=2, rating=3)  # fmt: skip
    # Срок прошёл сегодня, ответа нет.
    ticket(own, anna, utc(17, 7), first_response_due_at=utc(18, 10))
    # Срок не рассчитан: только в открытых.
    ticket(own, anna, utc(17, 7))
    # Решено ровно на границе периода и раньше неё — вне периода.
    ticket(own, anna, utc(1, 7, month=10), type=TicketType.BLOCKING,
           first_response_due_at=utc(1, 8, month=10), first_responded_at=utc(1, 7, month=10),
           status=S.CLOSED, close_reason=REASON, resolved_at=NOW - PERIOD, rating=1)  # fmt: skip
    # Пришло в пятницу в 19:00 МСК, ответ в понедельник в 10:45: только 45 рабочих минут.
    ticket(own, boris, utc(11, 16), first_response_due_at=utc(14, 8),
           first_responded_at=utc(14, 7, 45), status=S.IN_PROGRESS)  # fmt: skip
    for opened in (utc(10, 7), NOW - PERIOD):
        Escalation.objects.create(company_id=own.id, engineer=engineer, opened_by=anna,
                                  opened_at=opened, due_at=opened + timedelta(days=1),
                                  closed_at=opened + timedelta(hours=1))  # fmt: skip

    body = dashboard.build(lead, NOW)

    assert row(body, anna) | {"id": "-"} == {
        "id": "-", "name": "Анна", "companies": 0, "openTickets": 3,
        "firstResponseMedianMinutes": 60, "normMet": 2, "normTotal": 4,
        "resolvedFirstTime": 1, "reopened": 2, "escalated": 1, "ratingCount": 2, "ratingSum": 8,
        "companiesActivated": 0, "blockersRemoved": 1, "signalsReacted": 0, "signalsTotal": 0,
        "applicationsReceived": 0, "contactOnTime": 0, "contactTotal": 0,
        "applicationsActivated": 0,
    }  # fmt: skip
    boris_row = row(body, boris)
    assert (boris_row["firstResponseMedianMinutes"], boris_row["normMet"]) == (45, 1)


def test_without_calendar_minutes_are_skipped_not_failed() -> None:
    lead = staff(StaffRole.LEAD, "Руководитель")
    anna = staff(StaffRole.OPERATOR, "Анна")
    ticket(company("Своя"), anna, utc(14, 7), first_response_due_at=utc(14, 11),
           first_responded_at=utc(14, 8), status=S.IN_PROGRESS)  # fmt: skip

    found = row(dashboard.build(lead, NOW), anna)

    assert (found["firstResponseMedianMinutes"], found["normMet"], found["normTotal"]) == (
        None, 1, 1)  # fmt: skip


# --- Компании в строке оператора ---


def test_activation_and_reaction_go_to_the_owner_at_that_moment(calendar: None) -> None:
    lead = staff(StaffRole.LEAD, "Руководитель")
    anna, boris = staff(StaffRole.OPERATOR, "Анна"), staff(StaffRole.OPERATOR, "Борис")
    # Застряла в ср 2.12 10:00 МСК, сообщение в чт 3.12 — реакция; активирована 4.12.
    reacted = company("Отреагировали", created=utc(1, 7))
    stage(reacted, Stage.ADMIN_LOGGED_IN, utc(3, 7))
    stage(reacted, Stage.FIRST_VALUE, utc(3, 8))
    stage(reacted, Stage.ACTIVATED, utc(4, 7))
    message(reacted, anna, utc(3, 9))
    assign(reacted, anna)
    # Застряла во вт 8.12; заметка не контакт, сообщение после окна (чт 10.12 10:00 МСК).
    missed = company("Пропустили", created=utc(7, 7))
    stage(missed, Stage.ADMIN_LOGGED_IN, utc(10, 12))
    stage(missed, Stage.REGULAR_WORK, utc(10, 13))
    message(missed, anna, utc(8, 8), note=True)
    message(missed, anna, utc(10, 7, 1))
    assign(missed, anna)
    # Застряла при Борисе, он ответил в обращении; потом передана Анне и активирована при ней.
    handed = company("Передали", created=utc(7, 7))
    stage(handed, Stage.ACTIVATED, utc(10, 7))
    reply(ticket(handed, boris, utc(8, 7)), boris, utc(8, 8))
    assign(handed, boris, ends=utc(9, 7))
    assign(handed, anna, starts=utc(9, 7))
    # Застряла и активирована, пока ответственного не было; закреплена потом — не в счёт.
    adopted = company("Взяли позже", created=utc(7, 7))
    stage(adopted, Stage.ACTIVATED, utc(10, 7))
    assign(adopted, anna, starts=utc(12, 7))
    # Застряла и активирована до периода — не в счёт.
    company_old = company("Давняя", created=utc(1, 7, month=10))
    stage(company_old, Stage.ACTIVATED, utc(1, 7, month=11))
    assign(company_old, anna)
    # Без ответственного и удалённая — ни в чьей строке.
    company("Ничья", created=utc(7, 7))
    gone = company("Удалённая", created=utc(7, 7), removed_at=NOW)
    stage(gone, Stage.ACTIVATED, utc(10, 7))
    assign(gone, anna)

    body = dashboard.build(lead, NOW)

    assert {k: row(body, anna)[k] for k in ("companies", "companiesActivated",
                                            "signalsReacted", "signalsTotal")} == {
        "companies": 5, "companiesActivated": 2, "signalsReacted": 1, "signalsTotal": 2,
    }  # fmt: skip
    assert {k: row(body, boris)[k] for k in ("companies", "companiesActivated",
                                             "signalsReacted", "signalsTotal")} == {
        "companies": 0, "companiesActivated": 0, "signalsReacted": 1, "signalsTotal": 1,
    }  # fmt: skip


def test_open_reaction_window_is_not_counted_yet(calendar: None) -> None:
    lead = staff(StaffRole.LEAD, "Руководитель")
    anna = staff(StaffRole.OPERATOR, "Анна")
    # Застряла в чт 17.12 15:00 МСК: окно до пн 21.12, контакта ещё нет.
    fresh = company("Свежая", created=utc(16, 12))
    assign(fresh, anna)

    found = row(dashboard.build(lead, NOW), anna)

    assert (found["signalsReacted"], found["signalsTotal"]) == (0, 0)


def test_without_calendar_reaction_window_is_skipped() -> None:
    lead = staff(StaffRole.LEAD, "Руководитель")
    anna = staff(StaffRole.OPERATOR, "Анна")
    assign(company("Застрявшая", created=utc(1, 7)), anna)

    found = row(dashboard.build(lead, NOW), anna)

    assert (found["signalsReacted"], found["signalsTotal"]) == (0, 0)


def event(of: Ticket, at: datetime, kind: str, before: str, after: str, mocker: Any) -> None:
    """Событие истории задним числом: таблица только дописывается, время ставит модель."""
    clock = mocker.patch("django.utils.timezone.now", return_value=at)
    TicketEvent.objects.create(ticket=of, kind=kind, before=before, after=after)
    mocker.stop(clock)


def test_quality_by_history_of_visible_companies(calendar: None, mocker: Any) -> None:
    lead = staff(StaffRole.LEAD, "Руководитель")
    anna = staff(StaffRole.OPERATOR, "Анна")
    mine, other = company("СК Монолит"), company("СК Восток")
    assign(mine, anna)
    disk = ProductSection.objects.get(code="disk")
    # Пн 14.12, 10:00 → «Решено» в 12:00 того же дня: 120 рабочих минут.
    solved = ticket(
        mine,
        anna,
        utc(14, 10),
        section=disk,
        status=S.RESOLVED.value,
        close_reason=REASON,
        resolved_at=utc(14, 12),
    )
    event(solved, utc(14, 12), "status", S.NEW.value, S.RESOLVED.value, mocker)
    waiting = ticket(other, None, utc(15, 10), status=S.WAITING_STAFF.value)
    event(waiting, utc(15, 11), "status", S.NEW.value, S.WAITING_STAFF.value, mocker)
    event(solved, LONG_AGO, "type", "", "", mocker)  # начало истории — до периода

    service = dashboard.build(lead, NOW)["quality"]
    own = dashboard.build(anna, NOW)["quality"]

    assert service["resolutionMedianMinutes"] == 120
    assert service["handedOver"] == {"count": 1, "total": 2}
    assert service["reopened"] == {"count": 0, "total": 1}
    assert service["backlogNow"] == 1 and service["backlogAtStart"] == 0
    assert service["sections"] == [{"code": "disk", "name": "Диск", "count": 1}]
    assert service["noSection"] == 1
    # Оператор видит только свои компании.
    assert own["handedOver"] == {"count": 0, "total": 1} and own["backlogNow"] == 0


def test_quality_without_history_shows_dashes(calendar: None) -> None:
    lead = staff(StaffRole.LEAD, "Руководитель")
    ticket(company("СК Монолит"), None, utc(14, 10))
    body = dashboard.build(lead, NOW)["quality"]
    assert body["historySince"] is None
    assert body["handedOver"] is body["reopened"] is body["backlogAtStart"] is None
    assert body["backlogNow"] == 1


def test_quality_without_calendar_skips_resolution_time(mocker: Any) -> None:
    lead = staff(StaffRole.LEAD, "Руководитель")
    solved = ticket(
        company("СК Монолит"), None, utc(14, 10),
        status=S.RESOLVED.value, close_reason=REASON, resolved_at=utc(14, 12),
    )  # fmt: skip
    event(solved, LONG_AGO, "type", "", "", mocker)
    event(solved, utc(14, 12), "status", S.NEW.value, S.RESOLVED.value, mocker)
    body = dashboard.build(lead, NOW)["quality"]
    assert body["resolutionMedianMinutes"] is None
    assert body["reopened"] == {"count": 0, "total": 1}


def test_time_to_first_value_by_visible_companies_without_ticket_history() -> None:
    """TTFV считается и без истории обращений; оператор видит только свои компании (#243)."""
    lead, anna = staff(StaffRole.LEAD, "Руководитель"), staff(StaffRole.OPERATOR, "Анна")
    own = company("Своя", created=utc(10, 10))
    other = company("Чужая", created=utc(12, 10))
    early = company("Давняя", created=LONG_AGO)
    assign(own, anna)
    stage(own, Stage.FIRST_VALUE, utc(10, 12))
    stage(other, Stage.FIRST_VALUE, utc(13, 10))
    stage(early, Stage.FIRST_VALUE, LONG_AGO + timedelta(hours=1))  # до периода

    service = dashboard.build(lead, NOW)["quality"]
    assert service["historySince"] is None
    assert service["timeToFirstValue"] == {"medianMinutes": (120 + 24 * 60) // 2, "companies": 2}
    assert dashboard.build(anna, NOW)["quality"]["timeToFirstValue"] == {
        "medianMinutes": 120, "companies": 1,
    }  # fmt: skip
