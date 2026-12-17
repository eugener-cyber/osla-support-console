"""Гонка обновлений одного объекта (WP4a, #56).

Отдельный модуль без ``pytestmark``: тест с потоками должен получить базу через
``allow_test_flush`` (``transactional_db``), иначе очистка базы запустится раньше фикстуры.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

from django.db import connection

from support.core.gateway import CoreGateway, CoreUser, _user
from support.core.sync import refresh_user
from support.models import CompanyMembership
from tests.integration.fake_core import user


class StubCore(CoreGateway):
    """Отдаёт заданное состояние пользователя; ``before`` выполняется перед ответом."""

    def __init__(self, state: dict[str, Any], before: Callable[[], None] = lambda: None) -> None:
        super().__init__()
        self.state, self.before = state, before

    def user(self, user_id: UUID) -> CoreUser | None:
        self.before()
        return _user(self.state)


def test_concurrent_refreshes_of_one_user_keep_the_latest_state(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    """A читает старый состав и медлит; B читает новый. Без блокировки A записал бы старый
    состав поверх нового: B успел бы прочитать и записать, пока A спит."""
    user_id, old, new = str(uuid4()), str(uuid4()), str(uuid4())
    a_reading = threading.Event()

    def slow() -> None:
        a_reading.set()
        time.sleep(0.3)

    def run(gateway: CoreGateway) -> None:
        try:
            refresh_user(UUID(user_id), gateway)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(run, StubCore(user(old) | {"id": user_id}, before=slow))
        assert a_reading.wait(5)
        b = pool.submit(run, StubCore(user(new) | {"id": user_id}))
        a.result(10)
        b.result(10)

    current = CompanyMembership.objects.filter(user_id=UUID(user_id), removed_at=None)
    assert set(current.values_list("company_id", flat=True)) == {UUID(new)}
