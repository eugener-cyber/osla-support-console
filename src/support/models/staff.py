"""Сотрудники консоли, закрепления компаний, замещения и эскалации L3 (ADR-0002).

Компании — из Core, поэтому ``company_id`` хранится как UUID без внешнего ключа: локальные
модели компаний появятся в WP4. Даты — с часовым поясом, периоды полуоткрытые ``[начало, конец)``,
как в ``support.services.visibility``.
"""

from __future__ import annotations

from typing import Any, ClassVar, NoReturn

from asu_s_sdk.utils.django.models.base import BaseModel
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeBoundary, RangeOperators
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import F, Func, Q

from support.models.audit import AuditAction, AuditBypassError
from support.services.visibility import StaffRole

# Замещают друг друга внутри своей роли (#285, ADR-0025).
SUBSTITUTABLE = (StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.COMMERCIAL)
NOT_SUBSTITUTABLE = "Замещают только аккаунт-менеджеры, инженеры и коммерческие специалисты"


class TsTzRange(Func):
    """``tstzrange(начало, конец, '[)')``; конец NULL — бесконечная граница."""

    function = "TSTZRANGE"
    output_field = DateTimeRangeField()


def _period(start: str, end: str) -> TsTzRange:
    return TsTzRange(start, end, RangeBoundary())


class JournaledQuerySet[M: models.Model](models.QuerySet[M]):
    """Массовые операции обошли бы ``save()`` и журнал — запрещены (ADR-0003)."""

    def update(self, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Массовое изменение обходит журнал: меняйте записи через save()")

    def delete(self) -> NoReturn:
        raise AuditBypassError("Удаление запрещено: закройте период или заблокируйте")

    def bulk_update(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Массовое изменение обходит журнал")

    def bulk_create(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Массовое создание обходит журнал")


class JournaledModel(BaseModel):
    """Проверяет запись целиком и пишет каждое сохранение в журнал доступа в той же транзакции.

    Удалить запись нельзя ни здесь, ни в БД (триггер): закрепления и замещения закрываются
    датой окончания, эскалации — закрытием, сотрудники — блокировкой.

    Журнал занимается до записи строки (#312). Поэтому строку, которую блокирует кто-то ещё,
    берите ``select_for_update`` до ``save()``: иначе две операции ждут друг друга.
    """

    audit_action: ClassVar[AuditAction]

    class Meta:
        abstract = True

    def audit_company_id(self) -> Any:
        return getattr(self, "company_id", None)

    def audit_details(self, created: bool, changed: list[str]) -> dict[str, Any]:
        # Только имена полей: значения могут быть персональными данными.
        return {"op": "created" if created else "updated", "fields": changed}

    def save(self, *args: Any, **kwargs: Any) -> None:
        from support.audit import current_actor, lock_log, record

        current_actor()  # без автора — ошибка до любых изменений
        self.full_clean()
        created = self._state.adding
        changed = [] if created else self._changed_fields()
        with transaction.atomic():
            # Логин и uid входят в уникальные индексы: их UPDATE берёт FOR UPDATE и ждал бы
            # чужую проверку внешнего ключа, уже занявшую журнал.
            lock_log()
            super().save(*args, **kwargs)
            record(
                self.audit_action,
                company_id=self.audit_company_id(),
                object_type=self._meta.label_lower,
                object_id=str(self.pk),
                details=self.audit_details(created, changed),
            )

    def _changed_fields(self) -> list[str]:
        names = [f.attname for f in self._meta.concrete_fields if f.attname != "updated_at"]
        stored = type(self)._base_manager.filter(pk=self.pk).values(*names).first() or {}
        return sorted(n for n in names if stored.get(n) != getattr(self, n))

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Удаление запрещено: закройте период или заблокируйте")


class StaffMember(JournaledModel):
    """Сотрудник OSLA с ролью консоли. Не пользователь Core и не ``django.contrib.auth``."""

    audit_action = AuditAction.STAFF_CHANGED
    objects = JournaledQuerySet["StaffMember"].as_manager()

    full_name = models.CharField("ФИО", max_length=200)
    yandex_login = models.CharField(
        "Логин Яндекс 360", max_length=254, unique=True, help_text="Адрес в домене организации"
    )
    yandex_uid = models.CharField(
        "uid Яндекса",
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        help_text="Постоянный номер аккаунта; заполняется при первом входе",
    )
    role = models.CharField("Роль", max_length=16, choices=[(r.value, r.value) for r in StaffRole])
    is_blocked = models.BooleanField("Заблокирован", default=False)
    blocked_at = models.DateTimeField("Когда заблокирован", null=True, blank=True)

    class Meta:
        verbose_name = "Сотрудник"
        verbose_name_plural = "Сотрудники"
        base_manager_name = "objects"
        constraints = [
            models.CheckConstraint(
                condition=Q(is_blocked=False, blocked_at__isnull=True)
                | Q(is_blocked=True, blocked_at__isnull=False),
                name="staff_blocked_at_matches_flag",
            ),
        ]

    @property
    def is_authenticated(self) -> bool:
        """Сотрудник в ``request.user`` — аутентифицирован (интерфейс пользователя DRF)."""
        return True

    def __str__(self) -> str:
        return f"{self.full_name} ({self.role})"


class CompanyAssignment(JournaledModel):
    """Закрепление компании за оператором; ``ends_at = NULL`` — бессрочно."""

    audit_action = AuditAction.ASSIGNMENT_CHANGED
    objects = JournaledQuerySet["CompanyAssignment"].as_manager()

    company_id = models.UUIDField("Компания Core", db_index=True)
    operator = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, related_name="assignments", verbose_name="Оператор"
    )
    starts_at = models.DateTimeField("Начало")
    ends_at = models.DateTimeField("Конец", null=True, blank=True)

    class Meta:
        verbose_name = "Закрепление"
        verbose_name_plural = "Закрепления"
        base_manager_name = "objects"
        constraints = [
            # Пустой период ни с чем не пересекается и обошёл бы EXCLUDE.
            models.CheckConstraint(
                condition=Q(ends_at__isnull=True) | Q(ends_at__gt=F("starts_at")),
                name="assignment_ends_after_start",
            ),
            ExclusionConstraint(
                name="assignment_one_operator_per_company",
                expressions=[
                    ("company_id", RangeOperators.EQUAL),
                    (_period("starts_at", "ends_at"), RangeOperators.OVERLAPS),
                ],
            ),
        ]

    def clean(self) -> None:
        if self.operator_id and self.operator.role != StaffRole.OPERATOR:
            raise ValidationError(
                {"operator": "Закрепить компанию можно только за аккаунт-менеджером"}
            )


class SubstitutionQuerySet(JournaledQuerySet["Substitution"]):
    def live(self) -> SubstitutionQuerySet:
        """Неотменённые замещения: только их учитывают видимость, распределение и проверки."""
        return self.filter(cancelled_at__isnull=True)


class Substitution(JournaledModel):
    """Замещение отсутствующего сотрудника на период: аккаунт-менеджер или инженер, внутри роли.

    Не начавшееся замещение отменяют отметкой ``cancelled_at``: удалять записи нельзя
    (ADR-0003), а пустой период запрещён. Читать — через ``Substitution.objects.live()``.
    """

    audit_action = AuditAction.SUBSTITUTION_CHANGED
    objects = SubstitutionQuerySet.as_manager()

    absent = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, related_name="absences", verbose_name="Отсутствует"
    )
    substitute = models.ForeignKey(
        StaffMember,
        on_delete=models.PROTECT,
        related_name="substitutions",
        verbose_name="Замещает",
    )
    starts_at = models.DateTimeField("Начало")
    ends_at = models.DateTimeField("Конец")
    cancelled_at = models.DateTimeField("Отменено", null=True, blank=True)

    class Meta:
        verbose_name = "Замещение"
        verbose_name_plural = "Замещения"
        base_manager_name = "objects"
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=F("starts_at")), name="substitution_ends_after_start"
            ),
            models.CheckConstraint(
                condition=~Q(absent=F("substitute")), name="substitution_not_self"
            ),
            # Отменить можно только до начала: прошедшую видимость не переписываем.
            models.CheckConstraint(
                condition=Q(cancelled_at__isnull=True) | Q(cancelled_at__lte=F("starts_at")),
                name="substitution_cancelled_before_start",
            ),
            ExclusionConstraint(
                name="substitution_one_substitute_at_a_time",
                expressions=[
                    ("absent", RangeOperators.EQUAL),
                    (_period("starts_at", "ends_at"), RangeOperators.OVERLAPS),
                ],
                condition=Q(cancelled_at__isnull=True),
            ),
        ]

    def clean(self) -> None:
        for field in ("absent", "substitute"):
            if getattr(self, f"{field}_id") and getattr(self, field).role not in SUBSTITUTABLE:
                raise ValidationError({field: NOT_SUBSTITUTABLE})
        if self.absent_id and self.substitute_id and self.absent.role != self.substitute.role:
            raise ValidationError({"substitute": "Замещающий должен быть той же роли"})


class Escalation(JournaledModel):
    """Эскалация компании на технического специалиста L3 со сроком."""

    audit_action = AuditAction.ESCALATION_CHANGED
    objects = JournaledQuerySet["Escalation"].as_manager()

    company_id = models.UUIDField("Компания Core", db_index=True)
    engineer = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, related_name="escalations", verbose_name="L3"
    )
    opened_by = models.ForeignKey(
        StaffMember,
        on_delete=models.PROTECT,
        related_name="opened_escalations",
        verbose_name="Кто эскалировал",
    )
    opened_at = models.DateTimeField("Открыта")
    due_at = models.DateTimeField("Срок")
    closed_at = models.DateTimeField("Закрыта", null=True, blank=True)

    class Meta:
        verbose_name = "Эскалация"
        verbose_name_plural = "Эскалации"
        base_manager_name = "objects"
        constraints = [
            models.CheckConstraint(
                condition=Q(due_at__gt=F("opened_at")), name="escalation_due_after_open"
            ),
            models.CheckConstraint(
                condition=Q(closed_at__isnull=True) | Q(closed_at__gte=F("opened_at")),
                name="escalation_closed_after_open",
            ),
            # Одна незакрытая эскалация компании на инженера: гонку двух запросов ловит БД (#210).
            models.UniqueConstraint(
                fields=["company_id", "engineer"],
                condition=Q(closed_at__isnull=True),
                name="escalation_one_open_per_engineer",
            ),
        ]

    def clean(self) -> None:
        if self.engineer_id and self.engineer.role != StaffRole.ENGINEER:
            raise ValidationError({"engineer": "Эскалировать можно только на L3"})
