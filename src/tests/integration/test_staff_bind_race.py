"""Два одновременных первых входа одного сотрудника (ревью #75, #76).

Отдельный модуль без ``pytestmark``: потокам нужна база через ``allow_test_flush``.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection

from support.api.auth import Denied, _bind
from support.audit import SYSTEM, acting_as
from support.models import AuditAction, AuditEntry, StaffMember


def staff() -> StaffMember:
    with acting_as(SYSTEM):
        member = StaffMember(full_name="Анна", yandex_login="anna@osla.ru", role="operator")
        member.save()
    return member


def bind_in_thread(member: StaffMember, uid: str) -> str:
    try:
        _bind(member, uid)
        return "bound"
    except Denied as denied:
        return denied.reason
    finally:
        connection.close()


@pytest.mark.parametrize(
    ("second", "expected"), [("111", {"bound"}), ("222", {"bound", "uid_mismatch"})]
)
def test_concurrent_first_logins(
    restore_truncate_guard: None, allow_test_flush: None, second: str, expected: set[str]
) -> None:
    member = staff()
    # Оба входа прочитали сотрудника без uid до того, как другой его привязал.
    stale_a = StaffMember.objects.get(pk=member.pk)
    stale_b = StaffMember.objects.get(pk=member.pk)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(bind_in_thread, stale_a, "111")
        first.result(10)  # первый привязал uid; второй держит устаревшую копию без uid
        results = {first.result(), pool.submit(bind_in_thread, stale_b, second).result(10)}

    assert results == expected
    member.refresh_from_db()
    assert member.yandex_uid == "111"
    assert AuditEntry.objects.filter(action=AuditAction.STAFF_BOUND).count() == 1
