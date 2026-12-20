"""Два администратора одновременно блокируют друг друга: один из них остаётся (ревью плана #124).

Отдельный модуль без ``pytestmark``: тесту с потоками нужна база через ``allow_test_flush``.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from django.db import connection

from support import staff_admin as ops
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
            db.execute("SELECT pg_advisory_xact_lock(%s)", [ops.STAFF_LOCK])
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
