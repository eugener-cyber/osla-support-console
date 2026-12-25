"""История правил «тип обращения → очередь» (#285, ADR-0025)."""

from __future__ import annotations

from typing import Any, ClassVar, NoReturn

from django.core.exceptions import ValidationError
from django.db import models

from support.models.audit import AuditAction, AuditBypassError
from support.models.staff import JournaledModel, JournaledQuerySet, StaffMember
from support.services.routing import RoutingError, check_routes


class TicketRoutingChange(JournaledModel):
    """Новая версия правил «тип → очередь» от руководителя или администратора.

    Только добавление: версию не правят и не удаляют ни здесь, ни в БД (триггер). Действует
    последняя версия, на обращения, созданные после изменения.
    """

    audit_action: ClassVar[AuditAction] = AuditAction.TICKET_ROUTING_CHANGED
    objects = JournaledQuerySet["TicketRoutingChange"].as_manager()

    version = models.PositiveIntegerField("Версия", unique=True)
    routes = models.JSONField("Правила: тип → очередь")
    changed_at = models.DateTimeField("Изменено")
    changed_by = models.ForeignKey(
        StaffMember,
        on_delete=models.PROTECT,
        related_name="ticket_routing_changes",
        verbose_name="Кто изменил",
    )

    class Meta:
        verbose_name = "Изменение правил очередей"
        verbose_name_plural = "Изменения правил очередей"
        base_manager_name = "objects"

    def clean(self) -> None:
        # Неверный набор не записывается никаким путём (ревью плана #285, N3).
        try:
            check_routes(self.routes if isinstance(self.routes, dict) else {})
        except RoutingError as error:
            raise ValidationError({"routes": str(error)}) from None

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise AuditBypassError("Правила очередей не правят: сохраните новые")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Правила очередей не удаляют: сохраните новые")
