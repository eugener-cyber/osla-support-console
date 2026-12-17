"""Правила ленты: дубли сбоев об одном запросе (ADR-0011)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from support.services.feed import (
    IDLE_GAP,
    Session,
    sessions,
    shown_events,
    without_duplicate_failures,
)


@dataclass(frozen=True)
class Item:
    type: str
    request_id: UUID | None


REQUEST = uuid4()
DENIED = Item("permission_denied", REQUEST)
FAILED = Item("action_failed", REQUEST)


@pytest.mark.parametrize(
    "order", [(DENIED, FAILED), (FAILED, DENIED)], ids=["denied-first", "failed-first"]
)
def test_failure_of_the_same_request_gives_way_to_the_denial(order: tuple[Item, Item]) -> None:
    assert without_duplicate_failures(order) == [DENIED]


def test_failures_of_other_requests_stay() -> None:
    other = Item("action_failed", uuid4())
    no_request = Item("action_failed", None)
    client = Item("client_error", REQUEST)

    events = [DENIED, other, no_request, client]

    assert without_duplicate_failures(events) == events


def test_denial_without_request_hides_nothing() -> None:
    denied = Item("permission_denied", None)
    failed = Item("action_failed", None)

    assert without_duplicate_failures([denied, failed]) == [denied, failed]


# --- сессии ----------------------------------------------------------------------------------

T0 = datetime(2026, 12, 15, 9, tzinfo=UTC)


@dataclass(frozen=True)
class Ev:
    type: str
    minute: float
    platform: str | None = "web"
    request_id: UUID | None = None
    event_id: UUID = field(default_factory=uuid4)

    @property
    def occurred_at(self) -> datetime:
        return T0 + timedelta(minutes=self.minute)


def kinds(found: list[Session[Ev]]) -> list[list[str]]:
    return [[e.type for e in s.events] for s in found]


def test_login_to_logout_is_one_session() -> None:
    login, screen, logout = Ev("user_login", 0), Ev("screen_viewed", 5), Ev("user_logout", 10)

    [session] = sessions([logout, screen, login])

    assert session.events == [login, screen, logout]
    assert (session.id, session.started_at) == (login.event_id, login.occurred_at)
    assert session.ended_at == logout.occurred_at and session.platform == "web"


def test_idle_gap_ends_a_session_without_logout() -> None:
    # Вход в понедельник не склеивается с действиями в среду (ревью #80, п. 1).
    first = [Ev("user_login", 0), Ev("screen_viewed", 30)]
    later = [Ev("screen_viewed", 60.01), Ev("screen_viewed", 3 * 24 * 60)]

    found = sessions(first + later)

    assert kinds(found) == [["screen_viewed"], ["screen_viewed"], ["user_login", "screen_viewed"]]
    assert all(s.ended_at is None for s in found)
    assert IDLE_GAP == timedelta(minutes=30)


def test_exactly_the_idle_gap_keeps_the_session() -> None:
    assert len(sessions([Ev("user_login", 0), Ev("screen_viewed", 30)])) == 1


def test_new_login_starts_a_new_session() -> None:
    assert kinds(sessions([Ev("user_login", 0), Ev("user_login", 1)])) == [
        ["user_login"], ["user_login"]]  # fmt: skip


def test_platforms_have_their_own_sessions() -> None:
    found = sessions([Ev("user_login", 0), Ev("user_login", 1, "mobile"), Ev("screen_viewed", 2),
                      Ev("user_logout", 3, "mobile")])  # fmt: skip

    assert [(s.platform, len(s.events)) for s in found] == [("mobile", 2), ("web", 2)]


def test_server_failure_joins_the_latest_live_session() -> None:
    web, mobile = Ev("user_login", 0), Ev("user_login", 5, "mobile")
    failed = Ev("action_failed", 6, None)

    found = sessions([web, mobile, failed])

    assert found[0].events == [mobile, failed]


def test_server_failure_without_a_live_session_gets_its_own() -> None:
    found = sessions([Ev("user_login", 0), Ev("permission_denied", 45, None),
                      Ev("action_failed", 50, None)])  # fmt: skip

    assert [(s.platform, len(s.events)) for s in found] == [(None, 2), ("web", 1)]


def test_events_after_logout_open_a_session_without_login() -> None:
    found = sessions([Ev("user_login", 0), Ev("user_logout", 1), Ev("screen_viewed", 2)])

    assert kinds(found) == [["screen_viewed"], ["user_login", "user_logout"]]


def test_failures_only_keeps_failed_events_and_the_session_identity() -> None:
    login, failed = Ev("user_login", 0), Ev("client_error", 1)
    [session] = sessions([login, Ev("screen_viewed", 0.5), failed])

    assert shown_events(session, failures_only=True) == [failed]
    assert shown_events(session, failures_only=False) == session.events
    assert session.id == login.event_id


def test_server_event_prefers_a_live_platform_session_over_an_older_platformless_one() -> None:
    # Ревью #83, случай A: отказ без сессии, потом вход web, потом сбой — сбой в web-сессии.
    denied, login, failed = Ev("permission_denied", 0, None), Ev("user_login", 5), Ev(
        "action_failed", 6, None)  # fmt: skip

    found = sessions([denied, login, failed])

    assert [s.events for s in found] == [[login, failed], [denied]]


def test_stale_platformless_session_does_not_take_events_of_a_live_one() -> None:
    # Случай B: сессия без платформы протухла, web живая — сбой в web, третьей сессии нет.
    denied, login, failed = Ev("permission_denied", 0, None), Ev("user_login", 40), Ev(
        "action_failed", 41, None)  # fmt: skip

    found = sessions([denied, login, failed])

    assert [s.events for s in found] == [[login, failed], [denied]]


def test_platformless_session_keeps_taking_server_events_while_alive() -> None:
    first, second = Ev("permission_denied", 0, None), Ev("action_failed", 10, None)

    assert [s.events for s in sessions([first, second])] == [[first, second]]
