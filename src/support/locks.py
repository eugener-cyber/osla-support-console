"""Блокировка объекта синхронизации копий ASU на время транзакции (ADR-0007).

Одна операция «перечитать объект из сервиса» для одного объекта идёт последовательно: блокировка
берётся до запроса в сервис, поэтому записанное состояние совпадает с последним прочитанным.
Нужна, пока строки ещё нет: ``select_for_update`` тогда ничего не блокирует.
"""

from __future__ import annotations

import zlib
from uuid import UUID

from django.db import connection

# Пространство advisory-lock синхронизации (int4). Ключ журнала — одно bigint, по документации
# PostgreSQL такие ключи с парой int4 не пересекаются.
LOCK_SPACE = 0x5355_4331  # "SUC1"


def advisory_lock(kind: str, object_id: UUID) -> None:
    """Ждать и взять блокировку «вид + id» до конца текущей транзакции."""
    key = zlib.crc32(f"{kind}:{object_id}".encode()) - 2**31  # в диапазон int4
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [LOCK_SPACE, key])
