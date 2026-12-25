"""Модули консоли, которые включает администратор (#193, ADR-0018)."""

from __future__ import annotations

from django.db import models

from support.models.staff import StaffMember


class ModuleKey(models.TextChoices):
    """Модули консоли с выключателем. Пока один: «Продажи (CRM)»."""

    CRM = "crm", "Продажи (CRM)"


class ConsoleModule(models.Model):
    """Состояние модуля. Строки создаёт миграция; изменение пишется в журнал (``modules.toggle``)."""

    key = models.CharField("Модуль", max_length=32, primary_key=True, choices=ModuleKey.choices)
    enabled = models.BooleanField("Включён", default=False)
    changed_at = models.DateTimeField("Изменено", null=True, blank=True)
    changed_by = models.ForeignKey(
        StaffMember,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Кто изменил",
    )

    class Meta:
        verbose_name = "Модуль SupDesk"
        verbose_name_plural = "Модули SupDesk"
        ordering = ["key"]

    def __str__(self) -> str:
        return self.get_key_display()
