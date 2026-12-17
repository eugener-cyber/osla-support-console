"""Срок сессии сотрудника и сопоставление логина (ADR-0002, #47)."""

from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from support.services.business_time import CalendarDay, WorkSchedule
from support.services.staff_login import Login, WeekdayCalendar, login_matches, session_expiry

MSK = ZoneInfo("Europe/Moscow")
SCHEDULE = WorkSchedule(timezone=MSK, day_start=time(10), day_end=time(19))


class Calendar:
    def __init__(self, short: dict[date, int] | None = None, known: bool = True) -> None:
        self.short, self.known = short or {}, known

    def day(self, value: date) -> CalendarDay | None:
        if not self.known:
            return None
        return CalendarDay(value.weekday() < 5, self.short.get(value, 0))


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=MSK)


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (at(15, 12), at(15, 19)),                   # внутри окна — до его конца
        (at(15, 18, 59), at(15, 19)),
        (at(15, 19, 30), at(16, 0)),                # вне окна: +8 ч упирается в полночь
        (at(16, 0, 30), at(16, 8, 30)),             # вне окна: 8 часов
        (at(19, 12), at(19, 20)),                   # суббота: 8 часов
    ],
    ids=["noon", "18:59", "19:30", "00:30", "saturday"],
)  # fmt: skip
def test_session_expiry(moment: datetime, expected: datetime) -> None:
    assert session_expiry(moment, SCHEDULE, Calendar(), allow_outside_hours=True) == expected


def test_shortened_day_ends_earlier() -> None:
    calendar = Calendar(short={date(2026, 12, 31): 60})

    assert session_expiry(at(31, 12), SCHEDULE, calendar, allow_outside_hours=True) == at(31, 18)
    assert session_expiry(at(31, 18, 30), SCHEDULE, calendar, allow_outside_hours=False) is None


def test_outside_hours_switch_denies() -> None:
    assert session_expiry(at(15, 21), SCHEDULE, Calendar(), allow_outside_hours=False) is None
    assert session_expiry(at(15, 12), SCHEDULE, Calendar(), allow_outside_hours=False) == at(15, 19)


def test_unknown_calendar_falls_back_to_weekdays() -> None:
    unknown = Calendar(known=False)

    assert session_expiry(at(15, 12), SCHEDULE, unknown, allow_outside_hours=False) == at(15, 19)
    assert session_expiry(at(19, 12), SCHEDULE, unknown, allow_outside_hours=False) is None


def test_utc_input_is_handled() -> None:
    utc = at(15, 12).astimezone(ZoneInfo("UTC"))

    assert session_expiry(utc, SCHEDULE, Calendar(), allow_outside_hours=True) == at(15, 19)


def test_weekday_calendar() -> None:
    assert WeekdayCalendar().day(date(2026, 12, 19)).is_working is False
    assert WeekdayCalendar().day(date(2026, 12, 18)).is_working is True


@pytest.mark.parametrize(
    ("stored", "candidates", "expected"),
    [
        ("anna@osla.example", ["anna"], True),
        ("anna@osla.example", [" ANNA@OSLA.example "], True),
        ("Anna@OSLA.example", [None, "anna@osla.example"], True),
        ("anna", ["anna@osla.example"], True),
        ("anna@osla.example", ["anna@other.example"], False),
        ("anna@osla.example", ["anna.i"], False),
        ("anna@osla.example", ["", "@osla.example", "anna@"], False),
    ],
)
def test_login_matches(stored: str, candidates: list[str | None], expected: bool) -> None:
    assert login_matches(stored, *candidates) is expected


def test_login_parse_rejects_empty() -> None:
    with pytest.raises(ValueError):
        Login.parse("   ")
    assert Login.parse("A@B") == Login("a", "b")
