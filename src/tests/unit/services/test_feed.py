"""Правила ленты: дубли сбоев об одном запросе (ADR-0011)."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest

from support.services.feed import without_duplicate_failures


@dataclass(frozen=True)
class Item:
    type: str
    request_id: UUID | None


REQUEST = uuid4()
DENIED = Item("permission_denied", REQUEST)
FAILED = Item("action_failed", REQUEST)


@pytest.mark.parametrize(
    "order", [(DENIED, FAILED), (FAILED, DENIED)], ids=["denied-first", "failed-first"]
)
def test_failure_of_the_same_request_gives_way_to_the_denial(order: tuple[Item, Item]) -> None:
    assert without_duplicate_failures(order) == [DENIED]


def test_failures_of_other_requests_stay() -> None:
    other = Item("action_failed", uuid4())
    no_request = Item("action_failed", None)
    client = Item("client_error", REQUEST)

    events = [DENIED, other, no_request, client]

    assert without_duplicate_failures(events) == events


def test_denial_without_request_hides_nothing() -> None:
    denied = Item("permission_denied", None)
    failed = Item("action_failed", None)

    assert without_duplicate_failures([denied, failed]) == [denied, failed]
