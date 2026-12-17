"""Учёт обработанных событий: доставка SDK — «хотя бы один раз» (ADR-0008)."""

from __future__ import annotations

from django.db import models


class ProcessedEvent(models.Model):
    """``event_id`` события, уже обработанного консолью. Повтор с тем же ``event_id`` пропускается.

    Запись создаётся в одной транзакции с обработкой: если обработка упала, запись откатывается,
    и повтор события обработается заново.
    """

    event_id = models.UUIDField(primary_key=True)
    type = models.CharField(max_length=64)
    processed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "обработанное событие"
        verbose_name_plural = "обработанные события"
