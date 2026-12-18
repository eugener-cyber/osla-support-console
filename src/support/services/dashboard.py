"""Правила показателей дашборда пилота (ADR-0013, решение Архитектора 18.12.2026).

Период — последние 30×24 ч до запроса, полуоткрытый: ``(since, now]``. Реакция на «застрял» —
контакт с клиентом не позже двух рабочих дней после момента застревания.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final
from uuid import UUID

from support.services.business_time import WorkingDays

PERIOD: Final = timedelta(days=30)
REACTION_WINDOW: Final = WorkingDays(2)


def _check_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name}: ожидается дата со временем и часовым поясом")


@dataclass(frozen=True, slots=True)
class Period:
    """Период показателей ``(since, now]``."""

    since: datetime
    now: datetime

    @classmethod
    def ending(cls, now: datetime) -> Period:
        _check_aware(now, "now")
        return cls(since=now - PERIOD, now=now)

    def __contains__(self, moment: datetime | None) -> bool:
        return moment is not None and self.since < moment <= self.now


def median(values: Sequence[int]) -> int | None:
    """Медиана целых минут; при чётном числе — среднее двух средних с округлением вниз."""
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) // 2


@dataclass(frozen=True, slots=True)
class AssignmentSpan:
    """Закрепление компании за оператором на ``[starts_at, ends_at)``; ``ends_at=None`` — бессрочно."""

    company_id: UUID
    operator_id: UUID
    starts_at: datetime
    ends_at: datetime | None


def owner_at(spans: Iterable[AssignmentSpan], company_id: UUID, moment: datetime) -> UUID | None:
    """Оператор, за которым компания закреплена в момент ``moment``; ``None`` — ни за кем."""
    for span in spans:
        if (
            span.company_id == company_id
            and span.starts_at <= moment
            and (span.ends_at is None or moment < span.ends_at)
        ):
            return span.operator_id
    return None


class Reaction(StrEnum):
    """Итог эпизода «застрял» для строки оператора."""

    REACTED = "reacted"
    MISSED = "missed"
    PENDING = "pending"


def reaction(
    stuck_at: datetime, window_end: datetime, contacts: Iterable[datetime], now: datetime
) -> Reaction:
    """Был ли контакт в окне ``[stuck_at, window_end]``.

    Контакт до застревания реакцией не считается. Окно ещё не закончилось и контакта не было —
    эпизод не учитывается ни в числителе, ни в знаменателе (``PENDING``).
    """
    if any(stuck_at <= moment <= window_end for moment in contacts):
        return Reaction.REACTED
    if window_end <= now:
        return Reaction.MISSED
    return Reaction.PENDING
