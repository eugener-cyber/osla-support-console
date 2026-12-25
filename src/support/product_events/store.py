"""Сохранение событий продукта и очистка по сроку (ADR-0011)."""

from __future__ import annotations

import dataclasses
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Final
from uuid import UUID

from django.conf import settings
from django.db import transaction

from support.models import ProductEvent
from support.services.events import (
    Event,
    EventType,
    EventValidationError,
    parse_event,
)

# Типы, которые хранятся. entity_changed не хранится: он обновляет копию Core (ADR-0008).
PRODUCT_TYPES: Final = (
    EventType.USER_LOGIN,
    EventType.USER_LOGOUT,
    EventType.SCREEN_VIEWED,
    EventType.SCENARIO_STEP,
    EventType.PERMISSION_DENIED,
    EventType.ACTION_FAILED,
    EventType.CLIENT_ERROR,
)
# Часы отправителя могут спешить; событие дальше этого в будущем — ошибка отправителя.
MAX_CLOCK_SKEW: Final = timedelta(minutes=5)
CLEANUP_BATCH: Final = 5000
_COLUMNS: Final = frozenset(
    {"event_id", "occurred_at", "company_id", "user_id", "platform", "request_id"}
)


def _plain(value: object) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    return value


def _column(event: Event, name: str) -> Any:
    return _plain(getattr(event, name, None))


def store_event(event_type: str, data: dict[str, Any], *, now: datetime) -> bool:
    """Разобрать событие по контракту и сохранить; ``False`` — повтор, уже сохранено.

    Бросает :class:`EventValidationError`, если событие не по контракту: лишнее поле,
    неверный формат, время в будущем. Сообщение называет поле, но не его значение.
    """
    if event_type not in PRODUCT_TYPES:
        raise EventValidationError("type", "тип не хранится в SupDesk")
    event = parse_event(event_type, data)
    if event.occurred_at > now + MAX_CLOCK_SKEW:
        raise EventValidationError("occurred_at", "время события в будущем")
    fields = {f.name: _plain(getattr(event, f.name)) for f in dataclasses.fields(event)}
    with transaction.atomic():
        _, created = ProductEvent.objects.get_or_create(
            event_id=event.event_id,
            defaults={
                "type": event_type,
                "occurred_at": event.occurred_at,
                "company_id": _column(event, "company_id"),
                "user_id": _column(event, "user_id"),
                "platform": _column(event, "platform"),
                "request_id": _column(event, "request_id"),
                "data": {k: v for k, v in fields.items() if k not in _COLUMNS},
            },
        )
    return created


def retention_cutoff(now: datetime) -> datetime:
    return now - timedelta(days=settings.PRODUCT_EVENT_RETENTION_DAYS)


def delete_expired(now: datetime) -> int:
    """Удалить события старше срока хранения пачками; вернуть, сколько удалено."""
    cutoff, total = retention_cutoff(now), 0
    while True:
        batch = list(
            ProductEvent.objects.filter(occurred_at__lt=cutoff).values_list("pk", flat=True)[
                :CLEANUP_BATCH
            ]
        )
        if not batch:
            return total
        total += ProductEvent.objects.filter(pk__in=batch).delete()[0]
