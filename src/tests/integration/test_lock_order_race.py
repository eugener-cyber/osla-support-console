"""Единый порядок замков: операции ждут друг друга, а не обрывают (#312, ADR-0003).

В каждой паре первая операция останавливается между двумя замками и продолжает, только когда
вторая встала в очередь за её замком или уже закончила: исход не зависит от скорости машины.
Отдельный модуль без ``pytestmark``: тестам с потоками нужна база через ``allow_test_flush``.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Event
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from django.db import connection, transaction
from django.utils import timezone

from support import applications, deals, incidents, problems, staff_admin, staffing, tickets
from support.api import stages
from support.api.auth import _bind
from support.audit import acting_as, record
from support.models import (
    Application,
    AuditAction,
    AuditEntry,
    ClientCompany,
    CompanyAssignment,
    CompanyStage,
    Deal,
    Problem,
    StaffMember,
    Ticket,
)
from support.services.deals import DealClosedError
from support.services.tickets import TicketType
from support.services.visibility import StaffRole
from support.staff_admin import StaffChanges
from support.yandex.sync import sync_yandex360
from tests.integration.test_applications_service import INN, company_of, create, staff
from tests.integration.test_deals import new as new_deal
from tests.integration.test_ticket_routing import client_of, new

Gate = Callable[[], None]
WAITING_FOR_ME = (
    "SELECT 1 FROM pg_locks WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))"
)

# Без pg_stat_activity: внутри транзакции Postgres отдаёт его первый снимок, без новых соединений.
WAITING = (
    "SELECT count(DISTINCT pid) FROM pg_locks WHERE NOT granted AND pid IN (SELECT pid FROM "
    "pg_locks WHERE database = (SELECT oid FROM pg_database WHERE datname = current_database()))"
)


@dataclass(frozen=True)
class World:
    lead: StaffMember
    admin: StaffMember
    manager: StaffMember
    other: StaffMember
    company: ClientCompany
    ticket: Ticket


@pytest.fixture
def world(restore_truncate_guard: None, allow_test_flush: None) -> World:
    manager = staff()
    company = company_of(manager)
    return World(
        staff(StaffRole.LEAD), staff(StaffRole.ADMIN), manager, staff(), company,
        new(company, TicketType.CONSULTATION),
    )  # fmt: skip


def race(first: Callable[[Gate], object], second: Callable[[], object]) -> None:
    """``first`` зовёт переданную ей функцию там, где должна подождать ``second``."""
    paused = Event()
    results: list[Future[Any]] = []

    def gate() -> None:
        paused.set()
        until = time.monotonic() + 5
        with connection.cursor() as db:
            while time.monotonic() < until:
                db.execute(WAITING_FOR_ME)
                if db.fetchone() or (len(results) == 2 and results[1].done()):
                    return
                time.sleep(0.01)
        raise AssertionError("Вторая операция не дошла до замка")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results.append(pool.submit(alone, lambda: first(gate)))
        if not paused.wait(5):
            results[0].result(5)
            raise AssertionError("Первая операция не остановилась")
        results.append(pool.submit(alone, second))
        for result in results:
            result.result(15)


def alone(operation: Callable[[], Any]) -> Any:
    """Выполнить операцию в потоке и закрыть его соединение."""
    try:
        return operation()
    finally:
        connection.close()


def stopped(*operations: Future[Any]) -> None:
    """Дождаться, пока каждая операция закончит или встанет в очередь за замком."""
    until = time.monotonic() + 5
    with connection.cursor() as db:
        while time.monotonic() < until:
            db.execute(WAITING)
            waiting = db.fetchone()[0]
            if waiting + sum(operation.done() for operation in operations) >= len(operations):
                return
            time.sleep(0.01)
    raise AssertionError("Операции не дошли до замка")


def long_ago() -> datetime:
    return timezone.now() - timedelta(days=5000)


def _journal(ticket: Ticket, who: StaffMember) -> None:
    with acting_as(who):
        record(AuditAction.TICKET_CHANGED, company_id=ticket.company_id,
               object_type="support.ticket", object_id=str(ticket.pk))  # fmt: skip


def replying(world: World) -> Callable[[Gate], None]:
    """Ответ в обращении; пауза между строкой обращения и журналом."""

    def operation(gate: Gate) -> None:
        with transaction.atomic():
            tickets.operator_reply(world.ticket.pk, world.manager, "Ответ")
            gate()
            _journal(world.ticket, world.manager)

    return operation


def replied(world: World) -> Callable[[Gate], None]:
    """Тот же ответ; пауза с занятым журналом — перед проверкой внешних ключей."""

    def operation(gate: Gate) -> None:
        with transaction.atomic():
            tickets.operator_reply(world.ticket.pk, world.manager, "Ответ")
            _journal(world.ticket, world.manager)
            gate()

    return operation


def _assignee(world: World) -> Any:
    world.ticket.refresh_from_db()
    assert world.ticket.messages.filter(sender="operator").count() == 1  # ответ не потерян
    return world.ticket.assignee_id


def _application(world: World) -> Application:
    app = create()
    Application.objects.filter(pk=app.pk).update(assignee=world.other)
    return app


# --- обращение ↔ передача компании: строки обращений берутся до журнала ---


def test_reply_and_company_transfer(world: World) -> None:
    race(replying(world), lambda: staffing.assign_company(
        world.lead, world.company.id, world.other.pk))  # fmt: skip
    assert _assignee(world) == world.other.pk


def test_reply_and_application_link(world: World) -> None:
    app = _application(world)
    race(replying(world), lambda: applications.link_application(
        app.pk, world.company.id, world.lead))  # fmt: skip
    assert _assignee(world) == world.other.pk


def test_reply_and_role_change_with_removed_company(world: World) -> None:
    ClientCompany.objects.filter(pk=world.company.id).update(removed_at=timezone.now())
    race(replying(world), lambda: staff_admin.update_staff(
        world.admin, world.manager.pk, StaffChanges(role="engineer")))  # fmt: skip
    assert _assignee(world) is None


def test_role_change_with_two_removed_companies(world: World) -> None:
    """Обращения всех освобождаемых компаний берутся до первой записи: ответ — в той, чьё
    закрепление закрывается последним."""
    second = company_of(world.manager, inn=None)
    ticket = new(second, TicketType.CONSULTATION)
    last = max((world.ticket, ticket), key=lambda t: t.company_id)
    ClientCompany.objects.update(removed_at=timezone.now())

    def operation(gate: Gate) -> None:
        with transaction.atomic():
            tickets.operator_reply(last.pk, world.manager, "Ответ")
            gate()
            _journal(last, world.manager)

    race(operation, lambda: staff_admin.update_staff(
        world.admin, world.manager.pk, StaffChanges(role="engineer")))  # fmt: skip
    moved = AuditEntry.objects.filter(
        action=AuditAction.TICKET_CHANGED, details__reason="role_change"
    )
    assert {(e.object_id, e.company_id) for e in moved} == {
        (str(t.pk), t.company_id) for t in (world.ticket, ticket)
    }
    assert not Ticket.objects.exclude(assignee=None).exists()


def test_two_replies_and_company_transfer(world: World) -> None:
    """Обе стороны берут обращения по возрастанию id, как групповые действия."""
    high = world.ticket
    low = new(world.company, TicketType.CONSULTATION)
    while low.pk > high.pk:  # id случайные, а созданное раньше Postgres и отдаёт раньше
        low = new(world.company, TicketType.CONSULTATION)

    def operation(gate: Gate) -> None:
        with transaction.atomic():
            tickets.operator_reply(low.pk, world.manager, "Ответ")
            gate()
            tickets.operator_reply(high.pk, world.manager, "Ответ")
            _journal(low, world.manager)

    race(operation, lambda: staffing.assign_company(
        world.lead, world.company.id, world.other.pk))  # fmt: skip
    assert not Ticket.objects.exclude(assignee=world.other).exists()


def test_ticket_moving_to_the_previous_manager_goes_to_the_new_one(world: World) -> None:
    """Обращение ещё у инженера, когда передача начинается: блокировка только обращений
    прежнего аккаунт-менеджера его бы не увидела."""
    engineer = staff(StaffRole.ENGINEER)
    ticket = new(world.company, TicketType.TECHNICAL)
    assert ticket.assignee_id == engineer.pk

    def moving(gate: Gate) -> None:
        with transaction.atomic():
            tickets.change_type(
                ticket.pk,
                TicketType.CONSULTATION,
                lambda *_: None,
                staff=engineer,
                note="Это вопрос",
            )
            gate()

    race(moving, lambda: staffing.assign_company(world.lead, world.company.id, world.other.pk))
    ticket.refresh_from_db()
    assert ticket.assignee_id == world.other.pk


# --- внешний ключ при фиксации ↔ строка сотрудника, компании, проблемы ---


@pytest.mark.parametrize(
    ("changes", "field", "value"),
    [
        (StaffChanges(full_name="Новое Имя"), "full_name", "Новое Имя"),
        (StaffChanges(yandex_login="new@osla.example"), "yandex_login", "new@osla.example"),
    ],
)
def test_reply_and_edit_of_its_author(
    world: World, changes: StaffChanges, field: str, value: str
) -> None:
    race(replied(world), lambda: staff_admin.update_staff(world.admin, world.manager.pk, changes))
    world.manager.refresh_from_db()
    assert getattr(world.manager, field) == value
    assert _assignee(world) == world.manager.pk


def test_reply_and_role_change_of_its_author(world: World) -> None:
    ClientCompany.objects.filter(pk=world.company.id).update(removed_at=timezone.now())
    race(replied(world), lambda: staff_admin.update_staff(
        world.admin, world.manager.pk, StaffChanges(role="engineer")))  # fmt: skip
    world.manager.refresh_from_db()
    assert world.manager.role == "engineer"
    assert _assignee(world) is None


def test_reply_and_block_of_its_author(world: World) -> None:
    race(replied(world), lambda: staff_admin.set_blocked(
        world.admin, world.manager.pk, blocked=True))  # fmt: skip
    world.manager.refresh_from_db()
    assert world.manager.is_blocked
    assert _assignee(world) == world.manager.pk


def test_reply_and_first_login_of_its_author(world: World) -> None:
    race(replied(world), lambda: _bind(world.manager, "uid-1"))
    world.manager.refresh_from_db()
    assert world.manager.yandex_uid == "uid-1"
    assert _assignee(world) == world.manager.pk


def test_reply_and_transfer_of_another_company_of_its_author(world: World) -> None:
    second = company_of(world.manager)
    race(replied(world), lambda: staffing.assign_company(world.lead, second.id, world.other.pk))
    assert _assignee(world) == world.manager.pk
    assert CompanyAssignment.objects.filter(
        company_id=second.id, operator=world.other, ends_at=None
    ).exists()


def test_deal_link_and_company_transfer(world: World) -> None:
    deal = new_deal(staff(StaffRole.SALES), inn=INN)

    def linking(gate: Gate) -> None:
        with transaction.atomic():
            deals.link_company(world.lead, deal.pk, world.company.id)
            gate()

    race(linking, lambda: staffing.assign_company(world.lead, world.company.id, world.other.pk))
    assert Deal.objects.get(pk=deal.pk).company_id == world.company.id
    world.ticket.refresh_from_db()
    assert world.ticket.assignee_id == world.other.pk


def test_incident_declaration_and_problem_edit(world: World) -> None:
    with acting_as(world.lead):
        problem = problems.create_problem(world.lead, "Не открывается файл")

    def declaring(gate: Gate) -> None:
        with transaction.atomic():
            data = {"severity": 2, "title": "Сбой", "notice": "Чиним", "problem": problem.pk}
            with acting_as(world.lead):
                incidents.declare_incident(world.lead, data)
            _journal(world.ticket, world.lead)
            gate()

    def editing() -> None:
        with transaction.atomic():
            with acting_as(world.lead):
                problems.change_problem(problem.pk, world.lead, {"title": "Новое название"})
            _journal(world.ticket, world.lead)

    race(declaring, editing)
    assert Problem.objects.get(pk=problem.pk).title == "Новое название"


# --- сделки и их задачи (#328) ---


def pausing_before_deal(monkeypatch: pytest.MonkeyPatch, gate: Gate) -> None:
    """Остановить операцию перед блокировкой сделки."""
    locked = deals._locked

    def paused(deal_id: UUID) -> Deal:
        gate()
        return locked(deal_id)

    monkeypatch.setattr(deals, "_locked", paused)


def test_task_done_and_reminders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    today = timezone.localdate()
    deal = new_deal(staff(StaffRole.SALES))
    task = deals.add_task(world.lead, deal.pk, "Позвонить", today, today)

    def marking(gate: Gate) -> None:
        pausing_before_deal(monkeypatch, gate)
        deals.set_task_done(world.lead, task.pk, True, timezone.now())

    race(marking, lambda: deals.due_reminders(today, timezone.now()))
    task.refresh_from_db()
    assert task.done_at is not None and task.reminded_due_at is not None


def test_task_done_twice_at_once_gives_one_event(world: World) -> None:
    today = timezone.localdate()
    deal = new_deal(staff(StaffRole.SALES))
    task = deals.add_task(world.lead, deal.pk, "Позвонить", today, today)

    def mark() -> None:
        deals.set_task_done(world.lead, task.pk, True, timezone.now())

    def marking(gate: Gate) -> None:
        with transaction.atomic():
            mark()
            gate()

    race(marking, mark)
    assert deal.events.filter(kind="task", details__action="done").count() == 1


def test_busy_deal_and_reminders(world: World) -> None:
    """Напоминания не ждут сделку, занятую другой операцией."""
    today = timezone.localdate()
    deal = new_deal(staff(StaffRole.SALES))
    task = deals.add_task(world.lead, deal.pk, "Позвонить", today, today)

    def marking(gate: Gate) -> None:
        with transaction.atomic():
            deals.update_fields(world.lead, deal.pk, {"title": "Новое название"})
            gate()
            deals.set_task_done(world.lead, task.pk, True, timezone.now())

    race(marking, lambda: deals.due_reminders(today, timezone.now()))
    task.refresh_from_db()
    assert task.done_at is not None and task.reminded_due_at is not None


def test_task_done_and_anonymization(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    today = timezone.localdate()
    deal = new_deal(staff(StaffRole.SALES))
    task = deals.add_task(world.lead, deal.pk, "Позвонить", today, today)
    deals.lose(world.lead, deal.pk, "timing", "Позже", now=long_ago())

    def marking(gate: Gate) -> None:
        pausing_before_deal(monkeypatch, gate)
        with pytest.raises(DealClosedError):
            deals.set_task_done(world.lead, task.pk, True, timezone.now())

    race(marking, lambda: deals.anonymize_expired(timezone.now()))
    task.refresh_from_db()
    assert (task.text, task.done_at) == ("", None)


def test_anonymization_and_deletion_of_old_applications(world: World) -> None:
    """Обе стороны держат много сделок. Третья операция занимает среднюю: обезличивание её
    пропускает, а не ждёт, и стирает при следующем запуске."""
    # Удаление заявок идёт по индексу заявки, обезличивание — по порядку создания сделок.
    apps = sorted((create() for _ in range(3)), key=lambda app: app.pk, reverse=True)
    lost = []
    for app in apps:
        deal = new_deal(staff(StaffRole.SALES))
        deals.lose(world.lead, deal.pk, "timing", "Позже", now=long_ago())
        Deal.objects.filter(pk=deal.pk).update(application=app)
        lost.append(deal)
    Application.objects.update(status="rejected", reject_reason="Не подходит", closed_at=long_ago())

    with ThreadPoolExecutor(max_workers=2) as pool:
        with transaction.atomic():
            deals._locked(lost[1].pk)
            erasing = pool.submit(alone, lambda: deals.anonymize_expired(timezone.now()))
            stopped(erasing)
            deleting = pool.submit(
                alone, lambda: applications.delete_expired_applications(timezone.now())
            )
            stopped(erasing, deleting)
        assert deleting.result(15)["rejected"] == 3
        assert erasing.result(15) == 2
    left = Deal.objects.filter(anonymized_at=None)
    assert [deal.pk for deal in left] == [lost[1].pk]
    assert deals.anonymize_expired(timezone.now()) == 1
    assert not Deal.objects.exclude(contact_name="").exists()
    assert not Deal.objects.exclude(application=None).exists()


# --- остальные пары ---


def test_stage_unmark_and_application_link(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    app = _application(world)
    CompanyStage.objects.create(
        company_id=world.company.id, stage=0, source=CompanyStage.Source.MANUAL,
        reached_at=timezone.now(), set_by=world.manager,
    )  # fmt: skip
    journal = stages._journal

    def unmarking(gate: Gate) -> None:
        def paused(*args: Any) -> None:
            gate()
            journal(*args)

        monkeypatch.setattr(stages, "_journal", paused)
        url = f"/api/v1/companies/{world.company.id}/stages/1/"
        assert client_of(world.manager).delete(url).status_code == 204

    race(unmarking, lambda: applications.link_application(
        app.pk, world.company.id, world.lead))  # fmt: skip
    mark = CompanyStage.objects.get(company_id=world.company.id, stage=0)
    assert mark.source == CompanyStage.Source.APPLICATION


def test_staff_edit_and_yandex360_sync(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Сверка берёт строку сотрудника раньше журнала, как и правка администратором."""
    with acting_as(world.admin):
        world.manager.yandex_uid = "gone"
        world.manager.save()
    release = staff_admin._release_removed

    def renaming(gate: Gate) -> None:
        def paused(*args: Any) -> None:
            gate()
            release(*args)

        monkeypatch.setattr(staff_admin, "_release_removed", paused)
        staff_admin.update_staff(world.admin, world.manager.pk, StaffChanges(full_name="Новое Имя"))

    gateway: Any = SimpleNamespace(users=lambda: [SimpleNamespace(uid="1", is_enabled=True)])
    race(renaming, lambda: sync_yandex360(gateway))
    world.manager.refresh_from_db()
    assert (world.manager.full_name, world.manager.is_blocked) == ("Новое Имя", True)


def test_yandex360_sync_skips_the_already_blocked(world: World) -> None:
    """Администратор заблокировал сотрудника, пока сверка ждала строку: второй записи нет."""
    with acting_as(world.admin):
        world.manager.yandex_uid = "gone"
        world.manager.save()
    gateway: Any = SimpleNamespace(users=lambda: [SimpleNamespace(uid="1", is_enabled=True)])
    results = []

    def blocking(gate: Gate) -> None:
        with transaction.atomic():
            staff_admin.set_blocked(world.admin, world.manager.pk, blocked=True)
            gate()

    race(blocking, lambda: results.append(sync_yandex360(gateway)))
    assert results[0].blocked == ()
