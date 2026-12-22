"""Сделки раздела «Продажи (CRM)» и их история (#193, ADR-0018).

Правила — в ``support.services.deals``; модель страхует итог ограничениями базы: причина и
пояснение отказа есть ровно у отказа, ``closed_at`` — ровно у закрытых. Контакт — персональные
данные: в историю и журнал доступа пишутся только имена полей.
"""

from __future__ import annotations

from asu_s_sdk.utils.django.models.base import BaseModel
from django.core.validators import MaxLengthValidator
from django.db import connection, models
from django.db.models import Q

from support.models.applications import PHONE
from support.models.staff import StaffMember
from support.services.deals import ALL_STAGES, FINAL_STAGES, LOST, LossReason, Pipeline

NUMBER_SEQUENCE = "support_deal_number"
_FINAL = sorted(FINAL_STAGES)


class Deal(BaseModel):
    """Сделка в воронке продаж. Номер — из последовательности Postgres."""

    number = models.BigIntegerField("Номер", unique=True, editable=False)
    pipeline = models.CharField(
        "Воронка", max_length=16, choices=[(p.value, p.value) for p in Pipeline]
    )
    stage = models.CharField(
        "Стадия", max_length=16, choices=[(s, s) for s in sorted(ALL_STAGES)], default="new"
    )
    title = models.CharField("Название", max_length=255)
    inn = models.CharField("ИНН", max_length=12, blank=True, db_index=True)
    contact_name = models.CharField("Контакт", max_length=150, blank=True)
    contact_phone = models.CharField("Телефон", max_length=32, blank=True, validators=[PHONE])
    phone_digits = models.CharField("Цифры телефона", max_length=32, blank=True, db_index=True)
    contact_email = models.EmailField("Почта", max_length=254, blank=True, db_index=True)
    amount = models.DecimalField("Сумма", max_digits=14, decimal_places=2, null=True, blank=True)
    source = models.CharField("Источник", max_length=100, blank=True)
    utm = models.CharField("UTM", max_length=255, blank=True)
    # Компания Core, с которой человек связал сделку (#193, 3b). Копию Core не удаляют
    # (ADR-0007), поэтому PROTECT ничего не блокирует.
    company = models.ForeignKey(
        "support.ClientCompany", on_delete=models.PROTECT, null=True, blank=True,
        related_name="deals",
    )  # fmt: skip
    owner = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, related_name="deals", verbose_name="Ответственный"
    )
    loss_reason = models.CharField(
        "Причина отказа",
        max_length=16,
        null=True,
        blank=True,
        choices=[(r.value, r.value) for r in LossReason],
    )
    loss_text = models.TextField(
        "Пояснение к отказу", max_length=2000, blank=True, validators=[MaxLengthValidator(2000)]
    )
    # Заявка на подключение, из которой создана сделка (#212). Заявку удаляют по сроку
    # хранения (ADR-0015) — связь пропадает, сделка остаётся.
    application = models.OneToOneField(
        "support.Application", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="deal",
    )  # fmt: skip
    closed_at = models.DateTimeField("Закрыта", null=True, blank=True)
    anonymized_at = models.DateTimeField("Контакт стёрт", null=True, blank=True)

    class Meta:
        verbose_name = "Сделка"
        verbose_name_plural = "Сделки"
        indexes = [models.Index(fields=["pipeline", "stage"]), models.Index(fields=["owner"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(stage=LOST, loss_reason__isnull=False)
                | (~Q(stage=LOST) & Q(loss_reason__isnull=True, loss_text="")),
                name="deal_loss_reason_iff_lost",
            ),
            models.CheckConstraint(
                condition=Q(stage__in=_FINAL, closed_at__isnull=False)
                | (~Q(stage__in=_FINAL) & Q(closed_at__isnull=True)),
                name="deal_closed_at_iff_final",
            ),
        ]

    def __str__(self) -> str:
        return f"Сделка D-{self.number}"

    def save(self, *args: object, **kwargs: object) -> None:
        if self.number is None:
            with connection.cursor() as cursor:
                cursor.execute("SELECT nextval(%s)", [NUMBER_SEQUENCE])
                self.number = cursor.fetchone()[0]
        super().save(*args, **kwargs)  # type: ignore[arg-type]


class DealEvent(BaseModel):
    """Запись истории сделки. ``details`` — без персональных данных: стадии, имена полей, id."""

    class Kind(models.TextChoices):
        CREATED = "created", "Создана"
        STAGE = "stage", "Смена стадии"
        OWNER = "owner", "Смена ответственного"
        FIELDS = "fields", "Изменение полей"
        LOST = "lost", "Отказ"
        ANONYMIZED = "anonymized", "Контакт стёрт по сроку"
        COMPANY = "company", "Компания"
        TASK = "task", "Задача"

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    staff = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    details = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "Событие сделки"
        verbose_name_plural = "События сделок"
        ordering = ["created_at"]


class DealTask(BaseModel):
    """Задача по сделке (#193, PR 5): текст, срок, отметка «выполнена».

    Текст свободный и может содержать персональные данные: в историю и журнал он не пишется,
    в письмах-напоминаниях его нет, у отказа он стирается вместе с контактом по сроку хранения.
    ``reminded_*`` — когда ушли напоминания за день и в день срока, чтобы не слать повторно.
    """

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="tasks")
    text = models.CharField(max_length=500)
    due_date = models.DateField()
    created_by = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="+")
    done_at = models.DateTimeField(null=True, blank=True)
    reminded_before_at = models.DateTimeField(null=True, blank=True)
    reminded_due_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "задача по сделке"
        verbose_name_plural = "задачи по сделкам"
        ordering = ("due_date", "created_at")
        indexes = [models.Index(fields=("due_date", "done_at"))]

    def __str__(self) -> str:
        return f"Задача по сделке D-{self.deal.number}"
