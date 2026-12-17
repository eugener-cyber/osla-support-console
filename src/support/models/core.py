"""Копия данных Core для экранов консоли (WP4, ADR-0007).

Копия — только для чтения: её меняет одна синхронизация (``support.core.sync``). Ключ каждой
записи — идентификатор Core. Пропавшая в Core запись не удаляется, а получает ``removed_at``: на
компании ссылаются закрепления, обращения и журнал. ``created_at``/``updated_at`` из ``BaseModel`` —
когда запись создана и последний раз сверена в консоли; ``core_*`` — даты самого Core.
"""

from __future__ import annotations

from asu_s_sdk.utils.django.models.base import BaseModel
from django.db import models


class ClientCompany(BaseModel):
    """Компания-клиент (``Company`` Core) и её ИНН из основной организации."""

    class Type(models.TextChoices):
        CUSTOMER = "CUSTOMER", "Заказчик"
        CONSTRUCTION_CONTROL = "CONSTRUCTION_CONTROL", "Стройконтроль"
        CONTRACTOR = "CONTRACTOR", "Подрядчик"

    name = models.CharField(max_length=255)
    type = models.CharField(max_length=32, choices=Type.choices)
    inn = models.CharField(max_length=12, null=True, blank=True)
    main_organization_id = models.UUIDField(null=True, blank=True)
    core_created_at = models.DateTimeField()
    core_updated_at = models.DateTimeField()
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "компания-клиент"
        verbose_name_plural = "компании-клиенты"

    def __str__(self) -> str:
        return self.name


class ClientUser(BaseModel):
    """Пользователь платформы, состоящий хотя бы в одной компании. Только ФИО и почта."""

    full_name = models.CharField(max_length=767)
    email = models.EmailField()
    is_active = models.BooleanField()
    is_blocked = models.BooleanField()
    core_created_at = models.DateTimeField()
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "пользователь клиента"
        verbose_name_plural = "пользователи клиентов"

    def __str__(self) -> str:
        return self.full_name


class CompanyMembership(BaseModel):
    """Членство пользователя в компании (``CompanyUser`` Core).

    ``company_id`` — без внешнего ключа: события приходят в любом порядке, и пользователь может
    оказаться в консоли раньше своей компании.
    """

    class Type(models.TextChoices):
        USER = "USER", "Пользователь"
        PUBLIC_USER = "PUBLIC_USER", "Внешний пользователь"

    company_id = models.UUIDField(db_index=True)
    user = models.ForeignKey(ClientUser, on_delete=models.PROTECT, related_name="memberships")
    type = models.CharField(max_length=16, choices=Type.choices)
    core_created_at = models.DateTimeField()
    core_updated_at = models.DateTimeField()
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "членство в компании"
        verbose_name_plural = "членства в компаниях"
