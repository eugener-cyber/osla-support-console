"""Правила «тип обращения → очередь» с историей изменений (#285, ADR-0025).

По образцу рабочих часов (``support.work_hours``): правила меняют руководитель и администратор,
новые правила действуют на обращения, созданные после изменения. До первого изменения —
``DEFAULT_ROUTES``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from django.db import connection, transaction
from django.utils import timezone

from support.audit import acting_as
from support.models import StaffMember, TicketRoutingChange
from support.services.routing import DEFAULT_ROUTES, TicketQueue, check_routes
from support.services.tickets import TicketType
from support.services.visibility import StaffRole
from support.work_hours import NotAllowedError

ROUTING_RULES_LOCK = 0x05A11C4B
"""Ключ ``pg_advisory_xact_lock`` смены правил очередей; выбор исполнителя — ``ROUTING_LOCK``."""


@dataclass(frozen=True, slots=True)
class CurrentRules:
    """Действующие правила и последнее изменение (``None`` — правила по умолчанию)."""

    routes: Mapping[TicketType, TicketQueue]
    last: TicketRoutingChange | None


def _last_change() -> TicketRoutingChange | None:
    return TicketRoutingChange.objects.select_related("changed_by").order_by("-version").first()


def current_rules() -> CurrentRules:
    last = _last_change()
    # Строки из JSON — в перечисления; неполная версия — RoutingError, без подмены (N1).
    return CurrentRules(check_routes(last.routes) if last else DEFAULT_ROUTES, last)


def current_routes() -> Mapping[TicketType, TicketQueue]:
    return current_rules().routes


def change_routes(
    actor: StaffMember, routes: Mapping[str, str], now: datetime | None = None
) -> TicketRoutingChange | None:
    """Сохранить новые правила. Те же правила, что сейчас, — ``None``, без записи."""
    checked = check_routes(routes)
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [ROUTING_RULES_LOCK])
        # Роль и блокировка — по базе под замком, а не по объекту запроса (как в work_hours).
        fresh = StaffMember.objects.filter(
            pk=actor.pk, role__in=(StaffRole.LEAD, StaffRole.ADMIN), is_blocked=False
        ).first()
        if fresh is None:
            raise NotAllowedError("Правила очередей меняют руководитель и администратор")
        stored = {kind.value: queue.value for kind, queue in checked.items()}
        # Прежняя версия сравнивается как есть, без проверки: иначе испорченную не заменить.
        last = _last_change()
        if (last.routes if last else DEFAULT_ROUTES) == stored:
            return None
        change = TicketRoutingChange(
            version=last.version + 1 if last else 1,
            routes=stored,
            changed_at=now or timezone.now(),
            changed_by=fresh,
        )
        with acting_as(fresh):
            change.save()
        return change
