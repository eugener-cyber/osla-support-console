"""Запрос в Core, когда копия отказывает пользователю OSLA (#305, ADR-0007).

Событий о новых пользователях может не быть, а чат должен открыться сразу. Действующий доступ в
Core не ходит: сюда попадает только отказ по копии. Клиентов много, а рабочих процессов мало,
поэтому срок вызовов и ожидание блокировки ограничены, а исход запоминается в кэше.
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from django.core.cache import cache
from django.db import OperationalError, connection, transaction
from psycopg.errors import LockNotAvailable

from support.asu_gateway import ContractError, ServiceUnavailable
from support.core.gateway import CoreGateway, CoreUnavailable
from support.core.sync import Outcome
from support.locks import advisory_lock

# Общий срок вызовов Core в одном HTTP-запросе, с: заметно меньше GUNICORN_TIMEOUT (30 с).
BUDGET_SECONDS = 6
# Ожидание параллельного запроса того же объекта, с.
LOCK_SECONDS = 3
# Сколько помнить отказ по объекту и общую недоступность Core, с.
DENIED_SECONDS = 60
DOWN_SECONDS = 15

DOWN_KEY = "core_on_demand:down"
_DENIED, _BROKEN = "denied", "broken"


def find_or_load[T](
    kind: str,
    object_id: UUID,
    *,
    mark: str,
    find: Callable[[], T | None],
    refresh: Callable[[UUID, CoreGateway], Outcome],
    deadline: float,
) -> T | None:
    """Найти в копии, а если нет — перечитать объект из Core и найти ещё раз.

    ``mark`` — за что запоминается отказ. ``None`` — Core тоже не подтвердил. Core недоступен или
    ответил не по схеме — ``ServiceUnavailable``: это не отказ в доступе.
    """
    key = f"core_on_demand:{mark}"
    if (found := find()) is not None:
        return found
    if _denied(key):
        return None
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(f"SET LOCAL lock_timeout = '{LOCK_SECONDS}s'")
            advisory_lock(kind, object_id)
            # Пока ждали, объект мог перечитать параллельный запрос.
            if (found := find()) is not None:
                return found
            if _denied(key):
                return None
            # Исход запоминается до снятия блокировки: ожидающий запрос увидит его и в Core не пойдёт.
            try:
                refresh(object_id, CoreGateway(deadline=deadline))
            except ServiceUnavailable:
                cache.set(DOWN_KEY, True, DOWN_SECONDS)
                raise
            except ContractError as exc:
                # Ответ не по схеме для одного объекта не закрывает доступ остальным.
                cache.set(key, _BROKEN, DENIED_SECONDS)
                raise CoreUnavailable(str(exc)) from exc
            if (found := find()) is None:
                cache.set(key, _DENIED, DENIED_SECONDS)
            return found
    except OperationalError as exc:
        if isinstance(exc.__cause__, LockNotAvailable):
            raise CoreUnavailable("Объект перечитывает другой запрос") from exc
        raise


def _denied(key: str) -> bool:
    """Запомненный исход: отказ — ``True``, недоступность — ``CoreUnavailable``."""
    if cache.get(DOWN_KEY):
        raise CoreUnavailable("Core недавно не ответил")
    outcome = cache.get(key)
    if outcome == _BROKEN:
        raise CoreUnavailable("Core недавно ответил не по схеме")
    return bool(outcome == _DENIED)
