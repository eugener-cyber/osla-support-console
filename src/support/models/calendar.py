"""Копия производственного календаря CATALOG (WP8, ADR-0009).

Срок первого ответа считается по этой копии, а не запросом в CATALOG: создание обращения и
очередь не зависят от его доступности. Копию обновляет ежедневная задача ``sync_calendar``.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q


class CalendarYear(models.Model):
    """Год, дни которого скопированы, и из какого календаря CATALOG."""

    year = models.PositiveSmallIntegerField("Год", primary_key=True)
    calendar_id = models.UUIDField("Календарь CATALOG")
    version = models.PositiveIntegerField("Версия календаря")
    synced_at = models.DateTimeField("Сверено", auto_now=True)

    class Meta:
        verbose_name = "Год производственного календаря"
        verbose_name_plural = "Годы производственного календаря"

    def __str__(self) -> str:
        return f"{self.year} (версия {self.version})"


class CalendarDayCopy(models.Model):
    """День производственного календаря: рабочий ли и на сколько минут сокращён."""

    day = models.DateField("Дата", primary_key=True)
    is_working = models.BooleanField("Рабочий")
    shortened_minutes = models.PositiveSmallIntegerField("Сокращён на, минут", default=0)

    class Meta:
        verbose_name = "День производственного календаря"
        verbose_name_plural = "Дни производственного календаря"
        constraints = [
            models.CheckConstraint(
                condition=Q(is_working=True) | Q(shortened_minutes=0),
                name="calendar_day_off_not_shortened",
            ),
        ]

    def __str__(self) -> str:
        return self.day.isoformat()
