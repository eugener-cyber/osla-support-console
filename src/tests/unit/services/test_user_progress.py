"""Тесты шага и причины по пользователю (support.services.user_progress)."""

from __future__ import annotations

import itertools
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest

from support.services.events import (
    ActionFailed,
    ClientError,
    ClientErrorKind,
    LoginMethod,
    Operation,
    PermissionDenied,
    Platform,
    Scenario,
    ScenarioStep,
    ScreenViewed,
    StepStatus,
    UserLogin,
)
from support.services.user_progress import (
    PERMISSION_APPLY_DELAY,
    Counterpart,
    ProgressConfig,
    Reason,
    RightsChange,
    UserEvent,
    user_progress,
    why_denied,
)
from tests.unit.services.helpers import NoOffset, exactly

MSK = ZoneInfo("Europe/Moscow")
USER = UUID("0b8e7f6a-1c2d-4e3f-8a9b-0c1d2e3f4a5b")
OTHER = UUID("7d6c5b4a-3e2f-4a1b-9c8d-7e6f5a4b3c2d")
COMPANY = UUID("1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d")
REQUEST = UUID("9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c6b")
_ids = (UUID(int=n) for n in itertools.count(1))

CONFIG = ProgressConfig(
    scenario_screens={Scenario.TASKS: frozenset({"tasks.list", "tasks.card"})},
    handoff_steps=frozenset({(Scenario.TASKS, "order_sent")}),
)


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=MSK)


def step(
    when: datetime,
    name: str,
    status: StepStatus = StepStatus.STARTED,
    scenario: Scenario = Scenario.TASKS,
    user: UUID = USER,
) -> ScenarioStep:
    return ScenarioStep(next(_ids), when, user, COMPANY, scenario, name, status, Platform.WEB)


def screen(when: datetime, name: str = "tasks.list") -> ScreenViewed:
    return ScreenViewed(next(_ids), when, USER, COMPANY, name, Platform.WEB)


def denied(when: datetime) -> PermissionDenied:
    return PermissionDenied(
        next(_ids),
        when,
        USER,
        COMPANY,
        "tasks.order:accept",
        Operation.ACTION,
        "accept",
        "TASKS",
        "/api/v1/tasks/order/{id}/accept/",
        REQUEST,
    )


def failed(when: datetime) -> ActionFailed:
    return ActionFailed(
        next(_ids),
        when,
        USER,
        COMPANY,
        "TASKS",
        "order",
        None,
        500,
        "server_error",
        "/api/v1/x/",
        REQUEST,
    )


def client_error(when: datetime) -> ClientError:
    return ClientError(
        next(_ids),
        when,
        USER,
        COMPANY,
        "tasks.card",
        "accept",
        ClientErrorKind.OFFLINE,
        None,
        Platform.MOBILE,
    )


def progress(
    events: list[UserEvent],
    now: datetime,
    handoffs: dict[tuple[Scenario, str], Counterpart] | None = None,
) -> tuple[Reason | None, tuple[UUID, ...]]:
    result = user_progress(USER, events, now, CONFIG, handoffs)
    assert result is not None
    return result.reason, result.event_ids


# --- Незавершённый шаг ---


def test_completed_scenario_has_no_progress() -> None:
    events: list[UserEvent] = [
        step(at(1, 10), "accept_order"),
        step(at(1, 11), "accept_order", StepStatus.COMPLETED),
    ]
    assert user_progress(USER, events, at(9, 10), CONFIG) is None
    assert user_progress(USER, [], at(9, 10), CONFIG) is None


def test_open_step_and_last_completed_step() -> None:
    events: list[UserEvent] = [
        step(at(1, 10), "open_card"),
        step(at(1, 10, 5), "open_card", StepStatus.COMPLETED),
        step(at(1, 11), "accept_order"),
    ]
    result = user_progress(USER, events, at(1, 12), CONFIG)
    assert result is not None
    assert (result.scenario, result.step, result.last_completed_step, result.reason) == (
        Scenario.TASKS,
        "accept_order",
        "open_card",
        None,
    )
    assert result.step_started_at == at(1, 11)


def test_completing_one_scenario_keeps_another_open() -> None:
    events: list[UserEvent] = [
        step(at(1, 10), "upload_file", scenario=Scenario.DISK),
        step(at(1, 11), "accept_order"),
        step(at(1, 12), "accept_order", StepStatus.COMPLETED),
    ]
    result = user_progress(USER, events, at(1, 13), CONFIG)
    assert result is not None
    assert (result.scenario, result.step) == (Scenario.DISK, "upload_file")


def test_latest_of_two_open_scenarios_wins() -> None:
    events: list[UserEvent] = [
        step(at(1, 12), "upload_file", scenario=Scenario.DISK),
        step(at(1, 10), "accept_order"),
    ]
    result = user_progress(USER, events, at(1, 13), CONFIG)
    assert result is not None and result.scenario == Scenario.DISK


def test_events_are_sorted_by_time() -> None:
    late_complete = step(at(1, 11), "accept_order", StepStatus.COMPLETED)
    early_start = step(at(1, 10), "accept_order")
    assert user_progress(USER, [late_complete, early_start], at(9, 10), CONFIG) is None


# --- Причины ---


def test_no_permission() -> None:
    denial = denied(at(1, 11))
    assert progress([step(at(1, 10), "accept_order"), denial], at(1, 12)) == (
        Reason.NO_PERMISSION,
        (denial.event_id,),
    )


@pytest.mark.parametrize("make_error", [failed, client_error], ids=["server", "client"])
def test_attempt_failed(make_error: Callable[[datetime], ActionFailed | ClientError]) -> None:
    error = make_error(at(1, 11))
    assert progress([step(at(1, 10), "accept_order"), error], at(1, 12)) == (
        Reason.ATTEMPT_FAILED,
        (error.event_id,),
    )


def test_permission_outranks_failure() -> None:
    events: list[UserEvent] = [
        step(at(1, 10), "accept_order"),
        failed(at(1, 11)),
        denied(at(1, 11)),
    ]
    assert progress(events, at(1, 12))[0] is Reason.NO_PERMISSION


def test_events_before_step_start_are_ignored() -> None:
    events: list[UserEvent] = [denied(at(1, 9)), step(at(1, 10), "accept_order")]
    assert progress(events, at(1, 12)) == (None, ())


def test_denial_at_the_same_second_as_step_start_counts() -> None:
    # Решение Архитектора 17.12.2026: время с точностью до секунды, такой отказ — причина.
    denial = denied(at(1, 10))
    events: list[UserEvent] = [step(at(1, 10), "accept_order"), denial]
    assert progress(events, at(1, 12)) == (Reason.NO_PERMISSION, (denial.event_id,))


def test_failure_at_the_same_second_as_step_start_counts() -> None:
    failure = failed(at(1, 10))
    events: list[UserEvent] = [step(at(1, 10), "accept_order"), failure]
    assert progress(events, at(1, 12)) == (Reason.ATTEMPT_FAILED, (failure.event_id,))


def test_denial_one_second_before_step_start_is_ignored() -> None:
    events: list[UserEvent] = [
        denied(at(1, 10) - timedelta(seconds=1)),
        step(at(1, 10), "accept_order"),
    ]
    assert progress(events, at(1, 12)) == (None, ())


def test_denial_earlier_within_the_same_second_counts() -> None:
    # Шаг в 10:00:00.500, отказ в 10:00:00.200: та же секунда — причина.
    denial = denied(at(1, 10) + timedelta(milliseconds=200))
    events: list[UserEvent] = [
        step(at(1, 10) + timedelta(milliseconds=500), "accept_order"),
        denial,
    ]
    assert progress(events, at(1, 12)) == (Reason.NO_PERMISSION, (denial.event_id,))


def test_denial_in_the_previous_second_is_ignored_despite_fractions() -> None:
    # Шаг в 10:00:00.500, отказ в 09:59:59.900: меньше секунды разницы, но секунда другая.
    events: list[UserEvent] = [
        denied(at(1, 10) - timedelta(milliseconds=100)),
        step(at(1, 10) + timedelta(milliseconds=500), "accept_order"),
    ]
    assert progress(events, at(1, 12)) == (None, ())


def test_views_at_the_same_second_count_and_step_itself_is_not_a_cause() -> None:
    start = step(at(1, 10), "accept_order")
    views = [screen(at(1, 10)) for _ in range(3)]
    assert progress([start, *views], at(1, 12)) == (
        Reason.SEARCHED,
        tuple(v.event_id for v in views),
    )


def test_waiting_for_counterpart() -> None:
    handoff = step(at(1, 10), "order_sent", StepStatus.COMPLETED)
    handoffs = {(Scenario.TASKS, "order_sent"): Counterpart(OTHER, at(1, 9))}
    result = user_progress(USER, [handoff], at(3, 10), CONFIG, handoffs)
    assert result is not None
    assert (result.reason, result.counterpart_user_id, result.event_ids) == (
        Reason.WAITING,
        OTHER,
        (handoff.event_id,),
    )
    assert result.last_completed_step == "order_sent"


def test_waiting_needs_full_wait_period() -> None:
    handoff = step(at(1, 10), "order_sent", StepStatus.COMPLETED)
    handoffs = {(Scenario.TASKS, "order_sent"): Counterpart(OTHER, None)}
    assert progress([handoff], at(3, 9, 59), handoffs) == (None, ())


def test_counterpart_acted_closes_handoff() -> None:
    handoff = step(at(1, 10), "order_sent", StepStatus.COMPLETED)
    handoffs = {(Scenario.TASKS, "order_sent"): Counterpart(OTHER, at(2, 10))}
    assert user_progress(USER, [handoff], at(4, 10), CONFIG, handoffs) is None
    assert user_progress(USER, [handoff], at(9, 10), CONFIG, handoffs) is None  # не «не вернулся»


def test_counterpart_acted_only_before_handoff_keeps_it_open() -> None:
    handoff = step(at(1, 10), "order_sent", StepStatus.COMPLETED)
    acted = at(1, 10) - timedelta(seconds=1)
    handoffs = {(Scenario.TASKS, "order_sent"): Counterpart(OTHER, acted)}
    assert progress([handoff], at(3, 10), handoffs)[0] is Reason.WAITING


def test_counterpart_acted_at_the_same_second_closes_handoff() -> None:
    # Решение Архитектора 17.12.2026: та же секунда, что и передача, закрывает шаг.
    handoff = step(at(1, 10), "order_sent", StepStatus.COMPLETED)
    handoffs = {(Scenario.TASKS, "order_sent"): Counterpart(OTHER, at(1, 10))}
    assert user_progress(USER, [handoff], at(3, 10), CONFIG, handoffs) is None


def test_counterpart_acted_earlier_within_the_same_second_closes_handoff() -> None:
    # Передача в 10:00:00.500, действие в 10:00:00.200.
    handoff = step(at(1, 10) + timedelta(milliseconds=500), "order_sent", StepStatus.COMPLETED)
    acted = at(1, 10) + timedelta(milliseconds=200)
    handoffs = {(Scenario.TASKS, "order_sent"): Counterpart(OTHER, acted)}
    assert user_progress(USER, [handoff], at(3, 10), CONFIG, handoffs) is None


def test_counterpart_acted_in_the_previous_second_keeps_handoff_open() -> None:
    # Передача в 10:00:00.500, действие в 09:59:59.900.
    handoff = step(at(1, 10) + timedelta(milliseconds=500), "order_sent", StepStatus.COMPLETED)
    acted = at(1, 10) - timedelta(milliseconds=100)
    handoffs = {(Scenario.TASKS, "order_sent"): Counterpart(OTHER, acted)}
    assert progress([handoff], at(3, 11), handoffs)[0] is Reason.WAITING


def test_no_counterpart_data_falls_through() -> None:
    handoff = step(at(1, 10), "order_sent", StepStatus.COMPLETED)
    assert progress([handoff], at(4, 10)) == (None, ())
    assert progress([handoff], at(7, 10))[0] is Reason.GONE


def test_searched() -> None:
    views = [screen(at(1, 11, n)) for n in range(3)]
    events: list[UserEvent] = [
        step(at(1, 10), "accept_order"),
        *views,
        screen(at(1, 12), "disk.files"),
    ]
    assert progress(events, at(1, 13)) == (Reason.SEARCHED, tuple(v.event_id for v in views))


def test_single_view_is_enough_when_configured() -> None:
    config = ProgressConfig(scenario_screens=CONFIG.scenario_screens, search_views=1)
    view = screen(at(1, 11))
    result = user_progress(USER, [step(at(1, 10), "accept_order"), view], at(1, 12), config)
    assert result is not None
    assert (result.reason, result.event_ids) == (Reason.SEARCHED, (view.event_id,))


def test_scenario_without_configured_screens_is_never_searching() -> None:
    events: list[UserEvent] = [
        step(at(1, 10), "upload_file", scenario=Scenario.DISK),
        *(screen(at(1, 11, n), "disk.files") for n in range(5)),
    ]
    assert progress(events, at(1, 12)) == (None, ())


def test_two_views_are_not_searching() -> None:
    events: list[UserEvent] = [
        step(at(1, 10), "accept_order"),
        screen(at(1, 11)),
        screen(at(1, 12)),
    ]
    assert progress(events, at(1, 13)) == (None, ())


def test_gone() -> None:
    login = UserLogin(
        next(_ids), at(2, 9), USER, COMPANY, LoginMethod.OIDC, Platform.WEB, None, None, None
    )
    events: list[UserEvent] = [step(at(1, 10), "accept_order"), login]
    assert progress(events, at(7, 9)) == (Reason.GONE, (login.event_id,))
    assert progress(events, at(7, 8, 59)) == (None, ())


# --- Ошибки ---


def test_other_user_event_is_rejected() -> None:
    with pytest.raises(ValueError, match="другого пользователя"):
        user_progress(USER, [step(at(1, 10), "x", user=OTHER)], at(1, 11), CONFIG)


@pytest.mark.parametrize(
    "now", [datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 10, tzinfo=NoOffset())]
)
def test_now_without_offset_is_rejected(now: datetime) -> None:
    with pytest.raises(
        ValueError, match=exactly("now: ожидается дата со временем и часовым поясом")
    ):
        user_progress(USER, [], now, CONFIG)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"search_views": 0}, "search_views: ожидается целое число > 0"),
        ({"search_views": True}, "search_views: ожидается целое число > 0"),
        ({"wait": timedelta()}, "wait, gone: ожидается положительная длительность"),
        ({"gone": timedelta()}, "wait, gone: ожидается положительная длительность"),
        ({"gone": timedelta(-1)}, "wait, gone: ожидается положительная длительность"),
    ],
    ids=["views-zero", "views-bool", "wait-zero", "gone-zero", "gone-negative"],
)
def test_bad_config_is_rejected(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=exactly(message)):
        ProgressConfig(**kwargs)  # type: ignore[arg-type]  # нарочно неверные значения


# --- «Почему отказано» ---


def test_why_denied_with_recent_change() -> None:
    denial = denied(at(1, 12))
    changes = [
        RightsChange(at(1, 9), OTHER),
        RightsChange(at(1, 12) - timedelta(minutes=1), OTHER),
        RightsChange(at(1, 13), None),
    ]
    explanation = why_denied(denial, changes)
    assert (explanation.permission_alias, explanation.operation, explanation.action_name) == (
        "tasks.order:accept",
        "action",
        "accept",
    )
    assert explanation.last_change == changes[1]
    assert explanation.may_not_be_applied


def test_why_denied_change_applied() -> None:
    denial = denied(at(1, 12))
    change = RightsChange(at(1, 12) - PERMISSION_APPLY_DELAY, None)
    explanation = why_denied(denial, [change])
    assert (explanation.last_change, explanation.may_not_be_applied) == (change, False)


def test_why_denied_without_changes() -> None:
    explanation = why_denied(denied(at(1, 12)), [])
    assert (explanation.last_change, explanation.may_not_be_applied) == (None, False)


def test_why_denied_counts_change_at_the_same_moment() -> None:
    # Права сменили в ту же секунду, что и отказ: изменение учитывается и могло не примениться.
    denial = denied(at(1, 12))
    change = RightsChange(at(1, 12), OTHER)
    explanation = why_denied(denial, [change])
    assert (explanation.last_change, explanation.may_not_be_applied) == (change, True)
