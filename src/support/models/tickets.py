"""Обращения клиентов и переписка по ним (WP8, план #63).

Правила — в ``support.services.tickets``; модель хранит итог и страхует его ограничениями базы:
причина есть ровно у решённых и закрытых, оценка 1–5 — только у них же, у сообщения ровно тот
автор, которого требует отправитель.
"""

from __future__ import annotations

from asu_s_sdk.utils.django.models.base import BaseModel
from django.db import connection, models
from django.db.models import Q

from support.models.core import ClientCompany, ClientUser
from support.models.staff import StaffMember
from support.services.tickets import CLOSE_REASONS, TicketStatus, TicketType, is_blocking

NUMBER_SEQUENCE = "support_ticket_number"
_FINAL = [TicketStatus.RESOLVED.value, TicketStatus.CLOSED.value]


class Ticket(BaseModel):
    """Обращение пользователя компании-клиента."""

    number = models.BigIntegerField("Номер", unique=True, editable=False)
    company = models.ForeignKey(ClientCompany, on_delete=models.PROTECT, related_name="tickets")
    author = models.ForeignKey(ClientUser, on_delete=models.PROTECT, related_name="tickets")
    subject = models.CharField("Тема", max_length=200)
    type = models.CharField("Тип", max_length=16, choices=[(t.value, t.value) for t in TicketType])
    status = models.CharField(
        "Статус",
        max_length=16,
        choices=[(s.value, s.value) for s in TicketStatus],
        default=TicketStatus.NEW.value,
    )
    assignee = models.ForeignKey(
        StaffMember,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tickets",
        verbose_name="Исполнитель",
    )
    arrived_after_hours = models.BooleanField("Пришло вне рабочего времени", default=False)
    first_response_due_at = models.DateTimeField("Срок первого ответа", null=True, blank=True)
    first_responded_at = models.DateTimeField("Первый ответ", null=True, blank=True)
    close_reason = models.CharField(
        "Причина закрытия",
        max_length=64,
        null=True,
        blank=True,
        choices=[(r, r) for r in CLOSE_REASONS],
    )
    resolved_at = models.DateTimeField(
        "Решено",
        null=True,
        blank=True,
        help_text="Когда обращение получило итоговый статус; повторное открытие очищает",
    )
    rating = models.PositiveSmallIntegerField("Оценка", null=True, blank=True)
    reopened = models.PositiveIntegerField("Повторно открыто, раз", default=0)
    context = models.JSONField("Контекст при создании", default=dict, blank=True)

    class Meta:
        verbose_name = "Обращение"
        verbose_name_plural = "Обращения"
        indexes = [models.Index(fields=["company", "status"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=_FINAL, close_reason__isnull=False)
                | (~Q(status__in=_FINAL) & Q(close_reason__isnull=True)),
                name="ticket_reason_iff_final",
            ),
            models.CheckConstraint(
                condition=Q(status__in=_FINAL, resolved_at__isnull=False)
                | (~Q(status__in=_FINAL) & Q(resolved_at__isnull=True)),
                name="ticket_resolved_at_iff_final",
            ),
            models.CheckConstraint(
                condition=Q(rating__isnull=True)
                | Q(status__in=_FINAL, rating__gte=1, rating__lte=5),
                name="ticket_rating_final_1_5",
            ),
        ]

    def __str__(self) -> str:
        return f"№{self.number} {self.subject}"

    @property
    def blocking(self) -> bool:
        return is_blocking(TicketType(self.type))

    def save(self, *args: object, **kwargs: object) -> None:
        if self.number is None:
            with connection.cursor() as cursor:
                cursor.execute("SELECT nextval(%s)", [NUMBER_SEQUENCE])
                self.number = cursor.fetchone()[0]
        super().save(*args, **kwargs)  # type: ignore[arg-type]


class TicketMessage(BaseModel):
    """Сообщение в обращении: от пользователя, оператора или системы (автоответ)."""

    class Sender(models.TextChoices):
        USER = "user", "Пользователь"
        OPERATOR = "operator", "Оператор"
        SYSTEM = "system", "Система"

    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="messages")
    sender = models.CharField(max_length=8, choices=Sender.choices)
    user = models.ForeignKey(ClientUser, on_delete=models.PROTECT, null=True, blank=True)
    staff = models.ForeignKey(StaffMember, on_delete=models.PROTECT, null=True, blank=True)
    text = models.TextField()

    class Meta:
        verbose_name = "Сообщение обращения"
        verbose_name_plural = "Сообщения обращений"
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(sender="user", user__isnull=False, staff__isnull=True)
                | Q(sender="operator", user__isnull=True, staff__isnull=False)
                | Q(sender="system", user__isnull=True, staff__isnull=True),
                name="ticket_message_author_matches_sender",
            ),
            models.CheckConstraint(condition=~Q(text=""), name="ticket_message_not_empty"),
        ]
