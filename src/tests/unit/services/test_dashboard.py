"""Тесты правил показателей дашборда (support.services.dashboard)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from support.services.dashboard import (
    PERIOD,
    AssignmentSpan,
    Period,
    Reaction,
    median,
    owner_at,
    reaction,
)
from tests.unit.services.helpers import NoOffset

NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)


def test_period_is_half_open_last_30_days() -> None:
    period = Period.ending(NOW)

    assert PERIOD == timedelta(days=30)
    assert NOW in period
    assert NOW - PERIOD not in period
    assert NOW - PERIOD + timedelta(microseconds=1) in period
    assert NOW + timedelta(microseconds=1) not in period
    assert None not in period


def test_period_needs_time_zone() -> None:
    with pytest.raises(ValueError, match="часовым поясом"):
        Period.ending(datetime(2026, 12, 18, 12, tzinfo=NoOffset()))


@pytest.mark.parametrize(
    ("values", "expected"),
    [([], None), ([7], 7), ([30, 10, 20], 20), ([10, 40], 25), ([10, 11], 10), ([4, 1, 3, 2], 2)],
    ids=["empty", "one", "odd", "even", "even-rounds-down", "even-unsorted"],
)
def test_median_of_minutes(values: list[int], expected: int | None) -> None:
    assert median(values) == expected


def test_owner_at_follows_half_open_spans() -> None:
    company, other, first, second = uuid4(), uuid4(), uuid4(), uuid4()
    switch = NOW - timedelta(days=5)
    spans = [
        AssignmentSpan(company, first, NOW - timedelta(days=20), switch),
        AssignmentSpan(company, second, switch, None),
        AssignmentSpan(other, first, NOW - timedelta(days=20), None),
    ]

    assert owner_at(spans, company, NOW - timedelta(days=21)) is None
    assert owner_at(spans, company, switch - timedelta(seconds=1)) == first
    assert owner_at(spans, company, switch) == second
    assert owner_at(spans, company, NOW + timedelta(days=365)) == second
    assert owner_at(spans, uuid4(), NOW) is None


def test_reaction_counts_contact_inside_window_only() -> None:
    stuck_at, window_end = NOW - timedelta(days=4), NOW - timedelta(days=2)

    assert reaction(stuck_at, window_end, [stuck_at], NOW) is Reaction.REACTED
    assert reaction(stuck_at, window_end, [window_end], NOW) is Reaction.REACTED
    assert reaction(stuck_at, window_end, [stuck_at - timedelta(seconds=1)], NOW) is (
        Reaction.MISSED
    )
    assert reaction(stuck_at, window_end, [window_end + timedelta(seconds=1)], NOW) is (
        Reaction.MISSED
    )
    assert reaction(stuck_at, window_end, [], window_end) is Reaction.MISSED


def test_open_window_without_contact_is_pending() -> None:
    stuck_at = NOW - timedelta(hours=1)

    assert reaction(stuck_at, NOW + timedelta(days=1), [], NOW) is Reaction.PENDING
    assert reaction(stuck_at, NOW + timedelta(days=1), [NOW], NOW) is Reaction.REACTED
