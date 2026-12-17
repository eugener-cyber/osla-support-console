"""Контакты оператора с компанией и заметки (WP8e, план #63)."""

from __future__ import annotations

from asu_s_sdk.utils.django.models.base import BaseModel
from django.db import models
from django.db.models import Q

from support.models.core import ClientUser
from support.models.staff import StaffMember


class ContactEntry(BaseModel):
    """Запись ленты контактов компании: заметка оператора или сообщение пользователю.

    ``follow_up_*`` — шаг, ради которого контакт; ``follow_up_done_at`` отметит консоль, когда
    придёт событие этого шага (WP6b). До этого поле пустое.
    """

    class Channel(models.TextChoices):
        NOTE = "note", "Заметка"
        OPERATOR_MESSAGE = "operator_message", "Сообщение оператора"

    company_id = models.UUIDField("Компания Core", db_index=True)
    author = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="contacts")
    channel = models.CharField(max_length=24, choices=Channel.choices)
    recipient = models.ForeignKey(
        ClientUser, on_delete=models.PROTECT, null=True, blank=True, related_name="contacts"
    )
    text = models.TextField()
    follow_up_scenario = models.CharField(max_length=32, blank=True, default="")
    follow_up_step = models.CharField(max_length=64, blank=True, default="")
    follow_up_done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Контакт"
        verbose_name_plural = "Контакты"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(channel="note", recipient__isnull=True)
                | Q(channel="operator_message", recipient__isnull=False),
                name="contact_recipient_matches_channel",
            ),
            models.CheckConstraint(
                condition=Q(follow_up_scenario="", follow_up_step="")
                | (~Q(follow_up_scenario="") & ~Q(follow_up_step="")),
                name="contact_follow_up_complete",
            ),
            models.CheckConstraint(condition=~Q(text=""), name="contact_not_empty"),
        ]
