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
    {TicketQueue.TECHNICAL: StaffRole.ENGINEER}
)
"""Роль исполнителей очереди; у ``owner`` роли нет — исполнитель по закреплению компании."""
