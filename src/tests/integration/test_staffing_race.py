"""Гонки закреплений: передача ↔ смена роли и передача ↔ связь заявки (#128).

Третье соединение держит замок или строку, пока обе операции не встанут за ним в очередь в
заданном порядке: исход не зависит от случайности (пожелание ревью плана). Отдельный модуль без
``pytestmark``: тестам с потоками нужна база через ``allow_test_flush``.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from typing import Any
from uuid import UUID

from django.db import connection
from django.db.models import Q
from django.utils import timezone

from support import applications, staff_admin, staffing
from support.locks import STAFF_LOCK
from support.models import ClientCompany, CompanyAssignment, StaffMember, Ticket
from support.services.applications import ApplicationRuleError
from support.services.visibility import StaffRole
from support.staff_admin import StaffChanges, StaffRuleError
from tests.integration.test_applications_service import company_of, create, staff
from tests.integration.test_contacts import member


def _outcome(run: Callable[[], object]) -> str:
    try:
        run()
        return "ok"
    except (StaffRuleError, ApplicationRuleError) as error:
        return str(error)
    finally:
        connection.close()


def _queued(hold_sql: str, params: list[Any], first: Callable[[], object],
            second: Callable[[], object]) -> tuple[str, str]:  # fmt: skip
    """Держать ``hold_sql``, пока ``first``, затем ``second`` не встанут в очередь."""
    # При ошибке соединение закрывается раньше, чем пул ждёт потоки: замок свободен, тест падает.
    with ThreadPoolExecutor(max_workers=2) as pool, closing(connection.copy()) as holder:
        db = holder.cursor()
        db.execute("BEGIN")
        db.execute(hold_sql, params)
        one: Future[str] = pool.submit(_outcome, first)
        time.sleep(0.3)
        two: Future[str] = pool.submit(_outcome, second)
        time.sleep(0.3)
        assert not one.done() and not two.done()
        db.execute("COMMIT")
        return one.result(10), two.result(10)


def _active(company_id: UUID) -> list[CompanyAssignment]:
    now = timezone.now()
    return list(
        CompanyAssignment.objects.filter(company_id=company_id, starts_at__lte=now).filter(
            Q(ends_at__isnull=True) | Q(ends_at__gt=now)
        )
    )


def test_role_change_first_then_transfer_to_that_manager_is_refused(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    admin, lead = staff(StaffRole.ADMIN), staff(StaffRole.LEAD)
    old, target = staff(), staff()
    company = company_of(old)

    role, transfer = _queued(
        "SELECT pg_advisory_xact_lock(%s)", [STAFF_LOCK],
        lambda: staff_admin.update_staff(admin, target.pk, StaffChanges(role="lead")),
        lambda: staffing.assign_company(lead, company.id, target.pk),
    )  # fmt: skip

    assert role == "ok" and "действующий аккаунт-менеджер" in transfer
    [current] = _active(company.id)
    assert current.operator_id == old.pk


def test_transfer_first_then_role_change_sees_the_new_assignment(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    admin, lead = staff(StaffRole.ADMIN), staff(StaffRole.LEAD)
    old, target = staff(), staff()
    company = company_of(old)

    transfer, role = _queued(
        "SELECT pg_advisory_xact_lock(%s)", [STAFF_LOCK],
        lambda: staffing.assign_company(lead, company.id, target.pk),
        lambda: staff_admin.update_staff(admin, target.pk, StaffChanges(role="lead")),
    )  # fmt: skip

    assert transfer == "ok" and "закрепления компаний: 1" in role
    assert StaffMember.objects.get(pk=target.pk).role == StaffRole.OPERATOR


def test_link_then_transfer_of_the_same_company_go_one_by_one(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    lead, old, by_application, target = staff(StaffRole.LEAD), staff(), staff(), staff()
    company = company_of(old)
    app = create(by=by_application)
    ticket = Ticket.objects.create(company=company, author=member(company), subject="a",
                                   type="technical", assignee=old)  # fmt: skip

    link, transfer = _queued(
        "SELECT 1 FROM support_clientcompany WHERE id = %s FOR UPDATE", [company.id],
        lambda: applications.link_application(app.pk, company.id, lead),
        lambda: staffing.assign_company(lead, company.id, target.pk),
    )  # fmt: skip

    assert (link, transfer) == ("ok", "ok")
    [current] = _active(company.id)
    assert current.operator_id == target.pk
    ticket.refresh_from_db()
    assert ticket.assignee_id == target.pk  # прошло два шага: к АМ заявки, затем к новому АМ


# --- смена роли ↔ восстановление компании в Core (#135) ---


def _restore(company_id: UUID) -> int:
    """Что делает сверка с Core при возврате компании: пишет строку компании."""
    return ClientCompany.objects.filter(pk=company_id).update(removed_at=None)


def test_role_change_first_releases_then_core_restores_a_free_company(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    admin, manager = staff(StaffRole.ADMIN), staff()
    company = company_of(manager, inn=None)
    ClientCompany.objects.filter(pk=company.id).update(removed_at=timezone.now())

    role, restore = _queued(
        "SELECT 1 FROM support_clientcompany WHERE id = %s FOR UPDATE", [company.id],
        lambda: staff_admin.update_staff(admin, manager.pk, StaffChanges(role="engineer")),
        lambda: _restore(company.id),
    )  # fmt: skip

    assert (role, restore) == ("ok", "ok")
    assert _active(company.id) == []
    assert ClientCompany.objects.get(pk=company.id).removed_at is None


def test_core_restores_first_then_role_change_is_blocked(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    admin, manager = staff(StaffRole.ADMIN), staff()
    company = company_of(manager, inn=None)
    ClientCompany.objects.filter(pk=company.id).update(removed_at=timezone.now())

    restore, role = _queued(
        "SELECT 1 FROM support_clientcompany WHERE id = %s FOR UPDATE", [company.id],
        lambda: _restore(company.id),
        lambda: staff_admin.update_staff(admin, manager.pk, StaffChanges(role="engineer")),
    )  # fmt: skip

    assert restore == "ok" and "закрепления компаний: 1" in role
    [current] = _active(company.id)
    assert current.operator_id == manager.pk
