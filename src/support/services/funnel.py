"""Воронка подключения компании и её сигнал в портфеле оператора.

Даты достижения этапов — вход модуля: как определять этапы «Пространство готово», «Первая
ценность», «Команда подключена», «Активирована» и «Регулярная работа», решает продукт, и
вычисляют их адаптеры (WP6a). Здесь — только позиция в воронке, порог «застрял», сигнал
и порядок портфеля.

Сигналы пилота по приоритету: ``FAILED`` и ``PERMISSION`` (есть пользователь с такой причиной,
см. ``user_progress``), ``STUCK`` (на этапе дольше порога), ``OK``. «Снижение активности» и «нет
данных» появятся, когда Архитектор утвердит их определения.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import IntEnum, StrEnum
from typing import Final

from support.services.business_time import (
    CalendarGapError,
    ProductionCalendar,
    WorkingDays,
    WorkingMinutes,
    WorkSchedule,
    deadline,
)

# Допуск на расхождение часов между сервисами: дата «из будущего» в его пределах равна now.
CLOCK_SKEW: Final = timedelta(minutes=5)


class Stage(IntEnum):
    """Этапы подключения по порядку ТЗ."""

    APPLICATION_SUBMITTED = 0
    ORGANIZATION_VERIFIED = 1
    SPACE_READY = 2
    ADMIN_LOGGED_IN = 3
    FIRST_VALUE = 4
    INVITES_SENT = 5
    TEAM_CONNECTED = 6
    ACTIVATED = 7
    REGULAR_WORK = 8


@dataclass(frozen=True, slots=True)
class CalendarDays:
    """Порог в календарных днях от входа на этап."""

    days: int

    def __post_init__(self) -> None:
        _check_positive(self.days)


@dataclass(frozen=True, slots=True)
class DaysSinceStage:
    """Порог в календарных днях от даты другого этапа («день 7 от Ready»)."""

    stage: Stage
    days: int

    def __post_init__(self) -> None:
        _check_positive(self.days)


def _check_positive(value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("days: ожидается целое число > 0")


type Threshold = WorkingMinutes | WorkingDays | CalendarDays | DaysSinceStage

# Значения прототипа от 14.12.2026, предварительные. В WP8 переносятся в настройки (Constance).
# У «Регулярной работы» порога нет: дальше переходить некуда.
DEFAULT_THRESHOLDS: Final[Mapping[Stage, Threshold]] = {
    Stage.APPLICATION_SUBMITTED: WorkingDays(2),
    Stage.ORGANIZATION_VERIFIED: WorkingMinutes(60),
    Stage.SPACE_READY: CalendarDays(1),
    Stage.ADMIN_LOGGED_IN: CalendarDays(1),
    Stage.FIRST_VALUE: CalendarDays(2),
    Stage.INVITES_SENT: CalendarDays(3),
    Stage.TEAM_CONNECTED: DaysSinceStage(Stage.SPACE_READY, 7),
    Stage.ACTIVATED: CalendarDays(14),
}


class Signal(StrEnum):
    """Сигнал компании. Порядок объявления — приоритет и порядок в портфеле."""

    FAILED = "failed"
    PERMISSION = "permission"
    STUCK = "stuck"
    OK = "ok"


_SIGNAL_RANK: Final = {signal: rank for rank, signal in enumerate(Signal)}
_URGENT: Final = frozenset({Signal.FAILED, Signal.PERMISSION, Signal.STUCK})


@dataclass(frozen=True, slots=True)
class Position:
    """Текущий этап компании и время на нём."""

    stage: Stage
    entered_at: datetime
    time_on_stage: timedelta


@dataclass(frozen=True, slots=True)
class StuckCheck:
    """Порог текущего этапа и признак «застрял».

    ``threshold is None`` — у этапа порога нет («Регулярная работа»). ``threshold`` задан, а
    ``due_at is None`` — порог не рассчитан: нет даты опорного этапа. Интерфейс показывает
    «порог не рассчитан», а не «в норме».
    """

    threshold: Threshold | None
    due_at: datetime | None
    is_stuck: bool


@dataclass(frozen=True, slots=True)
class CompanySignal:
    """Сигнал и обоснование для подсказки в интерфейсе.

    ``signal is None`` — у компании нет ни одной даты этапа и нет проблемных пользователей:
    оценить нечего, интерфейс показывает «нет данных», а не «в норме».
    """

    signal: Signal | None
    position: Position | None
    stuck: StuckCheck | None


@dataclass(frozen=True, slots=True)
class CompanyInputs:
    """Входы сигнала по одной компании."""

    stage_dates: Mapping[Stage, datetime]
    has_failed_user: bool
    has_permission_user: bool


def _check_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name}: ожидается дата со временем и часовым поясом")


def _normalized_dates(dates: Mapping[Stage, datetime], now: datetime) -> dict[Stage, datetime]:
    _check_aware(now, "now")
    result: dict[Stage, datetime] = {}
    for stage, reached_at in dates.items():
        _check_aware(reached_at, f"stage_dates[{stage.name}]")
        if reached_at > now + CLOCK_SKEW:
            raise ValueError(f"stage_dates[{stage.name}]: дата из будущего")
        result[stage] = min(reached_at, now)
    return result


def funnel_position(dates: Mapping[Stage, datetime], now: datetime) -> Position | None:
    """Текущий этап — самый поздний достигнутый (пропуск этапа допустим). ``None`` — дат нет."""
    normalized = _normalized_dates(dates, now)
    if not normalized:
        return None
    stage = max(normalized)
    entered_at = normalized[stage]
    return Position(stage=stage, entered_at=entered_at, time_on_stage=now - entered_at)


def _due_at(
    threshold: Threshold,
    position: Position,
    dates: Mapping[Stage, datetime],
    schedule: WorkSchedule,
    calendar: ProductionCalendar,
) -> datetime | None:
    if isinstance(threshold, (WorkingMinutes, WorkingDays)):
        return deadline(position.entered_at, threshold, schedule, calendar)
    if isinstance(threshold, CalendarDays):
        return position.entered_at + timedelta(days=threshold.days)
    anchor_at = dates.get(threshold.stage)
    return None if anchor_at is None else anchor_at + timedelta(days=threshold.days)


def stuck_check(
    dates: Mapping[Stage, datetime],
    now: datetime,
    thresholds: Mapping[Stage, Threshold],
    schedule: WorkSchedule,
    calendar: ProductionCalendar,
) -> StuckCheck | None:
    """Порог текущего этапа и признак «застрял» (строго позже срока). ``None`` — дат нет."""
    normalized = _normalized_dates(dates, now)
    position = funnel_position(normalized, now)
    if position is None:
        return None
    threshold = thresholds.get(position.stage)
    if threshold is None:
        return StuckCheck(threshold=None, due_at=None, is_stuck=False)
    due_at = _due_at(threshold, position, normalized, schedule, calendar)
    return StuckCheck(
        threshold=threshold, due_at=due_at, is_stuck=due_at is not None and now > due_at
    )


@dataclass(frozen=True, slots=True)
class StuckEpisode:
    """Компания застряла на этапе ``stage`` в момент ``stuck_at`` — когда наступил его срок."""

    stage: Stage
    stuck_at: datetime


def stuck_episodes(
    dates: Mapping[Stage, datetime],
    now: datetime,
    thresholds: Mapping[Stage, Threshold],
    schedule: WorkSchedule,
    calendar: ProductionCalendar,
) -> list[StuckEpisode]:
    """История застреваний по датам этапов, по порядку.

    Текущий этап в момент ``t`` — самый большой по номеру этап с датой не позже ``t``, как в
    ``funnel_position``: этап с поздней ручной отметкой, у которого уже есть этап выше, текущим
    не становится. Этап текущий с своей даты до даты первого этапа выше. Компания застряла,
    если его срок (``_due_at``, как в ``stuck_check``) наступил строго раньше перехода дальше
    или раньше ``now``. Срок не рассчитан (нет опорного этапа или дат календаря) — эпизода нет.
    Даты из будущего прижимаются к ``now``.
    """
    _check_aware(now, "now")
    for stage, reached_at in dates.items():
        _check_aware(reached_at, f"stage_dates[{stage.name}]")
    normalized = {stage: min(reached_at, now) for stage, reached_at in dates.items()}
    episodes = []
    for stage, entered_at in sorted(normalized.items(), key=lambda item: (item[1], item[0])):
        higher = [moment for other, moment in normalized.items() if other > stage]
        if any(moment <= entered_at for moment in higher):
            continue
        threshold = thresholds.get(stage)
        if threshold is None:
            continue
        position = Position(stage=stage, entered_at=entered_at, time_on_stage=now - entered_at)
        try:
            due_at = _due_at(threshold, position, normalized, schedule, calendar)
        except CalendarGapError:
            continue
        left_at = min(higher, default=now)
        if due_at is not None and due_at < left_at:
            episodes.append(StuckEpisode(stage=stage, stuck_at=due_at))
    return episodes


def company_signal(
    inputs: CompanyInputs,
    now: datetime,
    thresholds: Mapping[Stage, Threshold],
    schedule: WorkSchedule,
    calendar: ProductionCalendar,
) -> CompanySignal:
    """Сигнал компании по приоритету: FAILED, PERMISSION, STUCK, OK; ``None`` — нет данных."""
    position = funnel_position(inputs.stage_dates, now)
    stuck = stuck_check(inputs.stage_dates, now, thresholds, schedule, calendar)
    signal: Signal | None
    if inputs.has_failed_user:
        signal = Signal.FAILED
    elif inputs.has_permission_user:
        signal = Signal.PERMISSION
    elif stuck is None:
        signal = None
    elif stuck.is_stuck:
        signal = Signal.STUCK
    else:
        signal = Signal.OK
    return CompanySignal(signal=signal, position=position, stuck=stuck)


def portfolio_sort_key(
    signal: Signal | None, has_blocking_ticket: bool, time_on_stage: timedelta | None
) -> tuple[int, int, float]:
    """Ключ сортировки портфеля по возрастанию.

    Наверху на равных: «пытался и не смог», «нет прав», «застрял» и компании с открытым
    блокирующим обращением. Внутри группы — по приоритету сигнала (без сигнала — последними),
    затем дольше на этапе — выше.
    """
    group = 0 if signal in _URGENT or has_blocking_ticket else 1
    seconds = time_on_stage.total_seconds() if time_on_stage is not None else 0.0
    rank = len(_SIGNAL_RANK) if signal is None else _SIGNAL_RANK[signal]
    return (group, rank, -seconds)
