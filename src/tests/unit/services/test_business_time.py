"""Тесты нормативов в рабочем времени (support.services.business_time)."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from support.services.business_time import (
    MAX_DAYS_WITHOUT_WORK,
    CalendarDay,
    CalendarGapError,
    HoursChange,
    WorkingDays,
    WorkingMinutes,
    WorkSchedule,
    deadline,
    elapsed_working_minutes,
    is_working_moment,
    next_working_moment,
)
from tests.unit.services.helpers import NoOffset, exactly

MSK = ZoneInfo("Europe/Moscow")
SCHEDULE = WorkSchedule(timezone=MSK, day_start=time(10), day_end=time(19))
KNOWN_FROM = date(2026, 12, 1)
KNOWN_TO = date(2027, 2, 28)

# Тестовый календарь, не официальный: выходные сб/вс, каникулы 1–8 января 2027,
# праздник 23 февраля, рабочая суббота 19 декабря 2026, 31 декабря сокращён на час.
HOLIDAYS = {date(2027, 1, d) for d in range(1, 9)} | {date(2027, 2, 23)}
WORKING_WEEKENDS = {date(2026, 12, 19)}
SHORTENED = {date(2026, 12, 30): 60, date(2026, 12, 31): 60}


class FakeCalendar:
    def day(self, value: date) -> CalendarDay | None:
        if not KNOWN_FROM <= value <= KNOWN_TO:
            return None
        if value in WORKING_WEEKENDS:
            return CalendarDay(is_working=True)
        if value in HOLIDAYS or value.weekday() >= 5:
            return CalendarDay(is_working=False)
        return CalendarDay(is_working=True, shortened_minutes=SHORTENED.get(value, 0))


class NoWorkCalendar:
    def day(self, value: date) -> CalendarDay | None:
        return CalendarDay(is_working=False)


CALENDAR = FakeCalendar()


def at(month: int, day: int, hour: int, minute: int = 0, year: int = 2026) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=MSK)


def due(start: datetime, norm: WorkingMinutes | WorkingDays) -> datetime:
    return deadline(start, norm, SCHEDULE, CALENDAR)


# --- WorkingMinutes ---


def test_one_hour_inside_day() -> None:
    assert due(at(12, 14, 10, 30), WorkingMinutes(60)) == at(12, 14, 11, 30)


def test_four_hours_cross_night() -> None:
    assert due(at(12, 14, 17), WorkingMinutes(240)) == at(12, 15, 12)


def test_ends_exactly_at_close() -> None:
    assert due(at(12, 14, 18), WorkingMinutes(60)) == at(12, 14, 19)


@pytest.mark.parametrize(
    "start",
    [at(12, 12, 12), at(12, 14, 3), at(12, 11, 19), at(12, 11, 23, 59)],
    ids=["saturday", "monday-night", "friday-close", "friday-late"],
)
def test_start_outside_hours_counts_from_next_opening(start: datetime) -> None:
    assert due(start, WorkingMinutes(60)) == at(12, 14, 11)


def test_working_saturday_is_counted() -> None:
    assert due(at(12, 18, 18), WorkingMinutes(120)) == at(12, 19, 11)


def test_shortened_days_are_counted() -> None:
    # 30.12 до 18:00, 31.12 до 18:00, затем каникулы до 8.01 включительно.
    assert due(at(12, 30, 17), WorkingMinutes(60 + 480 + 30)) == at(1, 11, 10, 30, year=2027)


def test_result_is_in_schedule_timezone() -> None:
    start = datetime(2026, 12, 14, 7, 30, tzinfo=UTC)  # 10:30 МСК
    result = due(start, WorkingMinutes(60))
    assert result == at(12, 14, 11, 30)
    assert result.tzinfo == MSK


# --- WorkingDays: тот же час через N рабочих дней ---


def test_two_days_same_hour() -> None:
    assert due(at(12, 18, 15), WorkingDays(2)) == at(12, 21, 15)  # пт → сб(раб.) → пн


def test_two_days_over_weekend() -> None:
    assert due(at(12, 11, 15), WorkingDays(2)) == at(12, 15, 15)


def test_days_start_outside_hours() -> None:
    assert due(at(12, 14, 21), WorkingDays(2)) == at(12, 17, 10)  # пн 21:00 → чт 10:00


def test_days_start_before_opening() -> None:
    assert due(at(12, 14, 8), WorkingDays(2)) == at(12, 16, 10)


def test_days_through_january_holidays() -> None:
    assert due(at(12, 31, 12), WorkingDays(2)) == at(1, 12, 12, year=2027)


def test_days_same_hour_after_shortened_close() -> None:
    assert due(at(12, 28, 18, 30), WorkingDays(2)) == at(12, 30, 18)


# --- elapsed_working_minutes ---


def test_elapsed_inside_day() -> None:
    assert elapsed_working_minutes(at(12, 14, 10), at(12, 14, 11, 30), SCHEDULE, CALENDAR) == 90


def test_elapsed_over_weekend_and_night() -> None:
    assert elapsed_working_minutes(at(12, 11, 18), at(12, 14, 11), SCHEDULE, CALENDAR) == 120


@pytest.mark.parametrize(
    ("start", "end"),
    [(at(12, 14, 12), at(12, 14, 11)), (at(12, 12, 10), at(12, 13, 18))],
    ids=["end-before-start", "weekend"],
)
def test_elapsed_zero(start: datetime, end: datetime) -> None:
    assert elapsed_working_minutes(start, end, SCHEDULE, CALENDAR) == 0


def test_elapsed_matches_minutes_deadline() -> None:
    rng = random.Random(20261216)
    for _ in range(200):
        start = at(12, 1, 0) + timedelta(minutes=rng.randrange(0, 40 * 24 * 60))
        minutes = rng.randrange(1, 3000)
        end = due(start, WorkingMinutes(minutes))
        assert elapsed_working_minutes(start, end, SCHEDULE, CALENDAR) == minutes


# --- Ошибки ---


def test_calendar_gap_is_an_error() -> None:
    with pytest.raises(CalendarGapError) as error:
        due(at(2, 26, 12, year=2027), WorkingDays(5))
    assert error.value.day == date(2027, 3, 1)
    assert str(error.value) == "производственный календарь не содержит 2027-03-01"


def test_elapsed_calendar_gap_is_an_error() -> None:
    with pytest.raises(CalendarGapError):
        elapsed_working_minutes(
            at(2, 26, 12, year=2027), at(3, 2, 12, year=2027), SCHEDULE, CALENDAR
        )


def test_calendar_without_working_days_is_an_error() -> None:
    with pytest.raises(
        ValueError, match=exactly("в календаре нет рабочих дней больше года подряд")
    ):
        deadline(at(12, 14, 12), WorkingMinutes(1), SCHEDULE, NoWorkCalendar())


def _gaps_calendar(*gaps: tuple[date, int]) -> object:
    """Все дни рабочие, кроме перерывов ``(первый день, длина)``."""
    off = {first + timedelta(days=i) for first, length in gaps for i in range(length)}

    class Gaps:
        def day(self, value: date) -> CalendarDay | None:
            return CalendarDay(is_working=value not in off)

    return Gaps()


def test_longest_allowed_gap_between_working_days() -> None:
    # Перерыв ровно в MAX_DAYS_WITHOUT_WORK дней допустим, и счётчик сбрасывается
    # на рабочем дне: два таких перерыва подряд — тоже не ошибка.
    first_gap = date(2026, 12, 15)
    second_gap = first_gap + timedelta(days=MAX_DAYS_WITHOUT_WORK + 1)
    calendar = _gaps_calendar(
        (first_gap, MAX_DAYS_WITHOUT_WORK), (second_gap, MAX_DAYS_WITHOUT_WORK)
    )
    result = deadline(at(12, 14, 12), WorkingDays(2), SCHEDULE, calendar)  # type: ignore[arg-type]
    expected_day = second_gap + timedelta(days=MAX_DAYS_WITHOUT_WORK)
    assert result == datetime.combine(expected_day, time(12), MSK)


def test_gap_one_day_longer_is_an_error() -> None:
    calendar = _gaps_calendar((date(2026, 12, 15), MAX_DAYS_WITHOUT_WORK + 1))
    with pytest.raises(ValueError, match="рабочих дней"):
        deadline(at(12, 14, 12), WorkingDays(1), SCHEDULE, calendar)  # type: ignore[arg-type]


@pytest.mark.parametrize("call", ["deadline", "elapsed-start", "elapsed-end"])
def test_naive_datetime_is_rejected(call: str) -> None:
    naive, aware = datetime(2026, 12, 14, 12), at(12, 14, 12)
    name = "end" if call == "elapsed-end" else "start"
    message = exactly(f"{name}: ожидается дата со временем и часовым поясом")
    with pytest.raises(ValueError, match=message):
        if call == "deadline":
            deadline(naive, WorkingMinutes(1), SCHEDULE, CALENDAR)
        elif call == "elapsed-start":
            elapsed_working_minutes(naive, aware, SCHEDULE, CALENDAR)
        else:
            elapsed_working_minutes(aware, naive, SCHEDULE, CALENDAR)


def test_timezone_without_offset_is_rejected() -> None:
    broken = datetime(2026, 12, 14, 12, tzinfo=NoOffset())
    with pytest.raises(ValueError, match="start: ожидается"):
        deadline(broken, WorkingMinutes(1), SCHEDULE, CALENDAR)


@pytest.mark.parametrize("value", [0, -1, True])
def test_norm_must_be_positive_int(value: int) -> None:
    with pytest.raises(ValueError, match=exactly("minutes: ожидается целое число > 0")):
        WorkingMinutes(value)
    with pytest.raises(ValueError, match=exactly("days: ожидается целое число > 0")):
        WorkingDays(value)


def test_schedule_end_must_follow_start() -> None:
    message = exactly("day_end: конец рабочего дня должен быть позже начала")
    with pytest.raises(ValueError, match=message):
        WorkSchedule(timezone=MSK, day_start=time(19), day_end=time(10))
    with pytest.raises(ValueError, match=message):
        WorkSchedule(timezone=MSK, day_start=time(10), day_end=time(10))


def test_schedule_times_have_no_timezone() -> None:
    message = "day_start, day_end: время без часового пояса, пояс задаёт timezone"
    with pytest.raises(ValueError, match=exactly(message)):
        WorkSchedule(timezone=MSK, day_start=time(10, tzinfo=UTC), day_end=time(19))


def test_negative_shortening_is_rejected() -> None:
    with pytest.raises(ValueError, match=exactly("shortened_minutes: ожидается число ≥ 0")):
        CalendarDay(is_working=True, shortened_minutes=-5)


def test_fully_shortened_day_is_not_working() -> None:
    class Short(FakeCalendar):
        def day(self, value: date) -> CalendarDay | None:
            if value == date(2026, 12, 15):
                return CalendarDay(is_working=True, shortened_minutes=9 * 60)
            return super().day(value)

    assert deadline(at(12, 14, 18), WorkingMinutes(120), SCHEDULE, Short()) == at(12, 16, 11)


@pytest.mark.parametrize("shortened", [9 * 60, 9 * 60 + 30])
def test_fully_shortened_day_is_not_a_working_day(shortened: int) -> None:
    # «Тот же час через день» перескакивает день, сокращённый до нуля и больше.
    class Short(FakeCalendar):
        def day(self, value: date) -> CalendarDay | None:
            if value == date(2026, 12, 15):
                return CalendarDay(is_working=True, shortened_minutes=shortened)
            return super().day(value)

    assert deadline(at(12, 14, 12), WorkingDays(1), SCHEDULE, Short()) == at(12, 16, 12)


def test_days_from_exactly_closing_time_start_next_morning() -> None:
    # Обращение в 19:00 ровно — уже нерабочее время: отсчёт с 10:00 следующего дня.
    assert due(at(12, 14, 19), WorkingDays(1)) == at(12, 16, 10)


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 12, 14, 10, tzinfo=MSK), True),  # начало дня
        (datetime(2026, 12, 14, 18, 59, tzinfo=MSK), True),
        (datetime(2026, 12, 14, 19, tzinfo=MSK), False),  # конец дня — уже нерабочее
        (datetime(2026, 12, 14, 9, 59, tzinfo=MSK), False),
        (datetime(2026, 12, 13, 12, tzinfo=MSK), False),  # воскресенье
        (datetime(2026, 12, 19, 12, tzinfo=MSK), True),  # рабочая суббота
        (datetime(2026, 12, 31, 18, 30, tzinfo=MSK), False),  # сокращённый день
        (datetime(2026, 12, 14, 7, tzinfo=UTC), True),  # 10:00 МСК
    ],
)
def test_is_working_moment(moment: datetime, expected: bool) -> None:
    assert is_working_moment(moment, SCHEDULE, FakeCalendar()) is expected


def test_is_working_moment_needs_the_calendar_and_a_timezone() -> None:
    with pytest.raises(CalendarGapError):
        is_working_moment(datetime(2030, 1, 1, 12, tzinfo=MSK), SCHEDULE, FakeCalendar())
    with pytest.raises(ValueError, match="часовым поясом"):
        is_working_moment(datetime(2026, 12, 14, 12), SCHEDULE, FakeCalendar())


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 12, 14, 12, tzinfo=MSK), datetime(2026, 12, 14, 12, tzinfo=MSK)),
        (datetime(2026, 12, 14, 19, tzinfo=MSK), datetime(2026, 12, 15, 10, tzinfo=MSK)),
        (datetime(2026, 12, 31, 18, 30, tzinfo=MSK), datetime(2027, 1, 11, 10, tzinfo=MSK)),
    ],
    ids=["working", "evening", "new-year-holidays"],
)
def test_next_working_moment(moment: datetime, expected: datetime) -> None:
    assert next_working_moment(moment, SCHEDULE, FakeCalendar()) == expected


def test_next_working_moment_needs_a_timezone() -> None:
    with pytest.raises(ValueError, match="часовым поясом"):
        next_working_moment(datetime(2026, 12, 14, 12), SCHEDULE, FakeCalendar())


# --- история рабочих часов (#139) ---

# С понедельника 14.12.2026 служба работает 09:00–18:00, со среды 16.12 — 12:00–20:00.
HISTORY = WorkSchedule(
    timezone=MSK,
    day_start=time(10),
    day_end=time(19),
    changes=(
        HoursChange(date(2026, 12, 14), time(9), time(18)),
        HoursChange(date(2026, 12, 16), time(12), time(20)),
    ),
)


def test_hours_on_picks_the_last_change_not_after_the_day() -> None:
    assert HISTORY.hours_on(date(2026, 12, 11)) == (time(10), time(19))
    assert HISTORY.hours_on(date(2026, 12, 14)) == (time(9), time(18))
    assert HISTORY.hours_on(date(2026, 12, 15)) == (time(9), time(18))
    assert HISTORY.hours_on(date(2026, 12, 16)) == (time(12), time(20))
    assert HISTORY.hours_on(date(2027, 1, 20)) == (time(12), time(20))


def test_deadline_crosses_the_date_of_a_change() -> None:
    # Пт 11.12 18:00 по старым часам (до 19:00) → 60 минут; остаток 60 минут — Пн 14.12 с 09:00.
    norm = WorkingMinutes(120)
    assert deadline(at(12, 11, 18), norm, HISTORY, CALENDAR) == at(12, 14, 10)
    # Вт 15.12 17:00 (до 18:00) → 60 минут; остаток — Ср 16.12 с 12:00.
    assert deadline(at(12, 15, 17), norm, HISTORY, CALENDAR) == at(12, 16, 13)


def test_elapsed_minutes_use_the_hours_of_each_day() -> None:
    # Пт 11.12 10–19 (9 ч) + Пн 14.12 9–18 (9 ч) + Вт 9–18 (9 ч) + Ср 12–20 (8 ч).
    start, end = at(12, 11, 0), at(12, 17, 0)
    assert elapsed_working_minutes(start, end, HISTORY, CALENDAR) == (9 + 9 + 9 + 8) * 60


def test_working_moment_follows_the_day_hours() -> None:
    assert is_working_moment(at(12, 11, 9, 30), HISTORY, CALENDAR) is False
    assert is_working_moment(at(12, 14, 9, 30), HISTORY, CALENDAR) is True
    assert is_working_moment(at(12, 16, 9, 30), HISTORY, CALENDAR) is False
    assert next_working_moment(at(12, 16, 9, 30), HISTORY, CALENDAR) == at(12, 16, 12)


def test_change_applies_to_the_whole_day_it_was_saved() -> None:
    # Граница точности (ADR-0009): часы, сохранённые в среду днём, действуют на всю среду,
    # так что ответ в среду в 11:00 по новым часам (с 12:00) — нерабочее время.
    assert elapsed_working_minutes(at(12, 16, 10), at(12, 16, 11), HISTORY, CALENDAR) == 0


def test_changes_must_go_in_date_order() -> None:
    with pytest.raises(ValueError, match="по возрастанию даты"):
        WorkSchedule(
            timezone=MSK,
            day_start=time(10),
            day_end=time(19),
            changes=(
                HoursChange(date(2026, 12, 16), time(9), time(18)),
                HoursChange(date(2026, 12, 14), time(9), time(18)),
            ),
        )


def test_change_hours_are_checked() -> None:
    with pytest.raises(ValueError, match="позже начала"):
        HoursChange(date(2026, 12, 14), time(18), time(9))
