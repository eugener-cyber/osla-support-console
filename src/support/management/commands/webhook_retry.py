"""Повторно обработать события вебхуков в статусе ERROR (ADR-0008).

Админки Django в консоли нет: это лишняя точка входа мимо Яндекс ID. Поэтому повтор, который SDK
предлагает делать из admin, выполняет эта команда; каждый повтор пишется в журнал доступа.
"""

from __future__ import annotations

from typing import Any

from asu_s_sdk.django.webhooks.enums import WebhookEventStatus
from asu_s_sdk.django.webhooks.models import WebhookEvent
from asu_s_sdk.django.webhooks.tasks import handle_asu_webhook_task
from django.core.management.base import BaseCommand, CommandError, CommandParser

from support.audit import SYSTEM, acting_as, record
from support.models import AuditAction


class Command(BaseCommand):
    help = "Повторно обрабатывает события вебхуков с ошибкой: одно (--id) или все (--errors)."

    def add_arguments(self, parser: CommandParser) -> None:
        target = parser.add_mutually_exclusive_group(required=True)
        target.add_argument("--id", help="id события WebhookEvent")
        target.add_argument("--errors", action="store_true", help="все события в статусе ERROR")

    def handle(self, *args: Any, **options: Any) -> None:
        errors = WebhookEvent.objects.filter(status=WebhookEventStatus.ERROR)
        if options["id"]:
            errors = errors.filter(id=options["id"])
            if not errors.exists():
                raise CommandError(f"Событие {options['id']} не найдено или не в статусе ERROR")
        results: dict[str, int] = {}
        for event in errors.order_by("created_at"):
            with acting_as(SYSTEM):
                record(
                    AuditAction.EVENT_RETRIED,
                    object_type="webhooks.webhookevent",
                    object_id=str(event.id),
                    details={"type": str((event.body or {}).get("type", ""))},
                )
            handle_asu_webhook_task(str(event.id))  # синхронно: итог виден сразу
            event.refresh_from_db()
            results[event.status] = results.get(event.status, 0) + 1
        done, failed = results.get(WebhookEventStatus.COMPLETE, 0), results.get(
            WebhookEventStatus.ERROR, 0
        )
        self.stdout.write(f"Обработано повторно: успешно {done}, снова с ошибкой {failed}")
