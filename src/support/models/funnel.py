"""Даты этапов воронки и входы пользователей компаний (ADR-0012).

События продукта живут 90 дней (ADR-0011), а достигнутый этап и первый вход пользователя
должны остаться навсегда: поэтому они хранятся отдельно от событий.
"""

from __future__ import annotations

from django.db import models


class CompanyStage(models.Model):
    """Дата достижения этапа компанией. Этап 3 не хранится: это ``core_created_at`` компании.

    ``EVENTS`` пишет только задача пересчёта, и только раньше, чем было. ``MANUAL`` — ручная
    отметка (этапы 1–2), ``APPLICATION`` — этап 1 по связанной заявке (ADR-0015); их задача не
    трогает.
    """

    class Source(models.TextChoices):
        MANUAL = "manual", "Отметка руководителя"
        EVENTS = "events", "По событиям продукта"
        APPLICATION = "application", "По заявке"

    company_id = models.UUIDField()
    stage = models.PositiveSmallIntegerField()
    reached_at = models.DateTimeField()
    source = models.CharField(max_length=16, choices=Source.choices)
    set_by = models.ForeignKey(
        "support.StaffMember", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "этап компании"
        verbose_name_plural = "этапы компаний"
        constraints = [
            models.UniqueConstraint(fields=["company_id", "stage"], name="company_stage_unique")
        ]


class CompanyUserActivity(models.Model):
    """Первый и последний вход пользователя в компании, в том числе старше срока событий."""

    company_id = models.UUIDField()
    user_id = models.UUIDField()
    first_login_at = models.DateTimeField()
    last_login_at = models.DateTimeField()
    last_platform = models.CharField(max_length=16)

    class Meta:
        verbose_name = "входы пользователя в компании"
        verbose_name_plural = "входы пользователей в компаниях"
        constraints = [
            models.UniqueConstraint(
                fields=["company_id", "user_id"], name="company_user_activity_unique"
            )
        ]


class FunnelCursor(models.Model):
    """До какого ``received_at`` события уже учтены в этапах. Одна запись."""

    received_until = models.DateTimeField()

    class Meta:
        verbose_name = "курсор пересчёта этапов"
        verbose_name_plural = "курсор пересчёта этапов"
