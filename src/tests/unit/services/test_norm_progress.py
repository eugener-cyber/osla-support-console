"""Остаток норматива первого ответа в рабочих минутах (#265)."""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta

from support.services.business_time import CalendarDay
from support.services.tickets import NormProgress, norm_progress
from tests.unit.services.test_business_time import CALENDAR, SCHEDULE, at

# Рабочий день 10:00–19:00 МСК; 14.12.2026 — понедельник, 19–20.12 — суббота (рабочая) и воскресенье.


def progress(
    created: datetime, due: datetime | None, now: datetime, responded: datetime | None = None
) -> NormProgress:
    return norm_progress(created, due, responded, now, SCHEDULE, CALENDAR)


def test_left_inside_working_day() -> None:
    p = progress(at(12, 14, 10), at(12, 14, 14), now=at(12, 14, 12, 37))
    assert p == NormProgress(left=83, total=240, spent=None)


def test_night_does_not_count() -> None:
    # Срок завтра в 11:00, сейчас вечер: осталось 18:00–19:00 сегодня и 10:00–11:00 завтра.
    p = progress(at(12, 14, 16), at(12, 15, 11), now=at(12, 14, 18))
    assert p.left == 120
    assert p.total == 240


def test_overdue_counts_only_working_minutes() -> None:
    # Срок пятница 18:00, сейчас понедельник 10:40: 60 мин в пятницу + 40 мин в понедельник.
    p = progress(at(12, 25, 14), at(12, 25, 18), now=at(12, 28, 10, 40))
    assert p.left == -100


def test_overdue_outside_hours_is_zero() -> None:
    # Срок истёк в 19:00 (конец дня), сейчас 22:00: рабочего времени после срока ещё не было.
    p = progress(at(12, 14, 15), at(12, 14, 19), now=at(12, 14, 22))
    assert p.left == 0


def test_exactly_at_due() -> None:
    p = progress(at(12, 14, 10), at(12, 14, 14), now=at(12, 14, 14))
    assert p.left == 0


def test_responded_gives_spent_only() -> None:
    p = progress(at(12, 14, 10), at(12, 14, 14), now=at(12, 14, 16), responded=at(12, 14, 10, 35))
    assert p == NormProgress(left=None, total=None, spent=35)


def test_spent_without_due() -> None:
    p = progress(at(12, 14, 10), None, now=at(12, 14, 16), responded=at(12, 14, 11))
    assert p == NormProgress(left=None, total=None, spent=60)


def test_no_due() -> None:
    assert progress(at(12, 14, 10), None, now=at(12, 14, 11)) == NormProgress(None, None, None)


def test_calendar_gap_gives_none() -> None:
    # Календарь знает только 01.12.2026–28.02.2027: до марта расчёт не дойдёт.
    p = progress(at(2, 26, 10, year=2027), at(2, 26, 14, year=2027), now=at(3, 2, 12, year=2027))
    assert p == NormProgress(left=None, total=None, spent=None)


class WeekdaysCalendar:
    def day(self, value: date) -> CalendarDay | None:
        return CalendarDay(is_working=value.weekday() < 5)


def test_long_overdue_is_fast() -> None:
    created = at(11, 3, 10, year=2025)
    due = at(11, 3, 14, year=2025)
    now = due + timedelta(days=400)
    calendar = WeekdaysCalendar()
    started = time.perf_counter()
    p = norm_progress(created, due, None, now, SCHEDULE, calendar)
    elapsed = time.perf_counter() - started
    assert p.left is not None and p.left < 0
    assert elapsed < 0.05
