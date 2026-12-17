"""Обработчики событий ASU, зарегистрированные в реестре вебхуков SDK (ADR-0008).

SDK вызывает ``handle()`` в задаче Celery; исключение переводит ``WebhookEvent`` в статус
ERROR, и событие можно обработать повторно командой ``webhook_retry``.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from asu_s_sdk.django.webhooks.services.handlers.abstract import AbstractWebhookEventHandler
from asu_s_sdk.django.webhooks.services.registry import register_webhook_event_handler
from django.db import transaction
from django.utils import timezone

from support.core.gateway import CoreGateway
from support.core.sync import CoreModel, refresh, refresh_company
from support.models import ProcessedEvent
from support.product_events.store import PRODUCT_TYPES, store_event
from support.services.events import EntityChanged, EventType, EventValidationError, parse_event

logger = logging.getLogger(__name__)

# Обработчик держит транзакцию на время запроса в Core: таймаут короче штатных 30 с SDK.
CORE_TIMEOUT_SECONDS = 10


def _gateway() -> CoreGateway:
    return CoreGateway(timeout=CORE_TIMEOUT_SECONDS)


@register_webhook_event_handler(EventType.ENTITY_CHANGED.value)
class EntityChangedHandler(AbstractWebhookEventHandler):  # type: ignore[misc]
    """``entity_changed`` из Core: перечитать объект; повтор ``event_id`` — пропустить."""

    data: dict[str, Any]

    def handle(self) -> None:
        event = parse_event(EventType.ENTITY_CHANGED, self.data)
        assert isinstance(event, EntityChanged)
        with transaction.atomic():
            _, first = ProcessedEvent.objects.get_or_create(
                event_id=event.event_id, defaults={"type": EventType.ENTITY_CHANGED}
            )
            if first:
                refresh(
                    CoreModel(event.model.value),
                    event.object_id,
                    user_id=event.user_id,
                    gateway=_gateway(),
                )


class WebhookPayloadError(ValueError):
    """Тело вебхука не то, что ожидает обработчик."""


@register_webhook_event_handler("WEBHOOK_SUBSCRIPTION")
class SubscriptionHandler(AbstractWebhookEventHandler):  # type: ignore[misc]
    """Штатная подписка SDK (``WebhookSubscriptionMixin``): ``{source, app, model, data}``.

    Вида операции и своего id у такого события нет: компания перечитывается из Core целиком,
    поэтому повтор безвреден. Других моделей Core по подписке консоли не шлёт.
    """

    data: dict[str, Any]

    def handle(self) -> None:
        source, model = self.data.get("source"), self.data.get("model")
        if (source, model) != ("CORE", "company"):
            raise WebhookPayloadError(f"Подписка на {source}.{model} не поддерживается")
        record = self.data.get("data")
        if not isinstance(record, dict) or not isinstance(record.get("id"), str):
            raise WebhookPayloadError("data.id: ожидался id компании")
        try:
            company_id = UUID(record["id"])
        except ValueError:
            raise WebhookPayloadError("data.id: ожидался UUID") from None
        refresh_company(company_id, _gateway())


@register_webhook_event_handler(tuple(t.value for t in PRODUCT_TYPES))
class ProductEventHandler(AbstractWebhookEventHandler):  # type: ignore[misc]
    """Событие продукта: разобрать по контракту и сохранить (ADR-0011).

    Событие не по контракту — исключение: SDK ставит ему ERROR с причиной (поле, без
    значения), консоль пишет предупреждение в журнал приложения. В базу не попадает ничего.
    """

    type_name: str
    data: dict[str, Any]

    def handle(self) -> None:
        try:
            store_event(self.type_name, self.data, now=timezone.now())
        except EventValidationError as error:
            logger.warning("Событие %s отклонено: %s", self.type_name, error)
            raise
