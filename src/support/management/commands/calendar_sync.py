"""Скопировать производственный календарь из CATALOG сейчас (обычно это делает задача beat)."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from support.catalog.sync import sync_calendar


class Command(BaseCommand):
    help = "Скопировать производственный календарь CATALOG на текущий и следующий год"

    def handle(self, *args: Any, **options: Any) -> None:
        result = sync_calendar(timezone.localdate(timezone=settings.SUPPORT_SCHEDULE.timezone))
        saved = ", ".join(map(str, result.saved)) or "нет"
        missing = ", ".join(map(str, result.missing)) or "нет"
        self.stdout.write(f"Скопированы годы: {saved}. Нет в CATALOG: {missing}")
