"""Очереди обращений и правило «тип → очередь» (#285, ADR-0025).

Чистые данные без БД: выбор исполнителя в очереди — ``route`` в ``support.tickets``.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from support.services.tickets import TicketType
from support.services.visibility import StaffRole


class TicketQueue(StrEnum):
    """Кому по правилу достаётся обращение."""

    OWNER = "owner"  # аккаунт-менеджер компании (``assignee_for``)
    TECHNICAL = "technical"
    COMMERCIAL = "commercial"


DEFAULT_ROUTES: Final[Mapping[TicketType, TicketQueue]] = MappingProxyType(
    {
        TicketType.BLOCKING: TicketQueue.TECHNICAL,
        TicketType.TECHNICAL: TicketQueue.TECHNICAL,
        TicketType.CONSULTATION: TicketQueue.OWNER,
        TicketType.PROPOSAL: TicketQueue.OWNER,
        # Решение Архитектора 24.12.2026: до роли «Коммерческий специалист» (П3) — аккаунт-менеджеру.
        TicketType.COMMERCIAL: TicketQueue.OWNER,
    }
)
"""Правила по умолчанию; история изменений — П1б."""

QUEUE_ROLES: Final[Mapping[TicketQueue, StaffRole]] = MappingProxyType(
    {TicketQueue.TECHNICAL: StaffRole.ENGINEER, TicketQueue.COMMERCIAL: StaffRole.COMMERCIAL}
)
"""Роль исполнителей очереди; у ``owner`` роли нет — исполнитель по закреплению компании."""


class RoutingError(ValueError):
    """Правила «тип → очередь» нельзя принять: текст объясняет почему."""


def check_routes(routes: Mapping[str, str]) -> dict[TicketType, TicketQueue]:
    """Правила с экрана или из базы → перечисления. Каждый тип ровно один раз; у каждой очереди
    есть исполнитель — по закреплению (``owner``) или по роли из ``QUEUE_ROLES`` (#285)."""
    if set(routes) != {t.value for t in TicketType}:
        raise RoutingError("Укажите очередь для каждого типа обращения")
    checked: dict[TicketType, TicketQueue] = {}
    for kind, queue in routes.items():
        try:
            target = TicketQueue(queue)
        except ValueError:
            raise RoutingError(f"Неизвестная очередь: {queue}") from None
        checked[TicketType(kind)] = target
    return checked
