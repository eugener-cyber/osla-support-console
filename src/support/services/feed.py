"""Правила ленты пользователя (ADR-0011). Чистые функции, без ORM."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Protocol
from uuid import UUID

PERMISSION_DENIED = "permission_denied"
ACTION_FAILED = "action_failed"


class FeedItem(Protocol):
    @property
    def type(self) -> str: ...

    @property
    def request_id(self) -> UUID | None: ...


def without_duplicate_failures[T: FeedItem](events: Iterable[T]) -> list[T]:
    """Убрать сбой действия, если об этом же запросе есть отказ по правам.

    Отказ по правам точнее: он называет право. Решение принимается при чтении, а не при
    приёме, поэтому порядок прихода событий не важен и гонки двух обработчиков нет.
    """
    items: Sequence[T] = list(events)
    denied = {e.request_id for e in items if e.type == PERMISSION_DENIED and e.request_id}
    return [e for e in items if not (e.type == ACTION_FAILED and e.request_id in denied)]
