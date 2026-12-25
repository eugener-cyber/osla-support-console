"""Макросы — заготовленные ответы — и история их изменений (#331, ADR-0026)."""

from __future__ import annotations

from typing import Any, ClassVar, NoReturn

from asu_s_sdk.utils.django.models.base import BaseModel
from django.db import models

from support.models.audit import AuditAction, AuditBypassError
from support.models.staff import JournaledModel, JournaledQuerySet, StaffMember


class MacroOp(models.TextChoices):
    """Что сделали с макросом: видно в истории и в журнале доступа."""

    CREATED = "created", "Создан"
    EDITED = "edited", "Изменён"
    SHARED = "shared", "Стал общим"
    ARCHIVED = "archived", "Убран в архив"
    UNARCHIVED = "unarchived", "Возвращён из архива"
    RESTORED = "restored", "Возвращена прежняя версия"


class MacroContent(BaseModel):
    """Поля, общие для макроса и снимка его версии."""

    title = models.CharField("Название", max_length=200)
    category = models.CharField("Категория", max_length=60, blank=True)
    text = models.TextField("Текст")
    shared = models.BooleanField("Общий", help_text="Общий видят все, личный — только автор")
    archived = models.BooleanField("В архиве", default=False)
    version = models.PositiveIntegerField("Версия", default=1)

    class Meta:
        abstract = True


class Macro(MacroContent):
    """Текущее состояние макроса. Меняет только ``support.macros``: вместе со снимком версии."""

    author = models.ForeignKey(
        StaffMember, on_delete=models.PROTECT, related_name="macros", verbose_name="Автор"
    )

    class Meta:
        verbose_name = "Макрос"
        verbose_name_plural = "Макросы"


class MacroVersion(MacroContent, JournaledModel):
    """Снимок макроса после изменения. Только добавление: правку запрещает и триггер БД."""

    audit_action: ClassVar[AuditAction] = AuditAction.MACRO_CHANGED
    objects = JournaledQuerySet["MacroVersion"].as_manager()

    macro = models.ForeignKey(
        Macro, on_delete=models.PROTECT, related_name="versions", verbose_name="Макрос"
    )
    op = models.CharField("Что сделано", max_length=16, choices=MacroOp.choices)
    restored_from = models.PositiveIntegerField("Из какой версии", null=True, blank=True)
    changed_at = models.DateTimeField("Изменено")
    changed_by = models.ForeignKey(
        StaffMember,
        on_delete=models.PROTECT,
        related_name="macro_versions",
        verbose_name="Кто изменил",
    )

    class Meta:
        verbose_name = "Версия макроса"
        verbose_name_plural = "Версии макросов"
        base_manager_name = "objects"
        constraints = [
            models.UniqueConstraint(fields=["macro", "version"], name="macro_version_unique"),
        ]

    def audit_details(self, created: bool, changed: list[str]) -> dict[str, Any]:
        # Без названия и текста: в журнале нет содержимого (ADR-0003).
        return {"op": self.op, "macro": str(self.macro_id), "version": self.version}

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise AuditBypassError("Версию макроса не правят: сохраните новую")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Версию макроса не удаляют")
