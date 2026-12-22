"""Заявка на подключение и её журнал (ADR-0015, #105).

Правила — в ``support.services.applications``; модель хранит итог и страхует его ограничениями
базы: причина отказа есть ровно у отказа, ссылка на основную — ровно у дубля, ``closed_at`` — ровно
у закрытых. В заявке персональные данные контактного лица: в логи и журнал доступа они не пишутся.
"""

from __future__ import annotations

from asu_s_sdk.utils.django.models.base import BaseModel
from django.core.validators import MaxLengthValidator, RegexValidator
from django.db import connection, models
from django.db.models import Q

from support.models.staff import StaffMember
from support.services.applications import (
    CLOSING_STATUSES,
    ApplicationSource,
    ApplicationStatus,
    RejectReason,
)

NUMBER_SEQUENCE = "support_application_number"
_CLOSED = sorted(s.value for s in CLOSING_STATUSES)
PHONE = RegexValidator(r"^(?=.*[0-9])[0-9+()\- ]+$", "Телефон: цифры и знаки + ( ) -")


def _choices(
    enum: type[ApplicationStatus | ApplicationSource | RejectReason],
) -> list[tuple[str, str]]:
    return [(item.value, item.value) for item in enum]


class Application(BaseModel):
    """Заявка на подключение сервисов OSLA: существует раньше компании в Core."""

    number = models.BigIntegerField("Номер", unique=True, editable=False)
    received_at = models.DateTimeField("Поступила")
    source = models.CharField("Источник", max_length=8, choices=_choices(ApplicationSource))
    organization = models.CharField("Организация", max_length=255)
    inn = models.CharField("ИНН", max_length=12, db_index=True)
    contact_name = models.CharField("Контактное лицо", max_length=150)
    contact_phone = models.CharField("Телефон", max_length=32, blank=True, validators=[PHONE])
    contact_email = models.EmailField("Почта", max_length=254, blank=True)
    services = models.TextField(
        "Что нужно клиенту", max_length=2000, blank=True, validators=[MaxLengthValidator(2000)]
    )
    status = models.CharField(
        "Статус",
        max_length=16,
        choices=_choices(ApplicationStatus),
        default=ApplicationStatus.NEW.value,
    )
    reject_reason = models.CharField(
        "Причина отказа", max_length=16, null=True, blank=True, choices=_choices(RejectReason)
    )
    duplicate_of = models.ForeignKey(
        "self", on_delete=models.CASCADE, null=True, blank=True, related_name="duplicates"
    )
    assignee = models.ForeignKey(
        StaffMember,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="applications",
        verbose_name="Ответственный",
    )
    assigned_at = models.DateTimeField("Назначена", null=True, blank=True)
    first_contact_due_at = models.DateTimeField("Срок первого контакта", null=True, blank=True)
    first_contact_at = models.DateTimeField("Первый контакт", null=True, blank=True)
    # Подтверждение согласия от сервера сайта (ADR-0015): версия текста и время. IP не хранится.
    consent_version = models.CharField("Версия согласия", max_length=32, null=True, blank=True)
    consent_at = models.DateTimeField("Согласие получено", null=True, blank=True)
    site_request_id = models.CharField(
        "Id заявки на сайте", max_length=64, null=True, blank=True, unique=True
    )
    closed_at = models.DateTimeField("Закрыта", null=True, blank=True)
    created_by = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    company_id = models.UUIDField("Компания Core", null=True, blank=True, db_index=True)

    class Meta:
        verbose_name = "Заявка"
        verbose_name_plural = "Заявки"
        indexes = [models.Index(fields=["assignee", "status"])]
        constraints = [
            models.CheckConstraint(
                # Заявка с сайта всегда с подтверждением согласия и id сайта, остальные — без них.
                condition=Q(
                    source="site",
                    consent_version__isnull=False,
                    consent_at__isnull=False,
                    site_request_id__isnull=False,
                )
                | (
                    ~Q(source="site")
                    & Q(
                        consent_version__isnull=True,
                        consent_at__isnull=True,
                        site_request_id__isnull=True,
                    )
                ),
                name="application_consent_iff_site",
            ),
            models.CheckConstraint(
                condition=~Q(contact_phone="", contact_email=""),
                name="application_has_phone_or_email",
                violation_error_message="Укажите телефон или почту контактного лица",
            ),
            models.CheckConstraint(
                condition=Q(status="rejected", reject_reason__isnull=False)
                | (~Q(status="rejected") & Q(reject_reason__isnull=True)),
                name="application_reason_iff_rejected",
            ),
            models.CheckConstraint(
                condition=Q(status="duplicate", duplicate_of__isnull=False)
                | (~Q(status="duplicate") & Q(duplicate_of__isnull=True)),
                name="application_original_iff_duplicate",
            ),
            models.CheckConstraint(
                condition=Q(status__in=_CLOSED, closed_at__isnull=False)
                | (~Q(status__in=_CLOSED) & Q(closed_at__isnull=True)),
                name="application_closed_at_iff_closed",
            ),
            models.CheckConstraint(
                condition=Q(assignee__isnull=True, assigned_at__isnull=True)
                | Q(assignee__isnull=False, assigned_at__isnull=False),
                name="application_assigned_at_with_assignee",
            ),
            models.CheckConstraint(
                condition=Q(status="linked", company_id__isnull=False, assignee__isnull=False)
                | (~Q(status="linked") & Q(company_id__isnull=True)),
                name="application_company_iff_linked",
            ),
        ]

    def __str__(self) -> str:
        return f"Заявка №{self.number}"

    def save(self, *args: object, **kwargs: object) -> None:
        if self.number is None:
            with connection.cursor() as cursor:
                cursor.execute("SELECT nextval(%s)", [NUMBER_SEQUENCE])
                self.number = cursor.fetchone()[0]
        super().save(*args, **kwargs)  # type: ignore[arg-type]


class ApplicationEvent(BaseModel):
    """Запись журнала заявки: создание, назначение, контакт, смена статуса.

    ``details`` — без персональных данных; текст контакта хранится отдельно в ``text``.
    """

    class Kind(models.TextChoices):
        CREATED = "created", "Создана"
        ASSIGNED = "assigned", "Назначена"
        REASSIGNED = "reassigned", "Переназначена"
        CONTACT = "contact", "Контакт"
        STATUS = "status", "Смена статуса"
        DEAL = "deal", "Создана сделка"

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    staff = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    channel = models.CharField(max_length=8, blank=True, choices=_choices(ApplicationSource))
    text = models.TextField(max_length=2000, blank=True, validators=[MaxLengthValidator(2000)])
    details = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "Событие заявки"
        verbose_name_plural = "События заявок"
        ordering = ["created_at"]
