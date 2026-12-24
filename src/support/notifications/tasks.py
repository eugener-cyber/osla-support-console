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
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from support.models import (
    Application,
    ContactEntry,
    DealTask,
    Escalation,
    ModuleKey,
    StaffMember,
    TicketMessage,
)
from support.modules import module_enabled
from support.notifications.gateway import (
    NotificationsGateway,
    NotificationsRejected,
    NotificationsUnavailable,
)
from support.services.applications import OPEN_STATUSES
from support.services.deals import FINAL_STAGES
from support.services.visibility import StaffRole

logger = logging.getLogger(__name__)

MAX_RETRIES: Final = 3
RETRY: Final = {
    "autoretry_for": (NotificationsUnavailable,),
    "max_retries": MAX_RETRIES,
    "retry_backoff": 60,
}
REPLY_HINT: Final = "\n\nОтветить можно, создав обращение в поддержку в приложении OSLA."


class Kind(StrEnum):
    """Что уведомляем: ответ оператора, контакт по инициативе оператора или объединение
    обращений клиента (#277: идентификатор — системное сообщение в основном обращении)."""

    REPLY = "reply"
    CONTACT = "contact"
    MERGE = "merge"


@dataclass(frozen=True, slots=True)
class Notice:
    recipient_id: UUID
    email: str
    title: str
    text: str
    data: dict[str, str]


def _notice(kind: Kind, object_id: str) -> Notice:
    if kind is Kind.MERGE:
        message = TicketMessage.objects.select_related("ticket__author").get(id=object_id)
        ticket = message.ticket
        return Notice(
            ticket.author_id,
            ticket.author.email,
            f"Ваши обращения объединены в №{ticket.number}",
            f"{message.text}\n\nОтветить можно в обращении №{ticket.number} в приложении OSLA.",
            {"ticket_id": str(ticket.id)},
        )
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


# --- Письмо аккаунт-менеджеру о назначенной заявке (ADR-0015, #111) ---

CHANNELS: Final = {"site": "сайт", "phone": "звонок", "email": "письмо", "other": "другое"}


def application_notice(app: Application, console_url: str) -> tuple[str, str]:
    """Тема и текст письма АМ: номер, канал, срок первого контакта, ссылка.

    Организации, ИНН и контактов нет: название ИП и ИНН — тоже персональные данные, а почта
    сотрудника — внешний канал.
    """
    if app.first_contact_due_at is None:
        due = "срок первого контакта не рассчитан (нет производственного календаря)"
    else:
        local = timezone.localtime(app.first_contact_due_at, settings.SUPPORT_SCHEDULE.timezone)
        due = f"первый контакт — до {local:%d.%m.%Y %H:%M} МСК"
    lines = [
        f"Вам назначена заявка №{app.number} (канал: {CHANNELS.get(app.source, app.source)}).",
        due[0].upper() + due[1:] + ".",
    ]
    if console_url:
        lines.append(f"Открыть: {console_url}/applications/{app.id}")
    return f"Заявка №{app.number} в консоли OSLA", "\n".join(lines)


@shared_task(**RETRY)  # type: ignore[untyped-decorator]  # у celery нет типов
def send_application_notice(application_id: str, staff_id: str) -> None:
    """Письмо ответственному АМ на его адрес в домене организации (``yandex_login``).

    Выключатель ``APPLICATION_EMAIL_ENABLED`` читается при отправке: выключенный не шлёт и уже
    поставленные письма. Не шлём, если заявку закрыли или переназначили или сотрудника
    заблокировали, пока письмо ждало очереди. В лог — только номер заявки, id сотрудника и класс ошибки: текст ответа
    NOTIFICATIONS может содержать адрес.
    """
    if not settings.APPLICATION_EMAIL_ENABLED:
        return
    app = Application.objects.filter(pk=application_id).first()
    if app is None or str(app.assignee_id) != staff_id or app.status not in OPEN_STATUSES:
        return
    staff = StaffMember.objects.get(pk=staff_id)
    if staff.is_blocked:
        return
    title, text = application_notice(app, settings.CONSOLE_PUBLIC_URL)
    try:
        NotificationsGateway().email(staff.yandex_login, title, text)
    except NotificationsRejected as error:
        logger.error(
            "NOTIFICATIONS отклонил письмо о заявке №%s сотруднику %s: %s",
            app.number,
            staff_id,
            type(error).__name__,
        )


def notify_assignee_after_commit(application_id: UUID, staff_id: UUID) -> None:
    """После фиксации транзакции поставить письмо ответственному (откат — письма нет)."""
    transaction.on_commit(lambda: send_application_notice.delay(str(application_id), str(staff_id)))


def deal_task_notice(task: DealTask, kind: str, console_url: str) -> tuple[str, str]:
    """Тема и текст напоминания: только номер сделки, срок и ссылка.

    Ни названия, ни ИНН, ни контакта, ни текста задачи: почта сотрудника — внешний канал,
    а в тексте задачи может быть что угодно (#193, по правилу писем о заявках).
    """
    when = "завтра" if kind == "before" else "сегодня"
    lines = [f"Срок задачи по сделке D-{task.deal.number} — {when}, {task.due_date:%d.%m.%Y}."]
    if console_url:
        lines.append(f"Открыть: {console_url}/sales/deals/{task.deal_id}")
    return f"Задача по сделке D-{task.deal.number}: срок {when}", "\n".join(lines)


@shared_task(**RETRY)  # type: ignore[untyped-decorator]  # у celery нет типов
def send_deal_task_reminder(task_id: str, kind: str) -> None:
    """Напоминание ответственному по сделке на его адрес в домене организации.

    Не шлём, если напоминания выключены, модуль CRM выключен, задачу выполнили, сделку
    закрыли, ответственного заблокировали или он ушёл из продаж, пока письмо ждало очереди. В лог — только номер
    сделки, id сотрудника и класс ошибки.
    """
    if not settings.DEAL_REMINDER_EMAIL_ENABLED or not module_enabled(ModuleKey.CRM):
        return
    task = DealTask.objects.select_related("deal__owner").filter(pk=task_id).first()
    if task is None or task.done_at is not None or task.deal.stage in FINAL_STAGES:
        return
    owner = task.deal.owner
    # Ответственный мог уйти из продаж: письмо — только действующему sales или lead.
    if owner.is_blocked or owner.role not in (StaffRole.SALES, StaffRole.LEAD):
        return
    title, text = deal_task_notice(task, kind, settings.CONSOLE_PUBLIC_URL)
    try:
        NotificationsGateway().email(owner.yandex_login, title, text)
    except NotificationsRejected as error:
        logger.error(
            "NOTIFICATIONS отклонил напоминание по сделке D-%s сотруднику %s: %s",
            task.deal.number,
            owner.pk,
            type(error).__name__,
        )


def escalation_notice(escalation: Escalation, console_url: str) -> tuple[str, str]:
    """Тема и текст письма инженеру: срок и ссылка, без названия компании и данных клиента."""
    local = timezone.localtime(escalation.due_at, settings.SUPPORT_SCHEDULE.timezone)
    lines = [f"Вам эскалирована компания в консоли OSLA, срок — до {local:%d.%m.%Y %H:%M} МСК."]
    if console_url:
        lines.append(f"Открыть: {console_url}/companies/{escalation.company_id}")
    return "Эскалация в консоли OSLA", "\n".join(lines)


@shared_task(**RETRY)  # type: ignore[untyped-decorator]  # у celery нет типов
def send_escalation_notice(escalation_id: str) -> None:
    """Письмо инженеру L3 об эскалации на него (#210).

    Не шлём, если письма выключены, эскалацию закрыли или инженера заблокировали или сменили
    ему роль, пока письмо ждало очереди. В лог — id эскалации, id сотрудника и класс ошибки.
    """
    if not settings.ESCALATION_EMAIL_ENABLED:
        return
    escalation = Escalation.objects.select_related("engineer").filter(pk=escalation_id).first()
    if escalation is None or escalation.closed_at is not None:
        return
    engineer = escalation.engineer
    if engineer.is_blocked or engineer.role != StaffRole.ENGINEER:
        return
    title, text = escalation_notice(escalation, settings.CONSOLE_PUBLIC_URL)
    try:
        NotificationsGateway().email(engineer.yandex_login, title, text)
    except NotificationsRejected as error:
        logger.error(
            "NOTIFICATIONS отклонил письмо об эскалации %s сотруднику %s: %s",
            escalation_id,
            engineer.pk,
            type(error).__name__,
        )


def notify_engineer_after_commit(escalation_id: UUID) -> None:
    """После фиксации транзакции поставить письмо инженеру (откат — письма нет)."""
    transaction.on_commit(lambda: send_escalation_notice.delay(str(escalation_id)))
