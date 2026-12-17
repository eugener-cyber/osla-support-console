"""Где остановился пользователь и почему; «Почему отказано».

Работает над событиями одного пользователя из ``support.services.events``. Определения причин и
их порядок утверждены Архитектором 16.12.2026; каждая причина — отдельное правило, порядок —
кортеж ``RULES``, поэтому определение или порядок меняются без правки остального кода.

Незавершённый шаг сценария:

- последний ``scenario_step`` сценария со статусом ``started`` без ``completed`` того же шага;
- или последний ``completed`` шаг из ``handoff_steps``: ход передан другому участнику. Такой шаг
  закрывается, как только второй участник подействовал в ту же секунду, что и передача, или позже
  (данные ``handoffs``).
  Если данных о втором участнике нет, шаг считается открытым, но причина «ждёт» не ставится —
  проверка идёт дальше по правилам, вплоть до «не вернулся».

Если таких шагов несколько, берётся самый поздний. Учитываются события начиная с секунды начала
шага, доли секунды не важны (решение Архитектора 17.12.2026). Само событие шага в причины не
попадает: ни одно правило не отбирает ``scenario_step``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final
from uuid import UUID

from support.services.events import (
    ActionFailed,
    ClientError,
    PermissionDenied,
    Scenario,
    ScenarioStep,
    ScreenViewed,
    StepStatus,
    UserLogin,
    UserLogout,
)

# Права в Core применяются в течение 2 минут (кэш прав платформы), это не настройка службы.
PERMISSION_APPLY_DELAY: Final = timedelta(minutes=2)

type UserEvent = (
    UserLogin
    | UserLogout
    | ScreenViewed
    | ScenarioStep
    | PermissionDenied
    | ActionFailed
    | ClientError
)
type StepKey = tuple[Scenario, str]


class Reason(StrEnum):
    """Пять причин из ТЗ."""

    NO_PERMISSION = "no_permission"
    ATTEMPT_FAILED = "attempt_failed"
    WAITING = "waiting"
    SEARCHED = "searched"
    GONE = "gone"


@dataclass(frozen=True, slots=True)
class Counterpart:
    """Второй участник шага-передачи: кто он и когда последний раз действовал по объекту."""

    user_id: UUID
    last_action_at: datetime | None


@dataclass(frozen=True, slots=True)
class ProgressConfig:
    """Настройки распознавания причин (значения по умолчанию — из прототипа, утверждены)."""

    scenario_screens: Mapping[Scenario, frozenset[str]] = field(default_factory=dict)
    handoff_steps: frozenset[StepKey] = frozenset()
    search_views: int = 3
    wait: timedelta = timedelta(days=2)
    gone: timedelta = timedelta(days=5)

    def __post_init__(self) -> None:
        if isinstance(self.search_views, bool) or self.search_views <= 0:
            raise ValueError("search_views: ожидается целое число > 0")
        if self.wait <= timedelta() or self.gone <= timedelta():
            raise ValueError("wait, gone: ожидается положительная длительность")


@dataclass(frozen=True, slots=True)
class Progress:
    """Незавершённый шаг, причина остановки и события, по которым она определена."""

    scenario: Scenario
    step: str
    step_started_at: datetime
    last_completed_step: str | None
    reason: Reason | None
    event_ids: tuple[UUID, ...]
    counterpart_user_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class _Context:
    events: Sequence[UserEvent]
    after_start: Sequence[UserEvent]
    scenario: Scenario
    step: str
    step_event: ScenarioStep
    now: datetime
    config: ProgressConfig
    handoffs: Mapping[StepKey, Counterpart]


@dataclass(frozen=True, slots=True)
class _Match:
    reason: Reason
    event_ids: tuple[UUID, ...]
    counterpart_user_id: UUID | None = None


def _ids(events: Iterable[UserEvent]) -> tuple[UUID, ...]:
    return tuple(event.event_id for event in events)


def _no_permission(ctx: _Context) -> _Match | None:
    found = [e for e in ctx.after_start if isinstance(e, PermissionDenied)]
    return _Match(Reason.NO_PERMISSION, _ids(found)) if found else None


def _attempt_failed(ctx: _Context) -> _Match | None:
    found = [e for e in ctx.after_start if isinstance(e, (ActionFailed, ClientError))]
    return _Match(Reason.ATTEMPT_FAILED, _ids(found)) if found else None


def _waiting(ctx: _Context) -> _Match | None:
    key = (ctx.scenario, ctx.step)
    if key not in ctx.config.handoff_steps or key not in ctx.handoffs:
        return None
    # Шаг открыт, значит второй участник с секунды передачи не действовал (см. _handoff_still_open).
    counterpart = ctx.handoffs[key]
    if ctx.now - ctx.step_event.occurred_at < ctx.config.wait:
        return None
    return _Match(Reason.WAITING, _ids([ctx.step_event]), counterpart.user_id)


def _searched(ctx: _Context) -> _Match | None:
    screens = ctx.config.scenario_screens.get(ctx.scenario, frozenset())
    found = [e for e in ctx.after_start if isinstance(e, ScreenViewed) and e.screen in screens]
    if len(found) < ctx.config.search_views:
        return None
    return _Match(Reason.SEARCHED, _ids(found))


def _gone(ctx: _Context) -> _Match | None:
    last = ctx.events[-1]
    if ctx.now - last.occurred_at < ctx.config.gone:
        return None
    return _Match(Reason.GONE, _ids([last]))


# Порядок утверждён Архитектором 16.12.2026: права, ошибка, ожидание, поиск, ушёл.
RULES: Final[tuple[Callable[[_Context], _Match | None], ...]] = (
    _no_permission,
    _attempt_failed,
    _waiting,
    _searched,
    _gone,
)


def _second_start(moment: datetime) -> datetime:
    """Начало секунды: доли секунды не делят «ту же секунду» на до и после (решение 17.12.2026)."""
    return moment.replace(microsecond=0)


def _check_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name}: ожидается дата со временем и часовым поясом")


def _sorted_user_events(user_id: UUID, events: Iterable[UserEvent]) -> list[UserEvent]:
    result = sorted(events, key=lambda event: event.occurred_at)
    for event in result:
        if event.user_id != user_id:
            raise ValueError(f"событие {event.event_id} другого пользователя")
    return result


def _handoff_still_open(step: ScenarioStep, handoffs: Mapping[StepKey, Counterpart]) -> bool:
    counterpart = handoffs.get((step.scenario, step.step))
    if counterpart is None or counterpart.last_action_at is None:
        return True
    return counterpart.last_action_at < _second_start(step.occurred_at)


def _open_step(
    events: Sequence[UserEvent],
    handoff_steps: frozenset[StepKey],
    handoffs: Mapping[StepKey, Counterpart],
) -> tuple[ScenarioStep, str | None] | None:
    """Незавершённый шаг (самый поздний) и последний завершённый шаг его сценария."""
    last_by_scenario: dict[Scenario, ScenarioStep] = {}
    last_completed: dict[Scenario, str] = {}
    open_steps: dict[StepKey, ScenarioStep] = {}
    for event in events:
        if not isinstance(event, ScenarioStep):
            continue
        key = (event.scenario, event.step)
        last_by_scenario[event.scenario] = event
        if event.status is StepStatus.STARTED:
            open_steps[key] = event
        else:
            open_steps.pop(key, None)
            last_completed[event.scenario] = event.step
    candidates = list(open_steps.values())
    candidates.extend(
        step
        for step in last_by_scenario.values()
        if step.status is StepStatus.COMPLETED
        and (step.scenario, step.step) in handoff_steps
        and _handoff_still_open(step, handoffs)
    )
    if not candidates:
        return None
    chosen = max(candidates, key=lambda step: step.occurred_at)
    previous = last_completed.get(chosen.scenario)
    if chosen.status is StepStatus.COMPLETED:
        previous = chosen.step
    return chosen, previous


def user_progress(
    user_id: UUID,
    events: Iterable[UserEvent],
    now: datetime,
    config: ProgressConfig,
    handoffs: Mapping[StepKey, Counterpart] | None = None,
) -> Progress | None:
    """Незавершённый шаг пользователя и причина остановки; ``None`` — незавершённых шагов нет.

    ``handoffs`` — данные о втором участнике шагов-передач (собирает адаптер). Без них причина
    «ждёт другого участника» не выставляется.
    """
    _check_aware(now, "now")
    ordered = _sorted_user_events(user_id, events)
    known_handoffs = handoffs or {}
    found = _open_step(ordered, config.handoff_steps, known_handoffs)
    if found is None:
        return None
    step_event, last_completed = found
    second_start = _second_start(step_event.occurred_at)
    ctx = _Context(
        events=ordered,
        after_start=[e for e in ordered if e.occurred_at >= second_start],
        scenario=step_event.scenario,
        step=step_event.step,
        step_event=step_event,
        now=now,
        config=config,
        handoffs=known_handoffs,
    )
    match = next((m for rule in RULES if (m := rule(ctx)) is not None), None)
    return Progress(
        scenario=step_event.scenario,
        step=step_event.step,
        step_started_at=step_event.occurred_at,
        last_completed_step=last_completed,
        reason=match.reason if match else None,
        event_ids=match.event_ids if match else (),
        counterpart_user_id=match.counterpart_user_id if match else None,
    )


@dataclass(frozen=True, slots=True)
class RightsChange:
    """Изменение прав пользователя: когда и кем (``None`` — системное действие)."""

    changed_at: datetime
    actor_user_id: UUID | None


@dataclass(frozen=True, slots=True)
class DenialExplanation:
    """«Почему отказано»: какого права не хватило и когда права менялись в последний раз."""

    permission_alias: str
    operation: str
    action_name: str | None
    last_change: RightsChange | None
    may_not_be_applied: bool


def why_denied(
    denial: PermissionDenied, rights_changes: Iterable[RightsChange]
) -> DenialExplanation:
    """Объяснить отказ: последнее изменение прав до отказа и могло ли оно ещё не примениться."""
    before = [c for c in rights_changes if c.changed_at <= denial.occurred_at]
    last = max(before, key=lambda change: change.changed_at, default=None)
    recent = last is not None and denial.occurred_at - last.changed_at < PERMISSION_APPLY_DELAY
    return DenialExplanation(
        permission_alias=denial.permission_alias,
        operation=denial.operation.value,
        action_name=denial.action_name,
        last_change=last,
        may_not_be_applied=recent,
    )
