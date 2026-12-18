"""Тесты воронки и сигнала компании (support.services.funnel)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from support.services.business_time import (
    CalendarDay,
    ProductionCalendar,
    WorkingDays,
    WorkingMinutes,
    WorkSchedule,
)
from support.services.funnel import (
    CLOCK_SKEW,
    DEFAULT_THRESHOLDS,
    CalendarDays,
    CompanyInputs,
    DaysSinceStage,
    Signal,
    Stage,
    StuckEpisode,
    Threshold,
    company_signal,
    funnel_position,
    portfolio_sort_key,
    stuck_check,
    stuck_episodes,
)
from tests.unit.services.helpers import NoOffset, exactly

MSK = ZoneInfo("Europe/Moscow")
SCHEDULE = WorkSchedule(timezone=MSK, day_start=time(10), day_end=time(19))


class WeekCalendar:
    """Синтетический календарь: пн–пт рабочие, сб–вс выходные."""

    def day(self, value: date) -> CalendarDay | None:
        return CalendarDay(is_working=value.weekday() < 5)


CALENDAR = WeekCalendar()


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=MSK)


def check(
    dates: dict[Stage, datetime],
    now: datetime,
    thresholds: dict[Stage, Threshold] | None = None,
) -> bool:
    result = stuck_check(
        dates, now, DEFAULT_THRESHOLDS if thresholds is None else thresholds, SCHEDULE, CALENDAR
    )
    assert result is not None
    return result.is_stuck


def signal(
    dates: dict[Stage, datetime], now: datetime, failed: bool = False, perm: bool = False
) -> Signal | None:
    inputs = CompanyInputs(stage_dates=dates, has_failed_user=failed, has_permission_user=perm)
    return company_signal(inputs, now, DEFAULT_THRESHOLDS, SCHEDULE, CALENDAR).signal


# --- Позиция в воронке ---


def test_position_is_latest_reached_stage() -> None:
    dates = {Stage.APPLICATION_SUBMITTED: at(1, 10), Stage.ORGANIZATION_VERIFIED: at(1, 11)}
    position = funnel_position(dates, at(3, 11))
    assert position is not None
    assert (position.stage, position.entered_at, position.time_on_stage) == (
        Stage.ORGANIZATION_VERIFIED,
        at(1, 11),
        timedelta(days=2),
    )


def test_skipped_stage_is_allowed() -> None:
    dates = {Stage.APPLICATION_SUBMITTED: at(1, 10), Stage.FIRST_VALUE: at(4, 10)}
    position = funnel_position(dates, at(5, 10))
    assert position is not None and position.stage == Stage.FIRST_VALUE


def test_no_dates_no_position() -> None:
    assert funnel_position({}, at(1, 10)) is None
    assert stuck_check({}, at(1, 10), DEFAULT_THRESHOLDS, SCHEDULE, CALENDAR) is None
    assert signal({}, at(1, 10)) is None


def test_user_problems_are_signalled_without_stage_dates() -> None:
    assert signal({}, at(1, 10), failed=True) == Signal.FAILED
    assert signal({}, at(1, 10), perm=True) == Signal.PERMISSION


def test_small_clock_skew_is_tolerated() -> None:
    now = at(1, 10)
    position = funnel_position({Stage.APPLICATION_SUBMITTED: now + timedelta(minutes=4)}, now)
    assert position is not None
    assert (position.entered_at, position.time_on_stage) == (now, timedelta())


def test_date_exactly_at_skew_limit_is_tolerated() -> None:
    now = at(1, 10)
    position = funnel_position({Stage.APPLICATION_SUBMITTED: now + CLOCK_SKEW}, now)
    assert position is not None and position.entered_at == now


def test_future_date_beyond_skew_is_rejected() -> None:
    now = at(1, 10)
    with pytest.raises(ValueError, match="из будущего"):
        funnel_position({Stage.APPLICATION_SUBMITTED: now + CLOCK_SKEW + timedelta(minutes=1)}, now)


@pytest.mark.parametrize(
    "bad", [datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 10, tzinfo=NoOffset())]
)
def test_dates_without_offset_are_rejected(bad: datetime) -> None:
    stage_message = (
        "stage_dates[APPLICATION_SUBMITTED]: ожидается дата со временем и часовым поясом"
    )
    with pytest.raises(ValueError, match=exactly(stage_message)):
        funnel_position({Stage.APPLICATION_SUBMITTED: bad}, at(1, 10))
    with pytest.raises(
        ValueError, match=exactly("now: ожидается дата со временем и часовым поясом")
    ):
        funnel_position({}, bad)


# --- Пороги «застрял» ---


def test_working_days_threshold() -> None:
    dates = {Stage.APPLICATION_SUBMITTED: at(11, 15)}  # пт 15:00 → вт 15:00
    assert not check(dates, at(15, 15))
    assert check(dates, at(15, 15, 1))


def test_working_minutes_threshold() -> None:
    dates = {Stage.ORGANIZATION_VERIFIED: at(14, 18, 30)}  # 60 рабочих минут → вт 10:30
    assert not check(dates, at(15, 10, 30))
    assert check(dates, at(15, 10, 31))


def test_calendar_days_threshold() -> None:
    dates = {Stage.INVITES_SENT: at(1, 12)}
    assert not check(dates, at(4, 12))
    assert check(dates, at(4, 12, 1))


def test_days_since_ready_threshold() -> None:
    dates = {Stage.SPACE_READY: at(1, 12), Stage.TEAM_CONNECTED: at(7, 12)}
    assert not check(dates, at(8, 12))
    assert check(dates, at(8, 12, 1))


def test_days_since_missing_stage_is_not_stuck() -> None:
    result = stuck_check(
        {Stage.TEAM_CONNECTED: at(1, 12)}, at(30, 12), DEFAULT_THRESHOLDS, SCHEDULE, CALENDAR
    )
    assert result is not None
    assert (result.due_at, result.is_stuck) == (None, False)


def test_regular_work_is_never_stuck() -> None:
    result = stuck_check(
        {Stage.REGULAR_WORK: at(1, 12)}, at(31, 12), DEFAULT_THRESHOLDS, SCHEDULE, CALENDAR
    )
    assert result is not None
    assert (result.threshold, result.is_stuck) == (None, False)


@pytest.mark.parametrize("days", [0, -1, True])
def test_threshold_days_must_be_positive(days: int) -> None:
    message = exactly("days: ожидается целое число > 0")
    with pytest.raises(ValueError, match=message):
        CalendarDays(days)
    with pytest.raises(ValueError, match=message):
        DaysSinceStage(Stage.SPACE_READY, days)


def test_default_thresholds_cover_all_but_last_stage() -> None:
    assert set(DEFAULT_THRESHOLDS) == set(Stage) - {Stage.REGULAR_WORK}
    assert DEFAULT_THRESHOLDS[Stage.APPLICATION_SUBMITTED] == WorkingDays(2)
    assert DEFAULT_THRESHOLDS[Stage.ORGANIZATION_VERIFIED] == WorkingMinutes(60)
    assert DEFAULT_THRESHOLDS[Stage.TEAM_CONNECTED] == DaysSinceStage(Stage.SPACE_READY, 7)


# --- Сигнал ---


STUCK_DATES = {Stage.ADMIN_LOGGED_IN: at(1, 12)}


def test_signal_priority() -> None:
    now = at(5, 12)
    assert signal(STUCK_DATES, now, failed=True, perm=True) == Signal.FAILED
    assert signal(STUCK_DATES, now, perm=True) == Signal.PERMISSION
    assert signal(STUCK_DATES, now) == Signal.STUCK
    assert signal(STUCK_DATES, at(1, 13)) == Signal.OK


def test_signal_uses_work_schedule_and_calendar() -> None:
    # Порог «Заявки» — 2 рабочих дня: пт 15:00 → вт 15:00 через выходные.
    dates = {Stage.APPLICATION_SUBMITTED: at(11, 15)}
    assert signal(dates, at(15, 15)) == Signal.OK
    assert signal(dates, at(15, 15, 1)) == Signal.STUCK


def test_signal_carries_reasoning() -> None:
    inputs = CompanyInputs(STUCK_DATES, has_failed_user=False, has_permission_user=False)
    result = company_signal(inputs, at(5, 12), DEFAULT_THRESHOLDS, SCHEDULE, CALENDAR)
    assert result.position is not None and result.position.stage == Stage.ADMIN_LOGGED_IN
    assert result.stuck is not None
    assert (result.stuck.threshold, result.stuck.due_at) == (CalendarDays(1), at(2, 12))


# --- Порядок портфеля ---


def test_portfolio_order_follows_spec() -> None:
    rows = {
        "ok-blocking": portfolio_sort_key(Signal.OK, True, timedelta(days=1)),
        "ok": portfolio_sort_key(Signal.OK, False, timedelta(days=9)),
        "stuck-long": portfolio_sort_key(Signal.STUCK, False, timedelta(days=5)),
        "stuck-short": portfolio_sort_key(Signal.STUCK, False, timedelta(days=2)),
        "failed": portfolio_sort_key(Signal.FAILED, False, timedelta(hours=1)),
        "permission": portfolio_sort_key(Signal.PERMISSION, False, None),
        "no-data": portfolio_sort_key(None, False, None),
    }
    assert sorted(rows, key=rows.__getitem__) == [
        "failed",
        "permission",
        "stuck-long",
        "stuck-short",
        "ok-blocking",
        "ok",
        "no-data",
    ]


def test_blocking_ticket_lifts_ok_company_to_top_group() -> None:
    assert portfolio_sort_key(Signal.OK, True, None)[0] == 0
    assert portfolio_sort_key(Signal.OK, False, None)[0] == 1


def test_unknown_time_on_stage_ranks_as_shortest() -> None:
    # Без данных о времени на этапе компания ниже любой с известным временем, даже секундой.
    rows = {
        "unknown": portfolio_sort_key(Signal.STUCK, False, None),
        "half-second": portfolio_sort_key(Signal.STUCK, False, timedelta(milliseconds=500)),
        "one-second": portfolio_sort_key(Signal.STUCK, False, timedelta(seconds=1)),
    }
    assert sorted(rows, key=rows.__getitem__) == ["one-second", "half-second", "unknown"]


# --- История застреваний ---


class GapCalendar:
    """Календарь без данных: срок в рабочем времени не рассчитать."""

    def day(self, value: date) -> CalendarDay | None:
        return None


def episodes(
    dates: dict[Stage, datetime], now: datetime, calendar: ProductionCalendar = CALENDAR
) -> list[tuple[Stage, datetime]]:
    found = stuck_episodes(dates, now, DEFAULT_THRESHOLDS, SCHEDULE, calendar)
    assert all(isinstance(e, StuckEpisode) for e in found)
    return [(e.stage, e.stuck_at) for e in found]


def test_no_dates_no_episodes() -> None:
    assert episodes({}, at(10, 10)) == []


def test_left_stage_after_due_and_still_stuck_on_next() -> None:
    dates = {Stage.SPACE_READY: at(1, 10), Stage.ADMIN_LOGGED_IN: at(3, 10)}

    assert episodes(dates, at(3, 12)) == [(Stage.SPACE_READY, at(2, 10))]
    assert episodes(dates, at(10, 10)) == [
        (Stage.SPACE_READY, at(2, 10)),
        (Stage.ADMIN_LOGGED_IN, at(4, 10)),
    ]


def test_leaving_exactly_at_due_is_not_stuck() -> None:
    dates = {Stage.SPACE_READY: at(1, 10), Stage.ADMIN_LOGGED_IN: at(2, 10)}

    assert episodes(dates, at(2, 11)) == []


def test_still_on_stage_exactly_at_due_is_not_stuck() -> None:
    assert episodes({Stage.SPACE_READY: at(1, 10)}, at(2, 10)) == []


def test_stage_without_threshold_has_no_episodes() -> None:
    assert episodes({Stage.REGULAR_WORK: at(1, 10)}, at(30, 10)) == []


def test_late_manual_mark_of_lower_stage_never_becomes_current() -> None:
    dates = {
        Stage.ADMIN_LOGGED_IN: at(1, 12),
        Stage.FIRST_VALUE: at(1, 13),
        Stage.APPLICATION_SUBMITTED: at(1, 14),
    }

    assert episodes(dates, at(5, 10)) == [(Stage.FIRST_VALUE, at(3, 13))]


def test_same_moment_goes_to_higher_stage() -> None:
    dates = {Stage.SPACE_READY: at(1, 10), Stage.ADMIN_LOGGED_IN: at(1, 10)}

    assert episodes(dates, at(3, 10)) == [(Stage.ADMIN_LOGGED_IN, at(2, 10))]


def test_skipped_stage_ends_previous_stage() -> None:
    dates = {Stage.SPACE_READY: at(1, 10), Stage.FIRST_VALUE: at(4, 10)}

    assert episodes(dates, at(4, 11)) == [(Stage.SPACE_READY, at(2, 10))]


def test_days_since_missing_anchor_gives_no_episode() -> None:
    assert episodes({Stage.TEAM_CONNECTED: at(1, 10)}, at(20, 10)) == []


def test_calendar_gap_skips_only_that_stage() -> None:
    dates = {Stage.APPLICATION_SUBMITTED: at(1, 10), Stage.SPACE_READY: at(10, 10)}

    assert episodes(dates, at(20, 10), GapCalendar()) == [(Stage.SPACE_READY, at(11, 10))]


def test_future_dates_are_clamped_to_now() -> None:
    now = at(3, 10)
    dates = {Stage.SPACE_READY: at(1, 10), Stage.ADMIN_LOGGED_IN: now + timedelta(days=1)}

    assert episodes(dates, now) == [(Stage.SPACE_READY, at(2, 10))]


@pytest.mark.parametrize(
    ("dates", "now"),
    [
        ({Stage.SPACE_READY: datetime(2026, 12, 1, 10)}, at(3, 10)),
        ({}, datetime(2026, 12, 3, 10)),
    ],
    ids=["naive-stage-date", "naive-now"],
)
def test_episodes_reject_dates_without_offset(dates: dict[Stage, datetime], now: datetime) -> None:
    with pytest.raises(ValueError, match="часовым поясом"):
        episodes(dates, now)
