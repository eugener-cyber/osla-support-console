"""Два администратора одновременно блокируют друг друга: один из них остаётся (ревью плана #124).

Отдельный модуль без ``pytestmark``: тесту с потоками нужна база через ``allow_test_flush``.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from django.db import connection

from support import staff_admin as ops
from support.locks import STAFF_LOCK
from support.models import StaffMember
from support.services.visibility import StaffRole


def test_crossed_blocks_leave_one_active_admin(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    first = StaffMember.objects.create(
        full_name="Админ 1", yandex_login="admin1@osla.example", role=StaffRole.ADMIN
    )
    second = StaffMember.objects.create(
        full_name="Админ 2", yandex_login="admin2@osla.example", role=StaffRole.ADMIN
    )
    holder = connection.copy()
    started = threading.Barrier(3)

    def block(actor: StaffMember, target: StaffMember) -> str:
        try:
            started.wait(5)
            ops.set_blocked(actor, target.pk, blocked=True)
            return "blocked"
        except ops.NotAdminError:
            return "refused"
        finally:
            connection.close()

    try:
        with holder.cursor() as db:
            # Держим замок сотрудников, пока оба вызова не встанут за ним в очередь.
            db.execute("BEGIN")
            db.execute("SELECT pg_advisory_xact_lock(%s)", [STAFF_LOCK])
            with ThreadPoolExecutor(max_workers=2) as pool:
                one = pool.submit(block, first, second)
                two = pool.submit(block, second, first)
                started.wait(5)
                assert not one.done() and not two.done()
                db.execute("COMMIT")
                outcomes = sorted((one.result(10), two.result(10)))
    finally:
        holder.close()

    # Второй по очереди автор уже заблокирован: перечитан под замком и получает отказ.
    assert outcomes == ["blocked", "refused"]
    assert StaffMember.objects.filter(role=StaffRole.ADMIN, is_blocked=False).count() == 1


def _edit_while_row_changes(change_sql: str, edit: ops.StaffChanges) -> tuple[str, StaffMember]:
    """Строку цели меняет другое соединение (сверка 360, первый вход), пока админ её правит."""
    admin = StaffMember.objects.create(
        full_name="Админ", yandex_login="admin@osla.example", role=StaffRole.ADMIN
    )
    target = StaffMember.objects.create(
        full_name="Анна", yandex_login="anna@osla.example", role=StaffRole.OPERATOR
    )
    holder = connection.copy()
    started = threading.Barrier(2)

    def run() -> str:
        try:
            started.wait(5)
            ops.update_staff(admin, target.pk, edit)
            return "saved"
        except ops.StaffRuleError as error:
            return str(error)
        finally:
            connection.close()

    try:
        with holder.cursor() as db:
            db.execute("BEGIN")
            db.execute(change_sql, [target.pk])
            with ThreadPoolExecutor(max_workers=1) as pool:
                outcome = pool.submit(run)
                started.wait(5)
                time.sleep(0.3)
                assert not outcome.done()  # ждёт строку цели
                db.execute("COMMIT")
                result = outcome.result(10)
    finally:
        holder.close()
    target.refresh_from_db()
    return result, target


def test_block_by_360_is_not_undone_by_concurrent_edit(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    result, target = _edit_while_row_changes(
        "UPDATE support_staffmember SET is_blocked = true, blocked_at = now() WHERE id = %s",
        ops.StaffChanges(full_name="Анна Петрова"),
    )
    assert result == "saved"
    assert target.full_name == "Анна Петрова" and target.is_blocked


def test_login_is_not_changed_after_concurrent_first_sign_in(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    result, target = _edit_while_row_changes(
        "UPDATE support_staffmember SET yandex_uid = '42' WHERE id = %s",
        ops.StaffChanges(yandex_login="anna.p@osla.example"),
    )
    assert "до первого входа" in result
    assert (target.yandex_uid, target.yandex_login) == ("42", "anna@osla.example")
