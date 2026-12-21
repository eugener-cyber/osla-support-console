"""Замечания сотрудников о консоли: «Сообщить о находке» (#172, ADR-0016).

Замечание оставляет сотрудник консоли; разбирают руководитель и администратор. Снимок экрана
хранится отдельной записью: списки и карточка его не читают, а открытие снимка пишется в журнал
доступа — на снимке могут быть данные клиентов.
"""

from __future__ import annotations

from typing import Any, ClassVar

from asu_s_sdk.utils.django.models.base import BaseModel
from django.core.validators import MaxLengthValidator, MinLengthValidator
from django.db import connection, models

from support.models.audit import AuditAction
from support.models.staff import JournaledModel, JournaledQuerySet, StaffMember

TEXT_MIN, TEXT_MAX = 3, 4000
NUMBER_SEQUENCE = "support_feedback_number"


class FeedbackKind(models.TextChoices):
    BUG = "bug", "Ошибка"
    MISSING = "net", "Не хватает"
    HINDERS = "mesh", "Мешает"
    IDEA = "idea", "Идея"
    FEATURE = "feat", "Функция"


class FeedbackStatus(models.TextChoices):
    NEW = "new", "Запрос на исправление"
    WORK = "work", "В работе"
    TESTING = "testing", "Исправлено"
    DONE = "done", "Принято"
    REJECT = "reject", "Отклонено"


class FeedbackPriority(models.TextChoices):
    LOW = "low", "Низкий"
    NORMAL = "normal", "Обычный"
    HIGH = "high", "Высокий"
    CRITICAL = "critical", "Критичный"


class Feedback(JournaledModel):
    """Замечание сотрудника. Каждое сохранение — запись в журнал доступа (имена полей)."""

    audit_action: ClassVar[AuditAction] = AuditAction.FEEDBACK_CHANGED
    objects = JournaledQuerySet["Feedback"].as_manager()

    number = models.BigIntegerField("Номер", unique=True, editable=False)
    kind = models.CharField("Вид", max_length=8, choices=FeedbackKind.choices)
    status = models.CharField(
        "Статус", max_length=8, choices=FeedbackStatus.choices, default=FeedbackStatus.NEW
    )
    priority = models.CharField(
        "Приоритет",
        max_length=8,
        choices=FeedbackPriority.choices,
        default=FeedbackPriority.NORMAL,
    )
    text = models.TextField(
        "Текст",
        max_length=TEXT_MAX,
        validators=[MinLengthValidator(TEXT_MIN), MaxLengthValidator(TEXT_MAX)],
    )
    note = models.TextField(
        "Заметка разбирающего", max_length=TEXT_MAX, blank=True,
        validators=[MaxLengthValidator(TEXT_MAX)],
    )  # fmt: skip
    author = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, related_name="feedback", verbose_name="Автор"
    )
    route = models.CharField("Шаблон пути", max_length=200, blank=True)
    app_version = models.CharField("Версия сборки", max_length=40, blank=True)
    platform = models.CharField("ОС, браузер, окно", max_length=120, blank=True)
    client_log = models.TextField("Журнал браузера", blank=True)
    has_screenshot = models.BooleanField("Есть снимок", default=False)

    class Meta:
        verbose_name = "Замечание"
        verbose_name_plural = "Замечания"
        base_manager_name = "objects"
        ordering = ["-number"]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.number is None:
            with connection.cursor() as cursor:
                cursor.execute("SELECT nextval(%s)", [NUMBER_SEQUENCE])
                self.number = cursor.fetchone()[0]
        super().save(*args, **kwargs)


class FeedbackScreenshot(BaseModel):
    """Снимок экрана к замечанию: JPEG или PNG, тип проверен по сигнатуре."""

    feedback = models.OneToOneField(Feedback, on_delete=models.PROTECT, related_name="screenshot")
    content_type = models.CharField(max_length=16)
    data = models.BinaryField()

    class Meta:
        verbose_name = "Снимок замечания"
        verbose_name_plural = "Снимки замечаний"


class FeedbackEvent(BaseModel):
    """История замечания: смена статуса или приоритета, комментарий. Только добавление."""

    class Kind(models.TextChoices):
        STATUS = "status", "Статус"
        PRIORITY = "priority", "Приоритет"
        COMMENT = "comment", "Комментарий"

    feedback = models.ForeignKey(Feedback, on_delete=models.PROTECT, related_name="events")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    staff = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="+")
    old = models.CharField(max_length=8, blank=True)
    new = models.CharField(max_length=8, blank=True)
    text = models.TextField(
        max_length=TEXT_MAX, blank=True, validators=[MaxLengthValidator(TEXT_MAX)]
    )

    class Meta:
        verbose_name = "Событие замечания"
        verbose_name_plural = "События замечаний"
        ordering = ["created_at"]
