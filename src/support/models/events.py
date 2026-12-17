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


class ProductEvent(models.Model):
    """Событие продукта по контракту (ADR-0011): только поля контракта, без содержимого.

    ``data`` — поля события, кроме вынесенных в колонки. ``request_id`` — колонкой: по нему
    склеиваются отказ по правам, сбой действия и ошибка клиента об одном запросе.
    """

    event_id = models.UUIDField(primary_key=True)
    type = models.CharField(max_length=32)
    occurred_at = models.DateTimeField(db_index=True)
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
    company_id = models.UUIDField(null=True, blank=True)
    user_id = models.UUIDField(null=True, blank=True)
    platform = models.CharField(max_length=16, null=True, blank=True)
    request_id = models.UUIDField(null=True, blank=True, db_index=True)
    data = models.JSONField(default=dict)

    class Meta:
        verbose_name = "событие продукта"
        verbose_name_plural = "события продукта"
        indexes = [
            models.Index(
                fields=["company_id", "user_id", "occurred_at"], name="product_event_feed_idx"
            ),
            # Агрегат actions7d портфеля: шаги компаний за окно (ADR-0012).
            models.Index(
                fields=["company_id", "type", "occurred_at"], name="product_event_type_idx"
            ),
        ]
