"""Даты этапов воронки по действиям пользователей компании (ADR-0012).

Чистая функция: входы — первые входы пользователей и завершённые шаги сценариев, выход —
даты достигнутых этапов 4, 5, 7, 8, 9. Этапы 1–2 отмечает руководитель, этап 3 — дата
создания компании в Core: здесь их нет.

Определения — решение Архитектора 17.12.2026:

- «Администратор вошёл» — первый вход любого пользователя компании.
- «Первая ценность» — первый завершённый шаг любого сценария.
- «Команда подключена» — хотя бы раз вошли ``team_users`` разных пользователей; дата — первый
  вход последнего из них.
- «Активирована» — в скользящем окне ``active_window`` шаги завершили ``active_users`` разных
  пользователей; дата — шаг, на котором их набралось столько.
- «Регулярная работа» — ``regular_weeks`` календарных недель МСК подряд, в каждой шаги
  завершили ``active_users`` разных пользователей. Неделя засчитывается в момент, когда в ней
  набралось столько пользователей; дата этапа — этот момент в последней неделе серии.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID
from zoneinfo import ZoneInfo

from support.services.funnel import Stage

MSK: Final = ZoneInfo("Europe/Moscow")


@dataclass(frozen=True, slots=True)
class FunnelRules:
    """Числа правил; значения задаёт настройка сервера ``FUNNEL_*``."""

    team_users: int = 3
    active_users: int = 3
    active_window: timedelta = timedelta(days=7)
    regular_weeks: int = 3

    def __post_init__(self) -> None:
        for name in ("team_users", "active_users", "regular_weeks"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name}: ожидается целое число > 0")
        if self.active_window <= timedelta(0):
            raise ValueError("active_window: ожидается положительный срок")


@dataclass(frozen=True, slots=True)
class CompletedStep:
    """Завершённый шаг сценария: кто и когда."""

    user_id: UUID
    occurred_at: datetime


def _check_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("ожидается дата со временем и часовым поясом")


def _activated_at(steps: list[CompletedStep], rules: FunnelRules) -> datetime | None:
    """Первый шаг, на котором в окне набралось ``active_users`` разных пользователей."""
    in_window: Counter[UUID] = Counter()
    start = 0
    for step in steps:
        in_window[step.user_id] += 1
        while steps[start].occurred_at <= step.occurred_at - rules.active_window:
            gone = steps[start].user_id
            in_window[gone] -= 1
            if not in_window[gone]:
                del in_window[gone]
            start += 1
        if len(in_window) >= rules.active_users:
            return step.occurred_at
    return None


def _week(moment: datetime) -> int:
    """Номер календарной недели МСК: недели с понедельника 00:00 МСК, подряд — соседние числа."""
    local = moment.astimezone(MSK)
    return (local.date() - timedelta(days=local.weekday())).toordinal() // 7


def _regular_at(steps: list[CompletedStep], rules: FunnelRules) -> datetime | None:
    """Момент, когда засчиталась последняя неделя первой серии ``regular_weeks`` недель."""
    users: dict[int, set[UUID]] = {}
    counted: dict[int, datetime] = {}
    for step in steps:
        week = _week(step.occurred_at)
        users.setdefault(week, set()).add(step.user_id)
        if week not in counted and len(users[week]) >= rules.active_users:
            counted[week] = step.occurred_at
    for week in sorted(counted):
        if all(week - back in counted for back in range(1, rules.regular_weeks)):
            return counted[week]
    return None


def stage_dates(
    first_logins: Iterable[datetime], steps: Iterable[CompletedStep], rules: FunnelRules
) -> dict[Stage, datetime]:
    """Даты достигнутых этапов 4, 5, 7, 8, 9; недостигнутых в словаре нет.

    ``first_logins`` — первый вход каждого пользователя компании, по одному на пользователя.
    """
    logins = sorted(first_logins)
    ordered = sorted(steps, key=lambda s: s.occurred_at)
    for moment in [*logins, *(s.occurred_at for s in ordered)]:
        _check_aware(moment)
    dates: dict[Stage, datetime] = {}
    if logins:
        dates[Stage.ADMIN_LOGGED_IN] = logins[0]
    if len(logins) >= rules.team_users:
        dates[Stage.TEAM_CONNECTED] = logins[rules.team_users - 1]
    if ordered:
        dates[Stage.FIRST_VALUE] = ordered[0].occurred_at
    activated = _activated_at(ordered, rules)
    if activated is not None:
        dates[Stage.ACTIVATED] = activated
    regular = _regular_at(ordered, rules)
    if regular is not None:
        dates[Stage.REGULAR_WORK] = regular
    return dates


def merged(
    stored: Mapping[Stage, datetime], computed: Mapping[Stage, datetime]
) -> dict[Stage, datetime]:
    """Новые и уточнённые даты: этап не отзывается, а дата может стать только раньше."""
    return {
        stage: moment
        for stage, moment in computed.items()
        if stage not in stored or moment < stored[stage]
    }
