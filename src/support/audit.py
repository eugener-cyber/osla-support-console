"""Запись в журнал доступа и автор действия (ADR-0003).

Автор задаётся контекстом ``acting_as(сотрудник)`` или ``acting_as(SYSTEM)`` для команд
и задач. Без автора журналируемые изменения отвергаются: записи без субъекта не бывает.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Final, final
from uuid import UUID

from django.db import connection, transaction
from django.utils import timezone

from support.models.audit import AuditAction, AuditBypassError, AuditEntry, normalize
from support.services.audit_chain import (
    GENESIS_HASH,
    BrokenReason,
    JsonValue,
    chain_hash,
    verify_chain,
)


@final
class SystemActor:
    """Автор «система»: команды управления, задачи по расписанию."""

    __slots__ = ()
    id: None = None
    role: Final = "system"

    def __repr__(self) -> str:
        return "SYSTEM"


SYSTEM: Final = SystemActor()

# Номер advisory-lock журнала: одна запись в журнал за раз, без разрывов seq.
_LOCK_KEY: Final = 0x5355_5050_4155_4454  # "SUPPAUDT"

_actor: ContextVar[object | None] = ContextVar("audit_actor", default=None)


@contextmanager
def acting_as(actor: object) -> Iterator[None]:
    """Все журналируемые действия внутри блока выполняет ``actor``."""
    token = _actor.set(actor)
    try:
        yield
    finally:
        _actor.reset(token)


def current_actor() -> tuple[UUID | None, str]:
    """Идентификатор и роль автора; без автора — ``AuditBypassError``."""
    from support.models import StaffMember

    actor = _actor.get()
    if actor is SYSTEM:
        return None, SYSTEM.role
    if isinstance(actor, StaffMember):
        return actor.id, actor.role
    raise AuditBypassError("Не задан автор действия: оберните вызов в acting_as()")


def lock_log() -> None:
    """Занять журнал до конца транзакции. Последний в порядке замков (ADR-0003, #312): строки,
    которые блокирует кто-то ещё, берут раньше. Повторный вызов в той же транзакции не ждёт."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_LOCK_KEY])


def record(
    action: AuditAction,
    *,
    company_id: UUID | None = None,
    object_type: str = "",
    object_id: str = "",
    details: dict[str, JsonValue] | None = None,
) -> AuditEntry:
    """Добавить запись в конец цепочки.

    Advisory-lock держится до конца внешней транзакции: вызывайте в конце действия.
    """
    actor_id, actor_role = current_actor()
    with transaction.atomic():
        lock_log()
        last = AuditEntry.objects.order_by("-seq").only("seq", "hash").first()
        entry = AuditEntry(
            seq=last.seq + 1 if last else 1,
            prev_hash=last.hash if last else GENESIS_HASH,
            occurred_at=timezone.now(),
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            company_id=company_id,
            object_type=object_type,
            object_id=object_id,
            details=normalize(details or {}),
        )
        entry.hash = chain_hash(entry.prev_hash, entry.seq, entry.chain_record())
        entry.save()
    return entry


@dataclass(frozen=True, slots=True)
class LogState:
    """Итог проверки всего журнала: цел ли он, где первый разрыв, чем заканчивается."""

    ok: bool
    entries: int
    last_seq: int | None
    last_hash: str | None
    broken_seq: int | None = None
    reason: BrokenReason | None = None


def verify_log() -> LogState:
    """Проверить цепочку журнала целиком, от первой записи."""
    entries = AuditEntry.objects.order_by("seq")
    result = verify_chain(e.chain_entry() for e in entries.iterator(chunk_size=2000))
    last = entries.only("seq", "hash").last()
    state = LogState(
        ok=result.ok,
        entries=AuditEntry.objects.count(),
        last_seq=last.seq if last else None,
        last_hash=last.hash if last else None,
    )
    if result.ok or result.index is None:
        return state
    broken = entries.values_list("seq", flat=True)[result.index]
    return replace(state, ok=False, broken_seq=broken, reason=result.reason)
