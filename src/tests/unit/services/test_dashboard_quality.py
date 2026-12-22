"""Показатели качества дашборда по истории обращений (#227)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from support.services.dashboard import Period
from support.services.dashboard_quality import Change, TicketHistory, quality

NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)
PERIOD = Period.ending(NOW)
BEFORE = PERIOD.since - timedelta(days=5)  # до периода
START = PERIOD.since - timedelta(days=10)  # начало истории


def day(n: int, hour: int = 10) -> datetime:
    """``n``-й день периода."""
    return PERIOD.since + timedelta(days=n, hours=hour)


def status(at: datetime, before: str, after: str) -> Change:
    return Change(at, "status", before, after)


def ticket(
    created: datetime, current: str = "in_progress", *changes: Change, section: str | None = None
) -> TicketHistory:
    return TicketHistory(created, current, (section, section.upper()) if section else None, changes)


def minutes(start: datetime, end: datetime) -> int:
    return int((end - start).total_seconds() // 60)


def run(*tickets: TicketHistory, since: datetime | None = START) -> dict:  # type: ignore[type-arg]
    return quality(tickets, PERIOD, since, minutes)


def test_empty_period_gives_dashes_not_zero_division() -> None:
    body = run()
    assert body["resolutionMedianMinutes"] is None
    assert body["handedOver"] == {"count": 0, "total": 0}
    assert body["reopened"] == {"count": 0, "total": 0}
    assert body["backlogNow"] == body["backlogAtStart"] == 0
    assert body["sections"] == [] and body["noSection"] == 0


def test_history_not_covering_period_hides_history_metrics() -> None:
    late = PERIOD.since + timedelta(days=1)
    for since in (None, late):
        body = run(ticket(day(2), "new", section="disk"), since=since)
        assert body["historySince"] == (since.isoformat() if since else None)
        assert body["resolutionMedianMinutes"] is None
        assert body["handedOver"] is body["reopened"] is body["backlogAtStart"] is None
        # Без истории считаются только текущая очередь и разделы.
        assert body["backlogNow"] == 1
        assert body["sections"] == [{"code": "disk", "name": "DISK", "count": 1}]


def test_resolution_median_takes_first_resolution_in_period() -> None:
    first = ticket(day(1), "resolved", status(day(1, 12), "new", "resolved"))  # 120 мин
    # Решено, открыто снова, решено ещё раз: считается первое решение — 60 минут.
    again = ticket(
        day(2),
        "resolved",
        status(day(2, 11), "in_progress", "resolved"),
        status(day(3), "resolved", "in_progress"),
        status(day(4), "in_progress", "resolved"),
    )
    earlier = ticket(BEFORE, "resolved", status(BEFORE, "new", "resolved"))  # вне периода
    old = ticket(START - timedelta(days=1), "resolved", status(day(1), "new", "resolved"))
    gap = ticket(day(5), "resolved", status(day(5, 11), "new", "resolved"))
    body = quality(
        [first, again, earlier, old, gap],
        PERIOD,
        START,
        lambda a, b: None if a == day(5) else minutes(a, b),
    )
    # Создано до истории — не входит; без календаря — тоже.
    assert body["resolutionMedianMinutes"] == 90


def test_handed_over_share_of_created_in_period() -> None:
    waited = ticket(day(1), "in_progress", status(day(1, 11), "new", "waiting_staff"))
    linked = ticket(day(2), "waiting_staff", Change(day(2, 11), "problem", "", "P-1"))
    plain = ticket(day(3))
    older = ticket(BEFORE, "waiting_staff", status(day(1), "new", "waiting_staff"))
    assert run(waited, linked, plain, older)["handedOver"] == {"count": 2, "total": 3}


def test_reopened_share_of_resolved_in_period() -> None:
    reopened = ticket(
        BEFORE,
        "in_progress",
        status(day(1), "in_progress", "resolved"),
        status(day(2), "resolved", "in_progress"),
    )
    kept = ticket(
        day(1), "closed", status(day(2), "new", "resolved"), status(day(3), "resolved", "closed")
    )
    # Открыто снова до решения в периоде — не повторное открытие после него.
    earlier = ticket(
        BEFORE,
        "resolved",
        status(BEFORE, "new", "resolved"),
        status(BEFORE + timedelta(hours=1), "resolved", "in_progress"),
        status(day(4), "in_progress", "resolved"),
    )
    assert run(reopened, kept, earlier)["reopened"] == {"count": 1, "total": 3}


def test_backlog_now_and_at_start_from_history() -> None:
    open_both = ticket(BEFORE, "in_progress")
    closed_since = ticket(BEFORE, "resolved", status(day(1), "in_progress", "resolved"))
    closed_before = ticket(BEFORE, "closed", status(BEFORE, "new", "closed"))
    reopened_since = ticket(BEFORE, "in_progress", status(day(1), "resolved", "in_progress"))
    new_in_period = ticket(day(1), "new")
    body = run(open_both, closed_since, closed_before, reopened_since, new_in_period)
    assert body["backlogNow"] == 3
    assert body["backlogAtStart"] == 2


def test_top_sections_and_no_section_apart() -> None:
    created = [ticket(day(1), section=code) for code in "aabbbcdefg"] + [ticket(day(1))]
    body = run(*created, ticket(BEFORE, section="z"))
    assert [(row["code"], row["count"]) for row in body["sections"]] == [
        ("b", 3), ("a", 2), ("c", 1), ("d", 1), ("e", 1)
    ]  # fmt: skip
    assert body["noSection"] == 1
