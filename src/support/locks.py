"""Общие замки Postgres (advisory): ключи и вызовы — только здесь (#293).

- ``take_lock`` и ``try_lock`` — один замок на всю операцию, ключ — константа ``*_LOCK`` ниже.
  Новый ключ объявляют рядом, а его место в порядке замков записывают в ADR-0003.
- ``advisory_lock`` — замок одного объекта синхронизации копий ASU (ADR-0007). Перечитывание
  объекта из сервиса идёт последовательно: замок берётся до запроса в сервис, поэтому записанное
  состояние совпадает с последним прочитанным. Нужен, пока строки ещё нет: ``select_for_update``
  тогда ничего не блокирует.

Все замки держатся до конца транзакции; вне транзакции отпускаются сразу. Значения ключей не
менять: при обновлении старая и новая версии недолго работают вместе и ждут друг друга по ним.
"""

from __future__ import annotations

import zlib
from typing import Final
from uuid import UUID

from django.db import connection

ASSIGNMENT_LOCK: Final = 0x05A11C47
"""Распределение заявок по аккаунт-менеджерам."""
STAFF_LOCK: Final = 0x05A11C48
"""Операции над сотрудниками, закреплениями, замещениями и эскалациями."""
WORK_HOURS_LOCK: Final = 0x05A11C49
"""Смена рабочих часов."""
ROUTING_LOCK: Final = 0x05A11C4A
"""Выбор исполнителя обращения в очереди."""
ROUTING_RULES_LOCK: Final = 0x05A11C4B
"""Смена правил очередей."""
JOURNAL_LOCK: Final = 0x5355_5050_4155_4454  # "SUPPAUDT"
"""Журнал: одна запись за раз, без разрывов ``seq``. Последний в порядке замков."""
FUNNEL_LOCK: Final = 0x5355_5050_4655_4E4C  # "SUPPFUNL"
"""Пересчёт воронки: два запуска одновременно не идут."""

# Пространство замков синхронизации (int4). По документации PostgreSQL пара int4 не пересекается
# с одиночными ключами bigint.
LOCK_SPACE = 0x5355_4331  # "SUC1"


def take_lock(key: int) -> None:
    """Ждать и взять общий замок до конца текущей транзакции."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key])


def try_lock(key: int) -> bool:
    """Взять общий замок, если он свободен; ``False`` — занят другой транзакцией."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [key])
        return bool(cursor.fetchone()[0])


def advisory_lock(kind: str, object_id: UUID) -> None:
    """Ждать и взять блокировку «вид + id» до конца текущей транзакции."""
    key = zlib.crc32(f"{kind}:{object_id}".encode()) - 2**31  # в диапазон int4
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [LOCK_SPACE, key])
