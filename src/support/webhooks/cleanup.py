"""Сокращение хранения принятых вебхуков (#81, ADR-0008).

SDK хранит каждое принятое событие с телом и заголовками 3 месяца. Консоли тело нужно только
до обработки: повторы отсекает ``ProcessedEvent``. Отклонённое событие держим недолго, чтобы
его можно было повторить после временного сбоя (``webhook_retry --errors``): его тело могло
нарушать контракт.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from asu_s_sdk.django.webhooks.enums import WebhookEventStatus
from asu_s_sdk.django.webhooks.models import WebhookEvent
from django.conf import settings
from django.db.models import Q

logger = logging.getLogger(__name__)

# Строка ещё не очищена, если заполнено хоть одно поле с содержимым запроса.
_NOT_TRIMMED = (
    ~Q(body={}) & Q(body__isnull=False)
    | ~Q(headers={}) & Q(headers__isnull=False)
    | Q(content__isnull=False)
    | Q(ip_address__isnull=False)
)


def trim_events(now: datetime) -> tuple[int, int]:
    """Очистить обработанные события и удалить отклонённые старше срока.

    Возвращает (очищено, удалено). Уже очищенные строки не перезаписываются, поэтому
    повторный запуск возвращает (0, 0).
    """
    trimmed = (
        WebhookEvent.objects.filter(status=WebhookEventStatus.COMPLETE)
        .filter(_NOT_TRIMMED)
        .update(body={}, headers={}, content=None, ip_address=None, updated_at=now)
    )
    cutoff = now - timedelta(days=settings.WEBHOOK_ERROR_RETENTION_DAYS)
    deleted = WebhookEvent.objects.filter(
        status=WebhookEventStatus.ERROR, created_at__lt=cutoff
    ).delete()[0]
    if trimmed or deleted:
        logger.info("Вебхуки: очищено обработанных %d, удалено отклонённых %d", trimmed, deleted)
    return trimmed, deleted
