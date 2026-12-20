"""История рабочих часов службы (#139, решения Архитектора 20.12.2026, ADR-0009)."""

from __future__ import annotations

from typing import Any, ClassVar, NoReturn

from django.db import models
from django.db.models import F, Q

from support.models.audit import AuditAction, AuditBypassError
from support.models.staff import JournaledModel, JournaledQuerySet, StaffMember


class WorkHoursChange(JournaledModel):
    """Изменение рабочих часов службы руководителем или администратором.

    Только добавление: изменение не правят и не удаляют ни здесь, ни в БД (триггер). Действует
    с местной даты ``changed_at`` на весь день; порядок задаёт ``version`` — при двух изменениях
    за день действует большая версия. Часовой пояс службы с экрана не меняется (``SUPPORT_TZ``).
    """

    audit_action: ClassVar[AuditAction] = AuditAction.WORK_HOURS_CHANGED
    objects = JournaledQuerySet["WorkHoursChange"].as_manager()

    version = models.PositiveIntegerField("Версия", unique=True)
    day_start = models.TimeField("Начало рабочего дня")
    day_end = models.TimeField("Конец рабочего дня")
    changed_at = models.DateTimeField("Изменено")
    changed_by = models.ForeignKey(
        StaffMember,
        on_delete=models.PROTECT,
        related_name="work_hours_changes",
        verbose_name="Кто изменил",
    )

    class Meta:
        verbose_name = "Изменение рабочих часов"
        verbose_name_plural = "Изменения рабочих часов"
        base_manager_name = "objects"
        constraints = [
            models.CheckConstraint(
                condition=Q(day_end__gt=F("day_start")), name="work_hours_end_after_start"
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise AuditBypassError("Изменение часов не правят: сохраните новые часы")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Изменение часов не удаляют: сохраните новые часы")
