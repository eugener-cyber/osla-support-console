"""Даты этапов воронки по действиям пользователей (ADR-0012)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from support.services.funnel import Stage
from support.services.funnel_stages import (
    CompletedStep,
    FunnelRules,
    merged,
    stage_dates,
)

RULES = FunnelRules()
# Понедельник 07.12.2026, 00:00 МСК.
MONDAY = datetime(2026, 12, 6, 21, tzinfo=UTC)
A, B, C, D = (uuid4() for _ in range(4))


def at(days: float) -> datetime:
    return MONDAY + timedelta(days=days)


def steps(*pairs: tuple[UUID, float]) -> list[CompletedStep]:
    return [CompletedStep(user, at(days)) for user, days in pairs]


def week_of_three(week: int) -> list[CompletedStep]:
    """Три пользователя в неделе ``week``: последний — в среду."""
    return steps((A, 7 * week), (B, 7 * week + 1), (C, 7 * week + 2))


def test_nothing_happened_nothing_reached() -> None:
    assert stage_dates([], [], RULES) == {}


def test_first_login_and_first_step() -> None:
    dates = stage_dates([at(2), at(1)], steps((A, 3), (B, 2.5)), RULES)

    assert dates == {Stage.ADMIN_LOGGED_IN: at(1), Stage.FIRST_VALUE: at(2.5)}


def test_team_connected_on_the_third_users_first_login() -> None:
    assert stage_dates([at(5), at(1), at(3)], [], RULES)[Stage.TEAM_CONNECTED] == at(5)
    assert Stage.TEAM_CONNECTED not in stage_dates([at(1), at(3)], [], RULES)


def test_activated_when_the_third_user_completes_a_step_within_seven_days() -> None:
    dates = stage_dates([], steps((A, 0), (A, 1), (B, 3), (C, 6.9)), RULES)

    assert dates[Stage.ACTIVATED] == at(6.9)


def test_users_further_apart_than_the_window_do_not_activate() -> None:
    # Ровно 7×24 ч — уже вне окна: A выпал, когда пришёл C.
    assert Stage.ACTIVATED not in stage_dates([], steps((A, 0), (B, 3), (C, 7)), RULES)
    later = stage_dates([], steps((A, 0), (B, 3), (C, 7), (A, 8)), RULES)
    assert later[Stage.ACTIVATED] == at(8)


def test_one_user_many_steps_is_not_activation() -> None:
    assert Stage.ACTIVATED not in stage_dates([], steps(*((A, d / 10) for d in range(50))), RULES)


def test_regular_work_after_three_weeks_in_a_row() -> None:
    found = [*week_of_three(0), *week_of_three(1), *week_of_three(2)]

    dates = stage_dates([], found, RULES)

    assert dates[Stage.REGULAR_WORK] == at(16)
    assert dates[Stage.ACTIVATED] == at(2)
    assert dates[Stage.ACTIVATED] <= dates[Stage.REGULAR_WORK]


def test_a_week_counts_as_soon_as_three_users_are_in_it() -> None:
    late = steps((A, 14), (B, 15), (C, 15.5), (D, 20))

    dates = stage_dates([], [*week_of_three(0), *week_of_three(1), *late], RULES)

    assert dates[Stage.REGULAR_WORK] == at(15.5)


def test_a_missed_week_resets_the_series() -> None:
    found = [*week_of_three(0), *week_of_three(1), *week_of_three(3), *week_of_three(4)]

    assert Stage.REGULAR_WORK not in stage_dates([], found, RULES)
    dates = stage_dates([], [*found, *week_of_three(5)], RULES)
    assert dates[Stage.REGULAR_WORK] == at(37)


def test_week_boundary_is_monday_midnight_moscow() -> None:
    # Воскресенье 23:59 МСК = 20:59 UTC — ещё прошлая неделя; понедельник 00:00 МСК — новая.
    sunday = MONDAY + timedelta(days=6, hours=23, minutes=59)
    split = [*steps((A, 0), (B, 1)), CompletedStep(C, sunday), *steps((C, 7))]
    weeks = [*week_of_three(1), *week_of_three(2)]

    assert stage_dates([], [*split, *weeks], RULES)[Stage.REGULAR_WORK] == at(16)
    moved = [*steps((A, 0), (B, 1)), CompletedStep(C, sunday + timedelta(minutes=1))]
    assert Stage.REGULAR_WORK not in stage_dates([], [*moved, *weeks], RULES)


def test_rules_come_from_settings_numbers() -> None:
    rules = FunnelRules(team_users=2, active_users=2, regular_weeks=1)

    dates = stage_dates([at(0), at(1)], steps((A, 0), (B, 1)), rules)

    assert dates[Stage.TEAM_CONNECTED] == at(1)
    assert dates[Stage.ACTIVATED] == dates[Stage.REGULAR_WORK] == at(1)


@pytest.mark.parametrize(
    "kwargs",
    [{"team_users": 0}, {"active_users": -1}, {"regular_weeks": True}, {"team_users": 2.5},
     {"active_window": timedelta(0)}],
)  # fmt: skip
def test_rules_reject_nonsense(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        FunnelRules(**kwargs)  # type: ignore[arg-type]


def test_naive_dates_are_refused() -> None:
    with pytest.raises(ValueError):
        stage_dates([datetime(2026, 12, 1)], [], RULES)
    with pytest.raises(ValueError):
        stage_dates([], [CompletedStep(A, datetime(2026, 12, 1))], RULES)


def test_merged_adds_new_stages_and_only_moves_dates_earlier() -> None:
    stored = {Stage.ADMIN_LOGGED_IN: at(2), Stage.FIRST_VALUE: at(3)}
    computed = {Stage.ADMIN_LOGGED_IN: at(1), Stage.FIRST_VALUE: at(4), Stage.ACTIVATED: at(5)}

    assert merged(stored, computed) == {Stage.ADMIN_LOGGED_IN: at(1), Stage.ACTIVATED: at(5)}


def test_merged_never_revokes() -> None:
    assert merged({Stage.ACTIVATED: at(5)}, {}) == {}


def test_a_user_stays_in_the_window_while_any_of_their_steps_is_in_it() -> None:
    # Первый шаг A выпал из окна, второй ещё в нём: A считается.
    dates = stage_dates([], steps((A, 0), (A, 2), (B, 7.5), (C, 8)), RULES)

    assert dates[Stage.ACTIVATED] == at(8)
