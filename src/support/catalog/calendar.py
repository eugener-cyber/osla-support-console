"""Календарь для расчёта сроков по копии в базе консоли (ADR-0009)."""

from __future__ import annotations

from datetime import date

from support.models import CalendarDayCopy, CalendarYear
from support.services.business_time import CalendarDay


class StoredCalendar:
    """``ProductionCalendar`` по копии: год читается целиком при первом обращении к нему.

    Год, которого нет в копии, — ``None`` для каждого его дня: расчёт срока остановится с
    ``CalendarGapError``, а не посчитает праздники рабочими днями.
    """

    def __init__(self) -> None:
        self._years: dict[int, dict[date, CalendarDay] | None] = {}

    def _load(self, year: int) -> dict[date, CalendarDay] | None:
        if not CalendarYear.objects.filter(year=year).exists():
            return None
        rows = CalendarDayCopy.objects.filter(day__year=year)
        return {r.day: CalendarDay(r.is_working, r.shortened_minutes) for r in rows}

    def day(self, value: date) -> CalendarDay | None:
        if value.year not in self._years:
            self._years[value.year] = self._load(value.year)
        days = self._years[value.year]
        return None if days is None else days.get(value)
