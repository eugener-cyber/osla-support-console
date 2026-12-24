"""Правила «тип → очередь» по умолчанию (#285, ADR-0025)."""

from __future__ import annotations

from support.services.routing import DEFAULT_ROUTES, QUEUE_ROLES, TicketQueue
from support.services.tickets import TicketType
from support.services.visibility import StaffRole


def test_every_ticket_type_has_a_queue() -> None:
    assert set(DEFAULT_ROUTES) == set(TicketType)


def test_default_routes() -> None:
    assert dict(DEFAULT_ROUTES) == {
        TicketType.BLOCKING: TicketQueue.TECHNICAL,
        TicketType.TECHNICAL: TicketQueue.TECHNICAL,
        TicketType.CONSULTATION: TicketQueue.OWNER,
        TicketType.PROPOSAL: TicketQueue.OWNER,
        TicketType.COMMERCIAL: TicketQueue.OWNER,  # до П3, решение Архитектора 24.12.2026
    }


def test_every_routed_queue_except_owner_has_a_role() -> None:
    routed = set(DEFAULT_ROUTES.values()) - {TicketQueue.OWNER}

    assert routed <= set(QUEUE_ROLES) and QUEUE_ROLES[TicketQueue.TECHNICAL] is StaffRole.ENGINEER
