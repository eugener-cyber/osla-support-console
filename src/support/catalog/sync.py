"""Обновление копии производственного календаря из CATALOG (ADR-0009)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

from django.db import transaction

from support.catalog.gateway import CatalogContractError, CatalogGateway
from support.models import CalendarDayCopy, CalendarYear
from support.services.production_calendar import pick_calendar, year_days

logger = logging.getLogger(__name__)

# С этой даты отсутствие календаря на следующий год — предупреждение: в конце декабря сроки
# обращений уходят в январь.
WARN_FROM_MONTH = 12


@dataclass
class CalendarSyncResult:
    """Какие годы скопированы и каких в CATALOG нет."""

    saved: list[int] = field(default_factory=list)
    missing: list[int] = field(default_factory=list)


def sync_calendar(today: date, gateway: CatalogGateway | None = None) -> CalendarSyncResult:
    """Скопировать текущий и следующий год. Год, которого нет в CATALOG, в копии не меняется."""
    gateway = gateway or CatalogGateway()
    calendars = gateway.calendars()
    result = CalendarSyncResult()
    for year in (today.year, today.year + 1):
        calendar = pick_calendar(calendars, year)
        if calendar is None:
            result.missing.append(year)
            continue
        try:
            days = year_days(year, gateway.exceptions(calendar))
        except ValueError as exc:
            raise CatalogContractError(f"calendar_exception: {exc}") from exc
        with transaction.atomic():
            CalendarDayCopy.objects.filter(day__year=year).delete()
            CalendarDayCopy.objects.bulk_create(
                CalendarDayCopy(
                    day=d, is_working=v.is_working, shortened_minutes=v.shortened_minutes
                )
                for d, v in days.items()
            )
            CalendarYear.objects.update_or_create(
                year=year, defaults={"calendar_id": calendar.id, "version": calendar.version}
            )
        result.saved.append(year)
    if today.year in result.missing:
        logger.error("В CATALOG нет производственного календаря на %s год", today.year)
    if today.year + 1 in result.missing and today.month >= WARN_FROM_MONTH:
        logger.warning("В CATALOG нет производственного календаря на %s год", today.year + 1)
    return result
