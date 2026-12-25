"""Обращения клиентов и переписка по ним (WP8, план #63).

Правила — в ``support.services.tickets``; модель хранит итог и страхует его ограничениями базы:
причина есть ровно у решённых и закрытых, оценка 1–5 — только у них же, у сообщения ровно тот
автор, которого требует отправитель.
"""

from __future__ import annotations

from typing import Any, NoReturn

from asu_s_sdk.utils.django.models.base import BaseModel
from django.db import connection, models
from django.db.models import F, Q

from support.models.audit import AuditAction, AuditBypassError
from support.models.core import ClientCompany, ClientUser
from support.models.staff import JournaledModel, StaffMember
from support.services.routing import TicketQueue
from support.services.tickets import (
    CLOSE_REASONS,
    DUPLICATE_REASON,
    INCIDENT_ENDED,
    SEVERITIES,
    IncidentStatus,
    ProblemStatus,
    TicketStatus,
    TicketType,
    is_blocking,
)

NUMBER_SEQUENCE = "support_ticket_number"
PROBLEM_SEQUENCE = "support_problem_number"
INCIDENT_SEQUENCE = "support_incident_number"
_FINAL = [TicketStatus.RESOLVED.value, TicketStatus.CLOSED.value]
_ENDED = sorted(s.value for s in INCIDENT_ENDED)


class ProductSection(JournaledModel):
    """Раздел продукта для обращений (#224): справочник правит администратор.

    Раздел не удаляется, а скрывается: у старых обращений он остаётся. Код после создания не
    меняется — по нему строятся отборы и показатели.
    """

    audit_action = AuditAction.SECTION_CHANGED

    code = models.SlugField("Код", max_length=32, unique=True)
    name = models.CharField("Название", max_length=100, unique=True)
    position = models.PositiveSmallIntegerField("Порядок", default=0)
    active = models.BooleanField("Можно выбрать", default=True)

    class Meta:
        verbose_name = "Раздел продукта"
        verbose_name_plural = "Разделы продукта"
        ordering = ["position", "name"]

    def __str__(self) -> str:
        return self.name


class Problem(JournaledModel):
    """Проблема продукта (#226, ADR-0020): дефект, к которому относятся несколько обращений.

    Текст видят сотрудники всех компаний, поэтому в нём нет названий компаний, имён и
    контактов. Не удаляется — закрывается. Связанные обращения — ``Ticket.problem``.
    """

    audit_action = AuditAction.PROBLEM_CHANGED

    number = models.BigIntegerField("Номер", unique=True, editable=False)
    title = models.CharField("Заголовок", max_length=200)
    description = models.TextField("Описание", max_length=5000, blank=True)
    section = models.ForeignKey(
        ProductSection, on_delete=models.PROTECT, null=True, blank=True, related_name="problems"
    )
    status = models.CharField(
        "Статус",
        max_length=16,
        choices=[(s.value, s.value) for s in ProblemStatus],
        default=ProblemStatus.OPEN.value,
    )
    dev_task = models.CharField("Задача разработки", max_length=100, blank=True)
    author = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, related_name="+", verbose_name="Кто завёл"
    )

    class Meta:
        verbose_name = "Проблема продукта"
        verbose_name_plural = "Проблемы продукта"
        ordering = ["-number"]

    def __str__(self) -> str:
        return f"P-{self.number}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.number is None:
            with connection.cursor() as cursor:
                cursor.execute("SELECT nextval(%s)", [PROBLEM_SEQUENCE])
                self.number = cursor.fetchone()[0]
        super().save(*args, **kwargs)


class Incident(JournaledModel):
    """Инцидент SEV-1–4 (#249, ADR-0021): сбой сервиса, затронувший нескольких клиентов.

    Тексты видят сотрудники всех компаний, а ``notice`` — пользователи продукта на плашке,
    поэтому в них нет названий компаний, имён и контактов. Не удаляется — закрывается или
    отменяется. Связанные обращения — ``Ticket.incident``; лента — ``IncidentUpdate``.
    """

    audit_action = AuditAction.INCIDENT_CHANGED

    number = models.BigIntegerField("Номер", unique=True, editable=False)
    severity = models.PositiveSmallIntegerField(
        "Класс SEV", choices=[(s, f"SEV-{s}") for s in SEVERITIES]
    )
    title = models.CharField("Заголовок", max_length=200)
    description = models.TextField("Описание для сотрудников", max_length=5000, blank=True)
    template = models.TextField("Шаблон ответа для операторов", max_length=10_000, blank=True)
    notice = models.CharField("Текст плашки для пользователей продукта", max_length=500)
    section = models.ForeignKey(
        ProductSection, on_delete=models.PROTECT, null=True, blank=True, related_name="incidents",
        verbose_name="Раздел продукта; пусто — общий сбой",
    )  # fmt: skip
    status = models.CharField(
        "Статус",
        max_length=16,
        choices=[(s.value, s.value) for s in IncidentStatus],
        default=IncidentStatus.INVESTIGATING.value,
    )
    problem = models.ForeignKey(
        Problem, on_delete=models.PROTECT, null=True, blank=True, related_name="incidents",
        verbose_name="Проблема продукта — причина",
    )  # fmt: skip
    declared_by = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, related_name="+", verbose_name="Кто объявил"
    )
    ended_by = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        verbose_name="Кто закрыл или отменил",
    )  # fmt: skip
    ended_at = models.DateTimeField("Закрыт или отменён", null=True, blank=True)

    class Meta:
        verbose_name = "Инцидент"
        verbose_name_plural = "Инциденты"
        ordering = ["-number"]
        constraints = [
            models.CheckConstraint(
                condition=Q(severity__in=SEVERITIES), name="incident_severity_1_4"
            ),
            models.CheckConstraint(
                condition=Q(status__in=_ENDED, ended_at__isnull=False, ended_by__isnull=False)
                | (~Q(status__in=_ENDED) & Q(ended_at__isnull=True, ended_by__isnull=True)),
                name="incident_ended_iff_final",
            ),
        ]

    def __str__(self) -> str:
        return f"INC-{self.number}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.number is None:
            with connection.cursor() as cursor:
                cursor.execute("SELECT nextval(%s)", [INCIDENT_SEQUENCE])
                self.number = cursor.fetchone()[0]
        super().save(*args, **kwargs)


class IncidentUpdate(BaseModel):
    """Лента инцидента: ход работ, итог, отмена — только дописывается (триггер в БД).

    ``sent`` и ``skipped`` — сколько обращений получили сообщение и сколько пропущено.
    """

    class Kind(models.TextChoices):
        UPDATE = "update", "Ход работ"
        RESOLUTION = "resolution", "Итог"
        CANCEL = "cancel", "Отмена"

    incident = models.ForeignKey(Incident, on_delete=models.PROTECT, related_name="updates")
    author = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField("Вид", max_length=16, choices=Kind.choices)
    text = models.TextField("Текст", max_length=10_000)
    sent = models.PositiveIntegerField("Отправлено", default=0)
    skipped = models.PositiveIntegerField("Пропущено", default=0)

    class Meta:
        verbose_name = "Запись ленты инцидента"
        verbose_name_plural = "Лента инцидентов"
        ordering = ["created_at"]
        constraints = [models.CheckConstraint(condition=~Q(text=""), name="incident_update_text")]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise AuditBypassError("Лента инцидента только дописывается")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Лента инцидента не удаляется")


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
    # Очередь назначения (#285, ADR-0025): тип может смениться, показатели считают по очереди.
    queue = models.CharField(
        "Очередь",
        max_length=16,
        choices=[(q.value, q.value) for q in TicketQueue],
        default=TicketQueue.OWNER.value,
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
    section = models.ForeignKey(
        ProductSection,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tickets",
        verbose_name="Раздел продукта",
    )
    # Проблема продукта, к которой относится обращение (#226): одна на обращение.
    problem = models.ForeignKey(
        Problem,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tickets",
        verbose_name="Проблема",
    )
    # Инцидент SEV (#249): либо он, либо проблема — не оба (ограничение ниже).
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tickets",
        verbose_name="Инцидент",
    )
    # Объединение дублей (#277, ADR-0024): дубль закрыт с причиной «Дубликат» и ссылается на
    # основное обращение того же автора. Глубина 1: основное само дублем не бывает.
    merged_into = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="merged",
        verbose_name="Объединено с",
    )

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
            models.CheckConstraint(
                condition=Q(problem__isnull=True) | Q(incident__isnull=True),
                name="ticket_problem_or_incident",
            ),
            models.CheckConstraint(
                condition=Q(merged_into__isnull=True)
                | (
                    Q(status=TicketStatus.CLOSED.value, close_reason=DUPLICATE_REASON)
                    & ~Q(merged_into=F("id"))
                ),
                name="ticket_merged_closed_duplicate",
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


class TicketEvent(BaseModel):
    """История обращения (#224): смены статуса, типа и раздела — только дописывается.

    Свободного текста клиента здесь нет: ``from``/``to`` — коды, ``note`` — служебная заметка
    сотрудника. История начинается с появления модели; старые события не восстанавливаются.
    """

    class Kind(models.TextChoices):
        STATUS = "status", "Статус"
        TYPE = "type", "Тип"
        SECTION = "section", "Раздел продукта"
        PROBLEM = "problem", "Проблема"
        INCIDENT = "incident", "Инцидент"
        # Объединение дублей (#277): у дубля «#N» — номер основного, у основного «+#N» —
        # присоединённого; при отмене значение уходит в «Было».
        MERGE = "merge", "Объединение"
        # Маршрутизация (#285, П4): id сотрудников без дефисов (32 знака) и коды очередей.
        ASSIGNEE = "assignee", "Исполнитель"
        QUEUE = "queue", "Очередь"

    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="events")
    kind = models.CharField("Что изменилось", max_length=16, choices=Kind.choices)
    before = models.CharField("Было", max_length=32, blank=True)
    after = models.CharField("Стало", max_length=32, blank=True)
    staff = models.ForeignKey(
        StaffMember,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Сотрудник; пусто — клиент или система",
    )
    note = models.CharField("Служебная заметка", max_length=300, blank=True)

    class Meta:
        verbose_name = "Событие обращения"
        verbose_name_plural = "События обращений"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["ticket", "created_at"])]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise AuditBypassError("История обращения только дописывается")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("История обращения не удаляется")
