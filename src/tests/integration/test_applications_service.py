"""Операции над заявками: распределение, срок, контакт, статус, переназначение (#105)."""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from support import applications as ops
from support.applications import NewApplication, create_application
from support.locks import ASSIGNMENT_LOCK
from support.models import (
    Application,
    ApplicationEvent,
    ClientCompany,
    CompanyAssignment,
    CompanyStage,
    StaffMember,
    Substitution,
)
from support.services.applications import (
    ApplicationRuleError,
    ApplicationSource,
    ApplicationStatus,
    RejectReason,
)
from support.services.business_time import CalendarDay, WorkSchedule
from support.services.funnel import Stage
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

MSK = ZoneInfo("Europe/Moscow")
SCHEDULE = WorkSchedule(timezone=MSK, day_start=time(10), day_end=time(19))
INN, INN2 = "7707083893", "500100732259"
S = ApplicationStatus
SRC = ApplicationSource


class Calendar:
    """Будни рабочие, выходные и ``holidays`` — нет; дат вне ``known`` календарь не знает."""

    def __init__(self, holidays: tuple[date, ...] = (), known: bool = True) -> None:
        self.holidays, self.known = holidays, known

    def day(self, value: date) -> CalendarDay | None:
        if not self.known:
            return None
        return CalendarDay(is_working=value.weekday() < 5 and value not in self.holidays)


def staff(role: StaffRole = StaffRole.OPERATOR, **over: Any) -> StaffMember:
    if over.get("is_blocked"):
        over.setdefault("blocked_at", timezone.now())
    return StaffMember.objects.create(
        full_name="Сотрудник", yandex_login=f"{uuid4().hex[:8]}@osla.example", role=role, **over
    )


def data(**over: Any) -> NewApplication:
    fields: dict[str, Any] = {
        "source": SRC.SITE,
        "received_at": timezone.now(),
        "organization": "ООО «Ромашка»",
        "inn": INN,
        "contact_name": "Иванова Анна",
        "contact_phone": "+7 (900) 123-45-67",
        "contact_email": "anna@example.test",
        "services": "Задачник и Диск",
    }
    return NewApplication(**with_consent(fields | over))


def with_consent(fields: dict[str, Any]) -> dict[str, Any]:
    """Заявке с сайта — подтверждение согласия и id сайта, как их передаёт сервер сайта."""
    if fields["source"] != SRC.SITE:
        return fields
    consent = {"consent_version": "2026-12", "consent_at": timezone.now(),
               "site_request_id": uuid4().hex}  # fmt: skip
    return consent | fields


def create(by: StaffMember | None = None, calendar: Any = None, **over: Any) -> Application:
    return create_application(data(**over), by, schedule=SCHEDULE, calendar=calendar or Calendar())


def company_of(operator: StaffMember, inn: str | None = INN, **over: Any) -> ClientCompany:
    now = timezone.now()
    company = ClientCompany.objects.create(
        id=uuid4(), name="СК", type="CUSTOMER", inn=inn, core_created_at=now, core_updated_at=now
    )
    CompanyAssignment.objects.create(
        company_id=company.id, operator=operator, starts_at=now - timedelta(days=1), **over
    )
    return company


# --- распределение ---


def test_site_application_goes_to_the_lowest_load() -> None:
    busy, free = staff(), staff()
    company_of(busy, inn=None)

    app = create()

    assert (app.assignee, app.status, app.first_contact_at) == (free, S.NEW, None)
    assert app.assigned_at is not None
    assert [e.kind for e in app.events.all()] == ["created", "assigned"]
    assert str(app) == f"Заявка №{app.number}"
    assert app.events.get(kind="assigned").details["reason"] == "load"


def test_blocked_absent_and_other_roles_are_skipped() -> None:
    staff(is_blocked=True)
    absent, substitute = staff(), staff()
    now = timezone.now()
    Substitution.objects.create(
        absent=absent, substitute=substitute, starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(days=1),
    )  # fmt: skip
    staff(StaffRole.LEAD)
    staff(StaffRole.ENGINEER)

    assert create().assignee == substitute


def test_nobody_to_assign_leaves_it_to_the_lead() -> None:
    staff(StaffRole.LEAD)

    app = create()

    assert app.assignee is None and app.assigned_at is None
    assert [e.kind for e in app.events.all()] == ["created"]


def test_activated_companies_and_ended_assignments_do_not_count() -> None:
    first, second = staff(), staff()
    activated = company_of(first, inn=None)
    CompanyStage.objects.create(
        company_id=activated.id, stage=Stage.ACTIVATED, reached_at=timezone.now(), source="events"
    )
    company_of(first, inn=None, ends_at=timezone.now() - timedelta(minutes=1))
    company_of(second, inn=None)

    assert create(inn=INN2).assignee == first


def test_closed_applications_do_not_count() -> None:
    first, second = staff(), staff()
    company_of(second, inn=None)
    old = create(inn=INN2)
    ops.change_status(old.pk, first, S.SPAM)

    assert old.assignee == first
    assert create().assignee == first


def test_equal_load_alternates_by_who_waited_longest() -> None:
    first, second = staff(), staff()

    a = create(inn=INN)
    ops.change_status(a.pk, first, S.SPAM)
    b = create(inn=INN2)

    assert {a.assignee, b.assignee} == {first, second}


def test_same_inn_goes_to_the_owner_of_the_open_application() -> None:
    owner, other = staff(), staff()
    company_of(owner, inn=None)
    company_of(owner, inn=None)
    first = create_application(
        data(source=SRC.PHONE), owner, schedule=SCHEDULE, calendar=Calendar()
    )

    app = create()

    assert first.assignee == owner and app.assignee == owner
    assert app.events.get(kind="assigned").details["reason"] == "inn"
    assert other != owner


def test_same_inn_goes_to_the_owner_of_the_company_with_spaces_in_core_inn() -> None:
    owner, _ = staff(), staff()
    company_of(owner, inn=" 7707 083893")
    company_of(owner, inn=None)

    assert create().assignee == owner


def test_same_inn_owner_who_is_blocked_is_ignored() -> None:
    owner, other = staff(), staff()
    company_of(owner)
    owner.is_blocked, owner.blocked_at = True, timezone.now()
    owner.save()

    assert create().assignee == other


def test_manual_application_stays_with_its_account_manager_in_work() -> None:
    author, idle = staff(), staff()
    company_of(author, inn=None)
    received = timezone.now() - timedelta(hours=1)

    app = create(by=author, source=SRC.PHONE, received_at=received)

    assert (app.assignee, app.status, app.first_contact_at) == (author, S.IN_WORK, received)
    assert app.created_by == author and idle != author
    contact = app.events.get(kind="contact")
    assert (contact.staff, contact.channel) == (author, "phone")


def test_application_by_the_lead_is_distributed() -> None:
    lead, manager = staff(StaffRole.LEAD), staff()

    app = create(by=lead, source=SRC.EMAIL)

    assert (app.assignee, app.status, app.created_by) == (manager, S.NEW, lead)


def test_assignment_takes_the_advisory_lock() -> None:
    staff()
    with transaction.atomic():
        create()
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = %s "
                "AND pid = pg_backend_pid()",
                [ASSIGNMENT_LOCK],
            )
            assert cursor.fetchone()[0] == 1


# --- срок первого контакта ---


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=MSK)


def due(received: datetime, calendar: Any = None) -> datetime | None:
    staff()
    app = create(calendar=calendar, received_at=received)
    return app.first_contact_due_at


@pytest.mark.parametrize(
    ("received", "expected"),
    [
        (at(15, 11), at(15, 13)),  # вторник днём — плюс два часа
        (at(15, 18, 30), at(16, 11, 30)),  # полчаса сегодня, полтора — завтра
        (at(15, 21), at(16, 12)),  # ночью — от начала следующего рабочего дня
        (at(12, 12), at(14, 12)),  # суббота — с понедельника
    ],
)
def test_first_contact_due_in_two_working_hours(received: datetime, expected: datetime) -> None:
    assert due(received) == expected


def test_holiday_is_skipped() -> None:
    assert due(at(15, 21), Calendar(holidays=(date(2026, 12, 16),))) == at(17, 12)


def test_without_calendar_the_due_is_empty_and_only_the_number_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    staff()
    with caplog.at_level(logging.ERROR):
        app = create(calendar=Calendar(known=False))

    assert app.first_contact_due_at is None
    assert f"№{app.number}" in caplog.text
    # Телефон — целиком, хвостом и цифрами подряд: «900» бывает в номере и времени (#161).
    for value in ("Иванова", "anna@", app.contact_phone, "123-45-67", "9001234567", INN):
        assert value not in caplog.text


# --- проверка входа ---


def test_future_received_at_is_refused() -> None:
    with pytest.raises(ApplicationRuleError, match="будущем"):
        create(received_at=timezone.now() + timedelta(minutes=10))


@pytest.mark.parametrize("inn", ["7707083894", "", "12345"])
def test_bad_inn_is_refused(inn: str) -> None:
    with pytest.raises(ApplicationRuleError, match="ИНН"):
        create(inn=inn)


def test_inn_is_stored_normalized() -> None:
    assert create(inn=" 7707 083893 ").inn == INN


@pytest.mark.parametrize(
    "over",
    [
        {"organization": "О" * 256},
        {"contact_name": "И" * 151},
        {"contact_phone": "8" * 33},
        {"contact_phone": "звоните"},
        {"contact_phone": "()", "contact_email": ""},
        {"contact_email": "не почта"},
        {"services": "С" * 2001},
        {"contact_phone": "", "contact_email": ""},
        {"organization": ""},
        {"contact_name": ""},
    ],
)
def test_field_limits(over: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        create(**over)
    assert not Application.objects.exists()


def test_events_hold_no_personal_data() -> None:
    manager = staff()
    app = create(by=manager, source=SRC.PHONE)
    ops.change_status(app.pk, manager, S.REJECTED, reason=RejectReason.NO_ANSWER)

    stored = repr(list(ApplicationEvent.objects.values("details", "text", "channel")))
    # Телефон — целиком, хвостом и цифрами подряд: «900» бывает в UUID исполнителя (#161).
    for value in ("Иванова", "anna@", app.contact_phone, "123-45-67", "9001234567", "Ромашка"):
        assert value not in stored


# --- контакт ---


def test_first_contact_moves_new_to_in_work_once() -> None:
    manager = staff()
    app = create()

    ops.record_contact(app.pk, manager, SRC.PHONE, "Договорились о демо")
    first = Application.objects.get().first_contact_at
    ops.record_contact(app.pk, manager, SRC.EMAIL, "Отправил презентацию")

    app.refresh_from_db()
    assert (app.status, app.first_contact_at) == (S.IN_WORK, first)
    assert app.events.filter(kind="contact").count() == 2


def test_lead_contact_on_unassigned_application_does_not_assign() -> None:
    lead = staff(StaffRole.LEAD)
    app = create()

    ops.record_contact(app.pk, lead, SRC.PHONE, "Позвонил сам")

    app.refresh_from_db()
    assert (app.status, app.assignee) == (S.IN_WORK, None)


def test_contact_text_is_limited_and_channel_is_not_site() -> None:
    manager = staff()
    app = create()
    with pytest.raises(ValidationError):
        ops.record_contact(app.pk, manager, SRC.PHONE, "т" * 2001)
    with pytest.raises(ApplicationRuleError, match="Канал"):
        ops.record_contact(app.pk, manager, SRC.SITE, "")


def test_contact_on_closed_application_is_refused() -> None:
    manager = staff()
    app = create()
    ops.change_status(app.pk, manager, S.SPAM)

    with pytest.raises(ApplicationRuleError, match="закрыта"):
        ops.record_contact(app.pk, manager, SRC.PHONE, "")


# --- статус ---


def test_reject_needs_a_reason_and_sets_closed_at() -> None:
    manager = staff()
    app = create()
    with pytest.raises(ApplicationRuleError, match="Причина"):
        ops.change_status(app.pk, manager, S.REJECTED)
    with pytest.raises(ApplicationRuleError, match="Причина"):
        ops.change_status(app.pk, manager, S.SPAM, reason=RejectReason.NOT_TARGET)

    ops.change_status(app.pk, manager, S.REJECTED, reason=RejectReason.CHANGED_MIND)

    app.refresh_from_db()
    assert (app.status, app.reject_reason) == (S.REJECTED, "changed_mind")
    assert app.closed_at is not None
    assert app.events.get(kind="status").details == {
        "from": "new", "to": "rejected", "reason": "changed_mind", "original": None}  # fmt: skip


def test_duplicate_needs_an_original_with_the_same_inn() -> None:
    manager = staff()
    original, app, other = create(), create(), create(inn=INN2)

    with pytest.raises(ApplicationRuleError, match="основная"):
        ops.change_status(app.pk, manager, S.DUPLICATE)
    with pytest.raises(ApplicationRuleError, match="не найдена"):
        ops.change_status(app.pk, manager, S.DUPLICATE, original_id=uuid4())
    for wrong in (other, app):
        with pytest.raises(ApplicationRuleError, match="не найдена"):
            ops.change_status(app.pk, manager, S.DUPLICATE, original_id=wrong.pk)
    with pytest.raises(ApplicationRuleError, match="основная"):
        ops.change_status(app.pk, manager, S.SPAM, original_id=original.pk)

    ops.change_status(app.pk, manager, S.DUPLICATE, original_id=original.pk)

    app.refresh_from_db()
    assert app.duplicate_of == original
    assert app.events.get(kind="status").details["original"] == original.number


@pytest.mark.parametrize("target", [S.NEW, S.IN_WORK, S.LINKED])
def test_only_closing_statuses_are_set_by_hand(target: S) -> None:
    app = create()
    with pytest.raises(ApplicationRuleError, match="недопустим"):
        ops.change_status(app.pk, staff(), target)


def test_closed_application_cannot_be_closed_again() -> None:
    manager = staff()
    app = create()
    ops.change_status(app.pk, manager, S.SPAM)

    with pytest.raises(ApplicationRuleError, match="закрыта"):
        ops.change_status(app.pk, manager, S.REJECTED, reason=RejectReason.NO_ANSWER)


# --- переназначение ---


def test_lead_reassigns_to_an_active_account_manager() -> None:
    first = staff()
    app = create()
    second, lead = staff(), staff(StaffRole.LEAD)

    ops.reassign(app.pk, lead, second.pk)

    app.refresh_from_db()
    assert app.assignee == second
    event = app.events.get(kind="reassigned")
    assert (event.staff, event.details) == (lead, {"from": str(first.pk), "to": str(second.pk)})


def test_reassign_refuses_inactive_targets_and_closed_applications() -> None:
    staff()
    app = create()
    lead = staff(StaffRole.LEAD)
    blocked = staff(is_blocked=True)
    for target in (blocked.pk, lead.pk, uuid4()):
        with pytest.raises(ApplicationRuleError, match="активного"):
            ops.reassign(app.pk, lead, target)

    ops.change_status(app.pk, lead, S.SPAM)
    with pytest.raises(ApplicationRuleError, match="закрыта"):
        ops.reassign(app.pk, lead, staff().pk)


def test_reassigned_application_counts_as_recently_received() -> None:
    first, second = staff(), staff()
    app = create()
    original = app.assignee
    target = second if original == first else first
    ops.reassign(app.pk, staff(StaffRole.LEAD), target.pk)
    ops.change_status(app.pk, first, S.SPAM)

    assert create(inn=INN2).assignee == original


def test_duplicates_are_deleted_with_their_original() -> None:
    """ADR-0015: дубль хранится, пока хранится основная заявка (удаление по сроку — часть 2)."""
    manager = staff()
    original, app = create(), create()
    ops.change_status(app.pk, manager, S.DUPLICATE, original_id=original.pk)

    original.delete()

    assert not Application.objects.exists()
    assert not ApplicationEvent.objects.exists()


def test_original_of_a_duplicate_must_not_be_closed() -> None:
    manager = staff()
    spam, app = create(), create()
    ops.change_status(spam.pk, manager, S.SPAM)

    with pytest.raises(ApplicationRuleError, match="открытая или связанная"):
        ops.change_status(app.pk, manager, S.DUPLICATE, original_id=spam.pk)
