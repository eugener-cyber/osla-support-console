"""Задачи отправки уведомлений (ADR-0010).

Каждый канал — своя задача со своим повтором: повтор письма не шлёт ещё раз уже доставленное
уведомление в приложении. Повторяются только временные сбои (сеть, 408, 429, 5xx); постоянный
отказ NOTIFICATIONS (прочие 4xx, например недействительный адрес) пишется в журнал приложения
без повтора.

В задачу передаются только вид и идентификатор: текст и адрес читаются из базы при отправке,
персональные данные не лежат в брокере. Задачи ставятся через ``transaction.on_commit``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Final
from uuid import UUID

from celery import shared_task
from django.db import transaction

from support.models import ContactEntry, TicketMessage
from support.notifications.gateway import (
    NotificationsGateway,
    NotificationsRejected,
    NotificationsUnavailable,
)

logger = logging.getLogger(__name__)

MAX_RETRIES: Final = 3
RETRY: Final = {
    "autoretry_for": (NotificationsUnavailable,),
    "max_retries": MAX_RETRIES,
    "retry_backoff": 60,
}
REPLY_HINT: Final = "\n\nОтветить можно, создав обращение в поддержку в приложении OSLA."


class Kind(StrEnum):
    """Что уведомляем: ответ оператора в обращении или контакт по инициативе оператора."""

    REPLY = "reply"
    CONTACT = "contact"


@dataclass(frozen=True, slots=True)
class Notice:
    recipient_id: UUID
    email: str
    title: str
    text: str
    data: dict[str, str]


def _notice(kind: Kind, object_id: str) -> Notice:
    if kind is Kind.REPLY:
        message = TicketMessage.objects.select_related("ticket__author").get(id=object_id)
        ticket = message.ticket
        return Notice(
            ticket.author_id,
            ticket.author.email,
            f"Ответ поддержки OSLA по обращению №{ticket.number}",
            message.text,
            {"ticket_id": str(ticket.id)},
        )
    entry = ContactEntry.objects.select_related("recipient").get(id=object_id)
    recipient = entry.recipient
    assert recipient is not None  # ограничение базы: у сообщения адресат есть всегда
    return Notice(
        recipient.id,
        recipient.email,
        "Сообщение от поддержки OSLA",
        entry.text + REPLY_HINT,
        {"contact_id": str(entry.id)},
    )


def _rejected(channel: str, kind: Kind, object_id: str, error: NotificationsRejected) -> None:
    logger.error("NOTIFICATIONS отклонил %s (%s %s): %s", channel, kind, object_id, error)


@shared_task(**RETRY)  # type: ignore[untyped-decorator]  # у celery нет типов
def send_in_app(kind: str, object_id: str) -> None:
    """Уведомление в приложении OSLA."""
    notice = _notice(Kind(kind), object_id)
    try:
        NotificationsGateway().in_app(notice.recipient_id, notice.title, notice.text, notice.data)
    except NotificationsRejected as error:
        _rejected("уведомление", Kind(kind), object_id, error)


@shared_task(**RETRY)  # type: ignore[untyped-decorator]  # у celery нет типов
def send_email(kind: str, object_id: str) -> None:
    """Письмо на почту пользователя из копии Core."""
    notice = _notice(Kind(kind), object_id)
    try:
        NotificationsGateway().email(notice.email, notice.title, notice.text)
    except NotificationsRejected as error:
        _rejected("письмо", Kind(kind), object_id, error)


def notify_after_commit(kind: Kind, object_id: UUID) -> None:
    """После фиксации транзакции поставить отправку по обоим каналам."""

    def enqueue() -> None:
        send_in_app.delay(kind.value, str(object_id))
        send_email.delay(kind.value, str(object_id))

    transaction.on_commit(enqueue)
