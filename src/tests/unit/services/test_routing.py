"""Правила «тип → очередь» по умолчанию (#285, ADR-0025)."""

from __future__ import annotations

import pytest

from support.services.routing import (
    DEFAULT_ROUTES,
    QUEUE_ROLES,
    RoutingError,
    TicketQueue,
    check_routes,
)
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


# --- проверка правил с экрана и из базы ----------------------------------------------------

ALL = {t.value: TicketQueue.OWNER.value for t in TicketType}


def test_check_routes_converts_strings() -> None:
    checked = check_routes(ALL | {"proposal": "technical"})

    assert checked[TicketType.PROPOSAL] is TicketQueue.TECHNICAL
    assert checked[TicketType.CONSULTATION] is TicketQueue.OWNER


def test_every_queue_has_a_role_or_owner() -> None:
    assert set(QUEUE_ROLES) | {TicketQueue.OWNER} == set(TicketQueue)
    assert check_routes(ALL | {"commercial": "commercial"})[TicketType.COMMERCIAL] is (
        TicketQueue.COMMERCIAL
    )


@pytest.mark.parametrize(
    ("routes", "message"),
    [
        ({k: v for k, v in ALL.items() if k != "proposal"}, "каждого типа"),
        (ALL | {"spam": "owner"}, "каждого типа"),
        (ALL | {"technical": "night"}, "Неизвестная очередь"),
    ],
    ids=["missing", "extra", "unknown"],
)
def test_check_routes_refuses(routes: dict[str, str], message: str) -> None:
    with pytest.raises(RoutingError, match=message):
        check_routes(routes)


@pytest.mark.parametrize("queue", [TicketQueue.OWNER, TicketQueue.TECHNICAL])
def test_any_type_may_go_to_owner_or_technical(queue: TicketQueue) -> None:
    assert set(check_routes(dict.fromkeys(ALL, queue.value)).values()) == {queue}
