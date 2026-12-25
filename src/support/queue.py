"""Очередь обращений в базе (#68): отбор и порядок выражениями SQL.

Порядок повторяет эталон :func:`support.services.tickets.queue_key`, последним ключом — ``id``,
чтобы страницы не путались при равных временах. Совпадение проверяет тест.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.conf import settings
from django.db.models import Case, IntegerField, Q, QuerySet, Value, When
from django.db.models.functions import Coalesce

from support.models import StaffMember, Ticket
from support.scope import substituted_ids
from support.services.routing import TicketQueue
from support.services.tickets import FINAL_STATUSES
from support.services.visibility import StaffRole


def _flag(condition: Q, then: int) -> Case:
    return Case(
        When(condition, then=Value(then)), default=Value(1 - then), output_field=IntegerField()
    )


def unanswered() -> Q:
    """Открытые без первого ответа."""
    return Q(first_responded_at__isnull=True) & ~Q(status__in=FINAL_STATUSES)


def overdue(now: datetime) -> Q:
    """Просрочен первый ответ: одно условие для очереди и дашборда."""
    return unanswered() & Q(first_response_due_at__lte=now)


def own_topics(staff: object, now: datetime) -> Q:
    """Чьи сроки показывать сотруднику в счётчиках (#285, П6). Аккаунт-менеджеру — вопросы очереди
    ``owner`` и всё, где исполнитель он сам или тот, кого он замещает: технические и коммерческие
    обращения его компаний — забота их очередей, в том числе пока исполнителя нет: такие видит
    руководитель. Остальным ролям — без сужения."""
    if not isinstance(staff, StaffMember) or staff.role != StaffRole.OPERATOR:
        return Q()
    return Q(queue=TicketQueue.OWNER) | Q(assignee_id__in={staff.pk, *substituted_ids(staff, now)})


def queue_order(tickets: QuerySet[Ticket], now: datetime) -> QuerySet[Ticket]:
    """Обращения в порядке очереди на момент ``now``."""
    waiting = Q(first_responded_at__isnull=True)
    return tickets.annotate(
        q_done=_flag(Q(status__in=FINAL_STATUSES), 1),
        q_night=_flag(Q(arrived_after_hours=True) & waiting, 0),
        q_overdue=_flag(waiting & Q(first_response_due_at__lte=now), 0),
        q_no_due=_flag(Q(first_response_due_at__isnull=True), 1),
        q_at=Coalesce("first_response_due_at", "created_at"),
    ).order_by("q_done", "q_night", "q_overdue", "q_no_due", "q_at", "created_at", "id")


def hide_old_final(tickets: QuerySet[Ticket], now: datetime) -> QuerySet[Ticket]:
    """Без фильтра статуса: решённые и закрытые — только за последние ``QUEUE_FINAL_DAYS``.

    Граница как у периода дашборда (ADR-0013): видно, если решено позже ``now − N дней``.
    """
    since = now - timedelta(days=settings.QUEUE_FINAL_DAYS)
    return tickets.exclude(Q(status__in=FINAL_STATUSES) & ~Q(resolved_at__gt=since))
