"""Рабочие часы службы в консоли (#139, решения Архитектора 20.12.2026, ADR-0009)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from support import dashboard, tickets
from support.applications import create_application
from support.audit import acting_as
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    ClientUser,
    StaffMember,
    WorkHoursChange,
)
from support.models.audit import AuditBypassError
from support.services.business_time import (
    CalendarDay,
    WorkingMinutes,
    deadline,
    elapsed_working_minutes,
)
from support.services.tickets import TicketType, first_response_due
from support.services.visibility import StaffRole
from support.work_hours import NotAllowedError, WorkHoursError, change_hours, current_schedule
from tests.integration.test_applications_service import data

pytestmark = pytest.mark.django_db

URL = "/api/v1/work-hours/"
EVENING = (time(20), time(23, 45))  # не пересекается с часами окружения 10:00–19:00


class EveryDay:
    """Каждый день рабочий: тесты не зависят от дня недели."""

    def day(self, value: date) -> CalendarDay | None:
        return CalendarDay(is_working=True)


def member(role: StaffRole) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role.value}",
        yandex_login=f"{uuid4().hex[:8]}@osla.example",
        role=role,
    )


def api(role: StaffRole) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=member(role))  # type: ignore[arg-type]
    return client


def ticket() -> Any:
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    company = ClientCompany.objects.create(
        id=uuid4(), name="СК Монолит", type="CUSTOMER", core_created_at=t0, core_updated_at=t0
    )
    author = ClientUser.objects.create(
        id=uuid4(), full_name="Петров", email="p@example.test", is_active=True,
        is_blocked=False, core_created_at=t0,
    )  # fmt: skip
    return tickets.open_ticket(
        company=company, author=author, subject="Вопрос", ticket_type=TicketType.TECHNICAL,
        text="Текст", context={}, calendar=EveryDay(),
    )  # fmt: skip


# --- решение «только новые» ---


def test_new_hours_apply_to_new_tickets_and_keep_saved_deadlines() -> None:
    before = ticket()
    saved = before.first_response_due_at
    assert saved == first_response_due(
        TicketType.TECHNICAL, before.created_at, settings.SUPPORT_SCHEDULE, EveryDay()
    )

    change_hours(member(StaffRole.LEAD), *EVENING)
    after = ticket()

    before.refresh_from_db()
    assert before.first_response_due_at == saved  # сохранённый срок не пересчитан
    expected = first_response_due(
        TicketType.TECHNICAL, after.created_at, current_schedule(), EveryDay()
    )
    assert after.first_response_due_at == expected
    assert after.first_response_due_at != first_response_due(
        TicketType.TECHNICAL, after.created_at, settings.SUPPORT_SCHEDULE, EveryDay()
    )


def test_new_application_gets_the_new_hours() -> None:
    change_hours(member(StaffRole.ADMIN), *EVENING)
    app = create_application(data(), None, calendar=EveryDay())
    local = timezone.localtime(app.first_contact_due_at, settings.SUPPORT_SCHEDULE.timezone)
    assert EVENING[0] <= local.time() <= EVENING[1]


def test_metrics_of_a_past_day_keep_its_hours() -> None:
    # Изменение сегодня не трогает вчера: вчерашние 10:00–19:00 — 9 часов.
    change_hours(member(StaffRole.LEAD), *EVENING)
    tz = settings.SUPPORT_SCHEDULE.timezone
    yesterday = timezone.localdate(timezone=tz) - timedelta(days=1)
    start = datetime.combine(yesterday, time(0), tz)
    minutes = elapsed_working_minutes(
        start, start + timedelta(days=1), current_schedule(), EveryDay()
    )
    assert minutes == 9 * 60


def test_change_counts_for_the_whole_day_it_was_saved() -> None:
    # Граница точности (ADR-0009): утро дня изменения считается уже по новым часам.
    change_hours(member(StaffRole.LEAD), *EVENING)
    tz = settings.SUPPORT_SCHEDULE.timezone
    today = timezone.localdate(timezone=tz)
    morning = datetime.combine(today, time(10), tz)
    assert (
        elapsed_working_minutes(
            morning, morning + timedelta(hours=2), current_schedule(), EveryDay()
        )
        == 0
    )
    evening = datetime.combine(today, time(20), tz)
    assert deadline(evening, WorkingMinutes(30), current_schedule(), EveryDay()) == (
        evening + timedelta(minutes=30)
    )


# --- сервис ---


def test_without_changes_hours_come_from_the_environment() -> None:
    body = api(StaffRole.LEAD).get(URL).json()
    assert body == {
        "dayStart": "10:00", "dayEnd": "19:00", "timezone": "Europe/Moscow",
        "source": "environment", "changedAt": None, "changedBy": None,
    }  # fmt: skip


def test_versions_grow_and_the_same_hours_write_nothing() -> None:
    lead = member(StaffRole.LEAD)
    first = change_hours(lead, time(9), time(18))
    assert first is not None and first.version == 1
    assert change_hours(lead, time(9), time(18)) is None
    second = change_hours(lead, time(10), time(18))
    assert second is not None and second.version == 2
    assert [c.day_start for c in current_schedule().changes] == [time(9), time(10)]


def test_hours_are_checked() -> None:
    lead = member(StaffRole.LEAD)
    with pytest.raises(WorkHoursError, match="позже начала"):
        change_hours(lead, time(18), time(9))
    with pytest.raises(WorkHoursError, match="шагом 15 минут"):
        change_hours(lead, time(9, 10), time(18))


def test_history_cannot_be_edited_or_deleted() -> None:
    change = change_hours(member(StaffRole.LEAD), time(9), time(18))
    assert change is not None
    with acting_as(change.changed_by), pytest.raises(AuditBypassError):
        change.save()
    with pytest.raises(AuditBypassError):
        change.delete()
    with pytest.raises(AuditBypassError):
        WorkHoursChange.objects.all().delete()
    for sql in ("UPDATE support_workhourschange SET day_end = '20:00'",
                "DELETE FROM support_workhourschange"):  # fmt: skip
        with pytest.raises(Exception, match="запрещён"), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(sql)


def test_version_is_unique() -> None:
    lead = member(StaffRole.LEAD)
    change_hours(lead, time(9), time(18))
    duplicate = WorkHoursChange(
        version=1, day_start=time(8), day_end=time(17), changed_at=timezone.now(), changed_by=lead
    )
    with acting_as(lead), pytest.raises(ValidationError, match="Версия"):
        duplicate.save()
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO support_workhourschange (id, created_at, updated_at, version, day_start,"
            " day_end, changed_at, changed_by_id)"
            " SELECT gen_random_uuid(), now(), now(), 1, '08:00', '17:00', now(), %s",
            [str(lead.pk)],
        )


def test_dashboard_reads_the_history_once() -> None:
    lead = member(StaffRole.LEAD)
    now = timezone.now()
    with CaptureQueriesContext(connection) as plain:
        dashboard.build(lead, now)
    for start in (time(9), time(10), time(11)):
        change_hours(lead, start, time(18))
    with CaptureQueriesContext(connection) as with_history:
        dashboard.build(lead, now)
    assert len(with_history) == len(plain)


# --- API ---


def test_put_changes_hours_and_is_journaled() -> None:
    client = api(StaffRole.ADMIN)
    response = client.put(URL, {"dayStart": "09:00", "dayEnd": "18:00"}, format="json")
    assert response.status_code == 200
    body = response.json()
    assert (body["dayStart"], body["dayEnd"], body["source"]) == ("09:00", "18:00", "console")
    assert body["changedBy"]["fullName"]
    [entry] = AuditEntry.objects.filter(action=AuditAction.WORK_HOURS_CHANGED)
    assert entry.actor_role == "admin"
    assert entry.details == {"op": "created", "fields": []}


def test_put_refusals_explain_the_rule() -> None:
    client = api(StaffRole.LEAD)
    reversed_ = client.put(URL, {"dayStart": "18:00", "dayEnd": "09:00"}, format="json")
    assert reversed_.status_code == 400 and "позже начала" in str(reversed_.json())
    odd = client.put(URL, {"dayStart": "09:05", "dayEnd": "18:00"}, format="json")
    assert odd.status_code == 400 and "15 минут" in str(odd.json())
    assert client.put(URL, {"dayStart": "9", "dayEnd": "18:00"}, format="json").status_code == 400


@pytest.mark.parametrize("role", [StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.AUDITOR])
def test_other_roles_are_refused(role: StaffRole) -> None:
    client = api(role)
    assert client.get(URL).status_code == 403
    assert (
        client.put(URL, {"dayStart": "09:00", "dayEnd": "18:00"}, format="json").status_code == 403
    )
    assert not WorkHoursChange.objects.exists()


def test_history_out_of_date_order_still_builds_a_schedule() -> None:
    # Ревью #157: у старшей версии время изменения на день раньше (часы подов разошлись).
    lead = member(StaffRole.LEAD)
    now = timezone.now()
    change_hours(lead, time(9), time(18), now=now)
    change_hours(lead, time(11), time(17), now=now - timedelta(days=1))
    schedule = current_schedule()
    today = timezone.localdate(now, settings.SUPPORT_SCHEDULE.timezone)
    assert schedule.hours_on(today) == (time(11), time(17))
    assert api(StaffRole.LEAD).get(URL).json()["dayStart"] == "11:00"


def test_author_is_rechecked_under_the_lock() -> None:
    # Объект запроса мог устареть: роль и блокировку проверяем по базе (как в #125).
    lead = member(StaffRole.LEAD)
    stale = StaffMember.objects.get(pk=lead.pk)
    with acting_as(member(StaffRole.ADMIN)):
        lead.role = StaffRole.OPERATOR
        lead.save()
    with pytest.raises(NotAllowedError):
        change_hours(stale, time(9), time(18))
    client = APIClient()
    client.force_authenticate(user=stale)  # type: ignore[arg-type]
    response = client.put(URL, {"dayStart": "09:00", "dayEnd": "18:00"}, format="json")
    assert response.status_code == 403
    assert "меняют руководитель и администратор" in str(response.json())
    assert not WorkHoursChange.objects.exists()


# --- Рабочие часы сейчас: строка в шапке (#180) ----------------------------------------------

NOW_URL = "/api/v1/work-hours/now/"


class NoDays:
    """Календаря нет ни на один день."""

    def day(self, value: date) -> CalendarDay | None:
        return None


class Holidays:
    def day(self, value: date) -> CalendarDay | None:
        return CalendarDay(is_working=False)


@pytest.mark.parametrize("role", list(StaffRole))
def test_now_available_to_every_active_role(role: StaffRole, monkeypatch: Any) -> None:
    monkeypatch.setattr("support.api.work_hours.StoredCalendar", EveryDay)
    response = api(role).get(NOW_URL)
    assert response.status_code == 200
    assert set(response.json()) == {"dayStart", "dayEnd", "timezone", "workingNow"}


def test_now_requires_login() -> None:
    assert APIClient().get(NOW_URL).status_code in (401, 403)


def test_now_blocked_staff_denied() -> None:
    staff = member(StaffRole.OPERATOR)
    staff.is_blocked, staff.blocked_at = True, timezone.now()
    with acting_as(staff):
        staff.save()
    client = APIClient()
    client.force_authenticate(user=staff)  # type: ignore[arg-type]
    assert client.get(NOW_URL).status_code == 403


@pytest.mark.parametrize(
    ("moment", "calendar", "expected"),
    [
        (datetime(2026, 12, 15, 9, 0, tzinfo=UTC), EveryDay, True),  # 12:00 МСК
        (datetime(2026, 12, 15, 20, 0, tzinfo=UTC), EveryDay, False),  # 23:00 МСК
        (datetime(2026, 12, 15, 9, 0, tzinfo=UTC), Holidays, False),
        (datetime(2026, 12, 15, 9, 0, tzinfo=UTC), NoDays, None),
    ],
)
def test_now_working_moment(
    moment: datetime, calendar: type, expected: bool | None, monkeypatch: Any
) -> None:
    monkeypatch.setattr("support.api.work_hours.StoredCalendar", calendar)
    monkeypatch.setattr("support.api.work_hours.timezone.now", lambda: moment)
    body = api(StaffRole.OPERATOR).get(NOW_URL).json()
    assert body["workingNow"] is expected
    assert (body["dayStart"], body["dayEnd"]) == ("10:00", "19:00")


def test_now_follows_console_hours(monkeypatch: Any) -> None:
    monkeypatch.setattr("support.api.work_hours.StoredCalendar", EveryDay)
    with acting_as(lead := member(StaffRole.LEAD)):
        change_hours(lead, *EVENING)
    body = api(StaffRole.ENGINEER).get(NOW_URL).json()
    assert (body["dayStart"], body["dayEnd"]) == ("20:00", "23:45")
