"""Рабочие часы, правила очередей, заявки с сайта и журнал берут каждый свой общий замок (#293)."""

from __future__ import annotations

from datetime import time

import pytest
from django.db import connection

from support.applications import receive_site_application
from support.audit import lock_log
from support.locks import ASSIGNMENT_LOCK, JOURNAL_LOCK, ROUTING_RULES_LOCK, WORK_HOURS_LOCK
from support.routing_rules import change_routes
from support.services.routing import DEFAULT_ROUTES
from support.services.visibility import StaffRole
from support.work_hours import change_hours
from tests.integration.test_applications_service import data, staff

pytestmark = pytest.mark.django_db


def held(key: int) -> bool:
    """Держит ли текущая транзакция замок с этим ключом."""
    with connection.cursor() as cursor:
        cursor.execute(
            # Ключ bigint в pg_locks разделён: старшие 32 бита — classid, младшие — objid.
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objsubid = 1 "
            "AND classid = %s AND objid = %s AND pid = pg_backend_pid()",
            [key >> 32, key & 0xFFFF_FFFF],
        )
        return bool(cursor.fetchone()[0])


def test_hours_change_takes_its_lock() -> None:
    change_hours(staff(StaffRole.LEAD), time(9), time(18))

    assert held(WORK_HOURS_LOCK) and not held(ROUTING_RULES_LOCK)


def test_routes_change_takes_its_lock() -> None:
    routes = {t.value: q.value for t, q in DEFAULT_ROUTES.items()} | {"proposal": "technical"}
    change_routes(staff(StaffRole.LEAD), routes)

    assert held(ROUTING_RULES_LOCK) and not held(WORK_HOURS_LOCK)


def test_site_application_takes_the_assignment_lock() -> None:
    staff()

    receive_site_application(data())

    assert held(ASSIGNMENT_LOCK)


def test_journal_takes_its_lock() -> None:
    assert not held(JOURNAL_LOCK)

    lock_log()

    assert held(JOURNAL_LOCK)
