"""Дни производственного календаря из данных ASU-S-CATALOG (WP8, ADR-0009).

CATALOG хранит календарь как исключения (``calendar_exception``: дата и число рабочих минут) к
режиму работы. Консоль берёт пятидневную неделю по 8 часов — обычный режим по ТК РФ: день без
исключения — рабочий с понедельника по пятницу. Исключение с 0 минут — выходной или праздник;
меньше 480 — сокращённый день; суббота или воскресенье с минутами — рабочий выходной.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Final
from uuid import UUID

from support.services.business_time import CalendarDay

NORMAL_DAY_MINUTES: Final = 480
COUNTRY: Final = "RU"


@dataclass(frozen=True, slots=True)
class CatalogCalendar:
    """Производственный календарь CATALOG: только то, что нужно для выбора."""

    id: UUID
    year: int
    version: int
    country_code: str
    region_code: str
    company_id: UUID | None
    organization_id: UUID | None
    is_active: bool


def pick_calendar(candidates: Iterable[CatalogCalendar], year: int) -> CatalogCalendar | None:
    """Общий российский календарь на год: действующий, без региона, компании и организации,
    старшая версия."""
    suitable = [
        c
        for c in candidates
        if c.year == year
        and c.is_active
        and c.country_code == COUNTRY
        and not c.region_code
        and c.company_id is None
        and c.organization_id is None
    ]
    return max(suitable, key=lambda c: c.version, default=None)


def year_days(year: int, exceptions: Mapping[date, int]) -> dict[date, CalendarDay]:
    """Все дни года: пятидневка по 8 часов с поправкой на исключения календаря."""
    foreign = [d for d in exceptions if d.year != year]
    if foreign:
        raise ValueError(f"исключение {min(foreign).isoformat()} не из {year} года")
    days: dict[date, CalendarDay] = {}
    day = date(year, 1, 1)
    while day.year == year:
        minutes = exceptions.get(day, NORMAL_DAY_MINUTES if day.weekday() < 5 else 0)
        if minutes < 0:
            raise ValueError(f"{day.isoformat()}: отрицательное число рабочих минут")
        days[day] = CalendarDay(
            is_working=minutes > 0,
            shortened_minutes=max(0, NORMAL_DAY_MINUTES - minutes) if minutes > 0 else 0,
        )
        day += timedelta(days=1)
    return days
