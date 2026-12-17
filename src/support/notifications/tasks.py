"""Задачи отправки уведомлений. В задачу передаются только идентификаторы (замечание к 8e):
текст и адрес читаются из базы в момент отправки, в брокер персональные данные не попадают.

Отправка ставится через ``transaction.on_commit``: откат ответа — нет уведомления. Неудача
отправки ответ не откатывает; повтор — не больше трёх раз.
"""

from __future__ import annotations

from typing import Final
from uuid import UUID

from celery import shared_task
from django.db import transaction

from support.models import ContactEntry, TicketMessage
from support.notifications.gateway import NotificationsGateway, NotificationsUnavailable

MAX_RETRIES: Final = 3
RETRY: Final = {
    "autoretry_for": (NotificationsUnavailable,),
    "max_retries": MAX_RETRIES,
    "retry_backoff": 60,
}


def _send(recipient_id: UUID, email: str, title: str, text: str, data: dict[str, str]) -> None:
    gateway = NotificationsGateway()
    gateway.in_app(recipient_id, title, text, data)
    gateway.email(email, title, text)


@shared_task(**RETRY)  # type: ignore[untyped-decorator]  # у celery нет типов
def notify_ticket_reply(message_id: str) -> None:
    """Пользователь получает ответ оператора: в приложении и письмом."""
    message = TicketMessage.objects.select_related("ticket__author").get(id=message_id)
    ticket = message.ticket
    _send(
        ticket.author_id,
        ticket.author.email,
        f"Ответ поддержки OSLA по обращению №{ticket.number}",
        message.text,
        {"ticket_id": str(ticket.id)},
    )


@shared_task(**RETRY)  # type: ignore[untyped-decorator]  # у celery нет типов
def notify_contact(entry_id: str) -> None:
    """Сообщение оператора по его инициативе; ответить пользователь может через обращение."""
    entry = ContactEntry.objects.select_related("recipient").get(id=entry_id)
    recipient = entry.recipient
    assert recipient is not None  # ограничение базы: у сообщения адресат есть всегда
    _send(
        recipient.id,
        recipient.email,
        "Сообщение от поддержки OSLA",
        entry.text + "\n\nОтветить можно, создав обращение в поддержку в приложении OSLA.",
        {"contact_id": str(entry.id)},
    )


def after_commit(task: object, object_id: UUID) -> None:
    """Поставить задачу отправки после фиксации текущей транзакции."""
    transaction.on_commit(lambda: task.delay(str(object_id)))  # type: ignore[attr-defined]
