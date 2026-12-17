"""Правила ленты пользователя (ADR-0011). Чистые функции, без ORM."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Protocol
from uuid import UUID

PERMISSION_DENIED = "permission_denied"
ACTION_FAILED = "action_failed"
USER_LOGIN = "user_login"
USER_LOGOUT = "user_logout"
FAILURES: Final = frozenset({PERMISSION_DENIED, ACTION_FAILED, "client_error"})

# Сессия кончается выходом или бездействием: выход по истечении сессии событием не
# приходит. 30 минут — общепринятый порог веб-аналитики (ADR-0011).
IDLE_GAP: Final = timedelta(minutes=30)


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


class SessionEvent(FeedItem, Protocol):
    @property
    def event_id(self) -> UUID: ...

    @property
    def occurred_at(self) -> datetime: ...

    @property
    def platform(self) -> str | None: ...


@dataclass(slots=True)
class Session[T: SessionEvent]:
    """Сессия ленты. ``platform`` None — только серверные события, вход не виден."""

    platform: str | None
    events: list[T] = field(default_factory=list)
    ended_at: datetime | None = None

    @property
    def id(self) -> UUID:
        return self.events[0].event_id

    @property
    def started_at(self) -> datetime:
        return self.events[0].occurred_at

    @property
    def last_at(self) -> datetime:
        return self.events[-1].occurred_at


def _latest_open[T: SessionEvent](
    open_sessions: dict[str | None, Session[T]], at: datetime
) -> Session[T] | None:
    alive = [s for s in open_sessions.values() if at - s.last_at <= IDLE_GAP]
    return max(alive, key=lambda s: s.last_at, default=None)


def sessions[T: SessionEvent](events: Iterable[T]) -> list[Session[T]]:
    """Склеить события в сессии; новые сессии первыми, события в сессии — по времени.

    Новая сессия начинается входом или после бездействия дольше ``IDLE_GAP`` на той же
    платформе; выход её закрывает. Серверное событие без платформы (отказ, сбой) идёт в
    последнюю живую сессию пользователя, а если такой нет — в сессию без платформы.
    """
    ordered = sorted(events, key=lambda e: (e.occurred_at, str(e.event_id)))
    result: list[Session[T]] = []
    open_sessions: dict[str | None, Session[T]] = {}
    for event in ordered:
        key = event.platform
        # Серверное событие — в последнюю живую сессию любой платформы, включая сессию без
        # платформы (ревью #83); своя платформа — в свою сессию.
        current = (
            _latest_open(open_sessions, event.occurred_at)
            if key is None
            else open_sessions.get(key)
        )
        stale = current is not None and event.occurred_at - current.last_at > IDLE_GAP
        if current is None or stale or event.type == USER_LOGIN:
            current = Session(platform=key)
            result.append(current)
            open_sessions[key] = current
        current.events.append(event)
        if event.type == USER_LOGOUT:
            current.ended_at = event.occurred_at
            open_sessions.pop(current.platform, None)
    return sorted(result, key=lambda s: s.started_at, reverse=True)


def shown_events[T: SessionEvent](session: Session[T], *, failures_only: bool) -> list[T]:
    """События сессии для ленты; с фильтром «только сбои» — только сбойные.

    Сессия без показанных событий в ленту не попадает; её id и начало не меняются.
    """
    if not failures_only:
        return list(session.events)
    return [e for e in session.events if e.type in FAILURES]
