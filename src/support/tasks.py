"""Задачи Celery консоли."""

from __future__ import annotations

import logging

from celery import shared_task
from django.conf import settings
from django.core.management import call_command
from django.utils import timezone

from support.catalog.gateway import CatalogUnavailable
from support.catalog.sync import sync_calendar
from support.notifications.gateway import (
    NotificationsGateway,
    NotificationsRejected,
    NotificationsUnavailable,
)
from support.yandex.gateway import YandexContractError, YandexUnavailable
from support.yandex.sync import sync_yandex360

logger = logging.getLogger(__name__)


@shared_task  # type: ignore[untyped-decorator]  # у celery нет типов
def audit_anchor_task() -> int:
    """Проверить журнал, записать якорь в лог и поставить письма аудиторам (#55).

    Каждое письмо — своя задача со своим повтором: сбой одного адреса не повторяет строку в
    логе и письма, которые уже ушли. В брокер уходит номер адреса в настройке, не сам адрес.
    Возвращает, сколько писем поставлено.
    """
    from support.audit import verify_log
    from support.audit_anchor import anchor_message, log_anchor

    day = timezone.localdate(timezone=settings.SUPPORT_SCHEDULE.timezone)
    state = verify_log()
    log_anchor(state, day)
    if not settings.AUDIT_ANCHOR_EMAILS:
        logger.warning("Якорь журнала только в логах: AUDIT_ANCHOR_EMAILS не задан")
        return 0
    title, message = anchor_message(state, day)
    for index in range(len(settings.AUDIT_ANCHOR_EMAILS)):
        send_audit_anchor_email.delay(index, title, message)
    return len(settings.AUDIT_ANCHOR_EMAILS)


@shared_task(  # type: ignore[untyped-decorator]  # у celery нет типов
    autoretry_for=(NotificationsUnavailable,), max_retries=3, retry_backoff=60
)
def send_audit_anchor_email(index: int, title: str, message: str) -> None:
    """Письмо с якорем одному аудитору; временный сбой NOTIFICATIONS — повтор только его."""
    addresses = settings.AUDIT_ANCHOR_EMAILS
    if index >= len(addresses):
        logger.error("Якорь журнала: адреса №%d больше нет в AUDIT_ANCHOR_EMAILS", index)
        return
    try:
        NotificationsGateway().email(addresses[index], title, message)
    except NotificationsRejected as error:
        logger.error("NOTIFICATIONS отклонил письмо с якорем журнала (адрес №%d): %s", index, error)


@shared_task(  # type: ignore[untyped-decorator]  # у celery нет типов
    autoretry_for=(CatalogUnavailable,), max_retries=3, retry_backoff=600
)
def sync_calendar_task() -> dict[str, list[int]]:
    """Ежедневно копирует производственный календарь (расписание — CELERY_BEAT_SCHEDULE)."""
    result = sync_calendar(timezone.localdate(timezone=settings.SUPPORT_SCHEDULE.timezone))
    return {"saved": result.saved, "missing": result.missing}


@shared_task  # type: ignore[untyped-decorator]  # у celery нет типов
def sync_yandex360_task() -> None:
    """Сверка блокировок с Яндекс 360; сбой Яндекса — ошибка в журнал, никого не блокируем."""
    try:
        sync_yandex360()
    except (YandexUnavailable, YandexContractError) as exc:
        logger.error("Сверка с Яндекс 360 не выполнена: %s", exc)


@shared_task  # type: ignore[untyped-decorator]  # у celery нет типов
def clear_sessions_task() -> None:
    """Удалить просроченные сессии консоли."""
    call_command("clearsessions")


# Задачи уведомлений живут в своём модуле; импорт здесь — чтобы их нашёл autodiscover_tasks.
from support.notifications.tasks import (  # noqa: E402
    send_application_notice,
    send_email,
    send_in_app,
)

__all__ = [
    "clear_sessions_task",
    "send_application_notice",
    "send_email",
    "send_in_app",
    "sync_calendar_task",
    "sync_yandex360_task",
]


@shared_task  # type: ignore[untyped-decorator]  # у celery нет типов
def delete_expired_events_task() -> int:
    """Удалить события продукта старше срока хранения (ADR-0011)."""
    from support.product_events.store import delete_expired

    return delete_expired(timezone.now())


@shared_task  # type: ignore[untyped-decorator]  # у celery нет типов
def trim_webhook_events_task() -> tuple[int, int]:
    """Очистить тела обработанных вебхуков и удалить отклонённые старше срока (#81)."""
    from support.webhooks.cleanup import trim_events

    return trim_events(timezone.now())


@shared_task  # type: ignore[untyped-decorator]  # у celery нет типов
def update_company_stages_task() -> int | None:
    """Пересчитать даты этапов компаний с новыми событиями (ADR-0012)."""
    from support.deals import advance_activated_deals
    from support.funnel.stages import update_stages
    from support.models import ModuleKey
    from support.modules import module_enabled

    updated = update_stages()
    # После фиксации пересчёта, своими транзакциями: сделки связанных компаний (#211).
    if module_enabled(ModuleKey.CRM):
        advance_activated_deals()
    return updated


@shared_task  # type: ignore[untyped-decorator]  # у celery нет типов
def delete_expired_applications_task() -> dict[str, int]:
    """Удалить закрытые заявки старше срока хранения (ADR-0015)."""
    from support.applications import delete_expired_applications

    return delete_expired_applications(timezone.now())


@shared_task  # type: ignore[untyped-decorator]  # у celery нет типов
def anonymize_expired_deals_task() -> int:
    """Стереть контакты сделок с отказом старше срока хранения (ADR-0018)."""
    from support.deals import anonymize_expired

    return anonymize_expired(timezone.now())


@shared_task  # type: ignore[untyped-decorator]  # у celery нет типов
def remind_deal_tasks_task() -> int:
    """Напоминания о задачах по сделкам: за день до срока и в день срока (#193).

    Модуль выключен — ничего не отмечаем: после включения напоминания пойдут с ближайшего утра.
    """
    from support.deals import due_reminders
    from support.models import ModuleKey
    from support.modules import module_enabled
    from support.notifications.tasks import send_deal_task_reminder

    if not module_enabled(ModuleKey.CRM):
        return 0
    now = timezone.now()
    found = due_reminders(timezone.localdate(now, settings.SUPPORT_SCHEDULE.timezone), now)
    for task_id, kind in found:
        send_deal_task_reminder.delay(str(task_id), kind)
    return len(found)
