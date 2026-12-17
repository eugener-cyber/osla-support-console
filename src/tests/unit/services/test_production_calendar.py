"""Тесты разбора производственного календаря CATALOG (support.services.production_calendar)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from uuid import uuid4

import pytest

from support.services.business_time import CalendarDay
from support.services.production_calendar import CatalogCalendar, pick_calendar, year_days

BASE = CatalogCalendar(
    id=uuid4(), year=2027, version=1, country_code="RU", region_code="", company_id=None,
    organization_id=None, is_active=True,
)  # fmt: skip


def test_pick_the_general_active_calendar_of_the_year_newest_version() -> None:
    newest = replace(BASE, id=uuid4(), version=3)
    others = [
        BASE,
        newest,
        replace(BASE, id=uuid4(), version=9, is_active=False),
        replace(BASE, id=uuid4(), version=9, year=2026),
        replace(BASE, id=uuid4(), version=9, region_code="77"),
        replace(BASE, id=uuid4(), version=9, country_code="BY"),
        replace(BASE, id=uuid4(), version=9, company_id=uuid4()),
        replace(BASE, id=uuid4(), version=9, organization_id=uuid4()),
    ]

    assert pick_calendar(others, 2027) == newest


def test_no_calendar_for_the_year() -> None:
    assert pick_calendar([BASE], 2028) is None


def test_plain_week_without_exceptions() -> None:
    days = year_days(2027, {})

    assert len(days) == 365 and len(year_days(2028, {})) == 366
    assert days[date(2027, 1, 4)] == CalendarDay(is_working=True)  # понедельник
    assert days[date(2027, 1, 2)] == CalendarDay(is_working=False)  # суббота


def test_exceptions_override_the_week() -> None:
    days = year_days(
        2027,
        {
            date(2027, 1, 4): 0,  # праздник в понедельник
            date(2027, 2, 20): 420,  # рабочая суббота, сокращённая
            date(2027, 2, 22): 420,  # предпраздничный понедельник
            date(2027, 3, 1): 600,  # длиннее обычного — не «отрицательно сокращён»
        },
    )

    assert days[date(2027, 1, 4)] == CalendarDay(is_working=False)
    assert days[date(2027, 2, 20)] == CalendarDay(is_working=True, shortened_minutes=60)
    assert days[date(2027, 2, 22)] == CalendarDay(is_working=True, shortened_minutes=60)
    assert days[date(2027, 3, 1)] == CalendarDay(is_working=True)


def test_exception_from_another_year_is_refused() -> None:
    with pytest.raises(ValueError, match="2026-12-31 не из 2027 года"):
        year_days(2027, {date(2026, 12, 31): 0})


def test_negative_minutes_are_refused() -> None:
    with pytest.raises(ValueError, match="отрицательное"):
        year_days(2027, {date(2027, 5, 3): -1})
