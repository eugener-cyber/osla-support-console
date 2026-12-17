"""Задачи Celery консоли."""

from __future__ import annotations

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from support.catalog.gateway import CatalogUnavailable
from support.catalog.sync import sync_calendar


@shared_task(  # type: ignore[untyped-decorator]  # у celery нет типов
    autoretry_for=(CatalogUnavailable,), max_retries=3, retry_backoff=600
)
def sync_calendar_task() -> dict[str, list[int]]:
    """Ежедневно копирует производственный календарь (расписание — CELERY_BEAT_SCHEDULE)."""
    result = sync_calendar(timezone.localdate(timezone=settings.SUPPORT_SCHEDULE.timezone))
    return {"saved": result.saved, "missing": result.missing}


# Задачи уведомлений живут в своём модуле; импорт здесь — чтобы их нашёл autodiscover_tasks.
from support.notifications.tasks import notify_contact, notify_ticket_reply  # noqa: E402

__all__ = ["notify_contact", "notify_ticket_reply", "sync_calendar_task"]
