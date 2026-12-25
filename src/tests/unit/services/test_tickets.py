"""Тесты правил обращения (support.services.tickets)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from support.services.business_time import CalendarDay
from support.services.tickets import (
    CLIENT_STATUSES,
    CLOSE_REASONS,
    FIRST_RESPONSE_NORMS,
    QueueEntry,
    TicketRuleError,
    TicketStatus,
    TicketType,
    UserReplyOutcome,
    after_hours_reply,
    check_operator_transition,
    check_rating,
    check_status_fields,
    client_status,
    due_after_type_change,
    first_response_due,
    incident_note,
    is_blocking,
    is_link_note,
    operator_reply_status,
    problem_note,
    queue_key,
    user_reply_outcome,
)
from tests.unit.services.helpers import exactly
from tests.unit.services.test_business_time import MSK, SCHEDULE, FakeCalendar

S = TicketStatus
REASON = CLOSE_REASONS[0]

# Полная таблица переходов оператора: (из, в) → разрешено ли.
ALLOWED = {
    (S.NEW, S.IN_PROGRESS), (S.NEW, S.WAITING_USER), (S.NEW, S.RESOLVED), (S.NEW, S.CLOSED),
    (S.IN_PROGRESS, S.WAITING_USER), (S.IN_PROGRESS, S.RESOLVED), (S.IN_PROGRESS, S.CLOSED),
    (S.WAITING_USER, S.IN_PROGRESS), (S.WAITING_USER, S.RESOLVED), (S.WAITING_USER, S.CLOSED),
    (S.RESOLVED, S.CLOSED),
    (S.NEW, S.WAITING_STAFF), (S.IN_PROGRESS, S.WAITING_STAFF), (S.WAITING_USER, S.WAITING_STAFF),
    (S.WAITING_STAFF, S.IN_PROGRESS), (S.WAITING_STAFF, S.RESOLVED), (S.WAITING_STAFF, S.CLOSED),
}  # fmt: skip


@pytest.mark.parametrize("current", list(S))
@pytest.mark.parametrize("target", list(S))
def test_operator_transition_table(current: S, target: S) -> None:
    reason = REASON if target in {S.RESOLVED, S.CLOSED} else None
    note = "Ждём инженера" if target is S.WAITING_STAFF else ""
    if (current, target) in ALLOWED:
        check_operator_transition(current, target, reason, note)
    else:
        with pytest.raises(TicketRuleError, match="Нельзя перевести"):
            check_operator_transition(current, target, reason, note)


@pytest.mark.parametrize(
    ("target", "note", "message"),
    [
        (S.WAITING_STAFF, "", "Укажите, кого или чего ждём"),
        (S.WAITING_STAFF, "   ", "Укажите, кого или чего ждём"),
        (S.WAITING_STAFF, "x" * 301, "Заметка — не длиннее 300 символов"),
        (S.WAITING_USER, "Ждём", "Заметка указывается только для «Ждём специалиста»"),
    ],
)
def test_waiting_note_rules(target: S, note: str, message: str) -> None:
    with pytest.raises(TicketRuleError, match=exactly(message)):
        check_operator_transition(S.IN_PROGRESS, target, None, note)


def test_client_sees_waiting_staff_as_in_progress() -> None:
    assert client_status("waiting_staff") == "in_progress"
    assert [client_status(s) for s in CLIENT_STATUSES] == list(CLIENT_STATUSES)
    assert operator_reply_status(S.WAITING_STAFF) is S.WAITING_STAFF
    assert user_reply_outcome(S.WAITING_STAFF).status is S.WAITING_STAFF


@pytest.mark.parametrize("reason", [None, "", "Просто так"])
def test_final_status_needs_a_listed_reason(reason: str | None) -> None:
    with pytest.raises(TicketRuleError, match=exactly("Укажите причину закрытия из списка")):
        check_operator_transition(S.IN_PROGRESS, S.RESOLVED, reason)


def test_reason_only_for_final_statuses() -> None:
    with pytest.raises(TicketRuleError, match="только при решении или закрытии"):
        check_operator_transition(S.NEW, S.IN_PROGRESS, REASON)


def test_close_reasons_are_the_approved_six() -> None:
    assert len(CLOSE_REASONS) == len(set(CLOSE_REASONS)) == 6


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        (S.NEW, UserReplyOutcome(S.NEW, reopened=False)),
        (S.IN_PROGRESS, UserReplyOutcome(S.IN_PROGRESS, reopened=False)),
        (S.WAITING_USER, UserReplyOutcome(S.IN_PROGRESS, reopened=False)),
        (S.RESOLVED, UserReplyOutcome(S.IN_PROGRESS, reopened=True)),
    ],
)
def test_user_reply_outcome(current: S, expected: UserReplyOutcome) -> None:
    assert user_reply_outcome(current) == expected


def test_user_cannot_reply_to_closed() -> None:
    with pytest.raises(TicketRuleError, match="в новом обращении"):
        user_reply_outcome(S.CLOSED)


@pytest.mark.parametrize(
    ("current", "expected"),
    [(S.NEW, S.IN_PROGRESS), (S.IN_PROGRESS, S.IN_PROGRESS), (S.WAITING_USER, S.WAITING_USER),
     (S.RESOLVED, S.RESOLVED)],
)  # fmt: skip
def test_operator_reply_status(current: S, expected: S) -> None:
    assert operator_reply_status(current) is expected


def test_operator_cannot_reply_to_closed() -> None:
    with pytest.raises(TicketRuleError, match="через контакт"):
        operator_reply_status(S.CLOSED)


@pytest.mark.parametrize("status", [S.RESOLVED, S.CLOSED])
@pytest.mark.parametrize("value", [1, 5])
def test_rating_after_resolution(status: S, value: int) -> None:
    check_rating(status, value)


@pytest.mark.parametrize("status", [S.NEW, S.IN_PROGRESS, S.WAITING_USER])
def test_rating_before_resolution_is_refused(status: S) -> None:
    with pytest.raises(TicketRuleError, match="только решённое или закрытое"):
        check_rating(status, 5)


@pytest.mark.parametrize("value", [0, 6, -1, True, 4.5, "5"])
def test_rating_must_be_1_to_5(value: object) -> None:
    with pytest.raises(TicketRuleError, match=exactly("Оценка — целое число от 1 до 5")):
        check_rating(S.CLOSED, value)  # type: ignore[arg-type]


def test_blocking_comes_from_type() -> None:
    assert [t for t in TicketType if is_blocking(t)] == [TicketType.BLOCKING]


def test_every_type_has_a_norm() -> None:
    assert set(FIRST_RESPONSE_NORMS) == set(TicketType)


# --- срок первого ответа -------------------------------------------------------------------

MONDAY_NOON = datetime(2026, 12, 14, 12, tzinfo=MSK)


@pytest.mark.parametrize(
    ("ticket_type", "expected"),
    [
        (TicketType.BLOCKING, datetime(2026, 12, 14, 13, tzinfo=MSK)),
        (TicketType.TECHNICAL, datetime(2026, 12, 14, 16, tzinfo=MSK)),
        (TicketType.PROPOSAL, datetime(2026, 12, 16, 12, tzinfo=MSK)),
    ],
)
def test_first_response_due_by_type(ticket_type: TicketType, expected: datetime) -> None:
    assert first_response_due(ticket_type, MONDAY_NOON, SCHEDULE, FakeCalendar()) == expected


def test_due_is_unknown_without_calendar() -> None:
    class Empty:
        def day(self, value: object) -> CalendarDay | None:
            return None

    assert first_response_due(TicketType.BLOCKING, MONDAY_NOON, SCHEDULE, Empty()) is None


def test_type_change_before_first_response_recomputes_from_creation() -> None:
    def due(t: TicketType, created: datetime) -> datetime | None:
        return first_response_due(t, created, SCHEDULE, FakeCalendar())

    old = due(TicketType.PROPOSAL, MONDAY_NOON)
    new = due_after_type_change(TicketType.BLOCKING, MONDAY_NOON, None, old, due)

    assert new == datetime(2026, 12, 14, 13, tzinfo=MSK)


def test_type_change_after_first_response_keeps_the_due() -> None:
    old = datetime(2026, 12, 16, 12, tzinfo=MSK)

    def never(t: TicketType, created: datetime) -> datetime | None:
        raise AssertionError("срок не пересчитывается после ответа")

    kept = due_after_type_change(TicketType.BLOCKING, MONDAY_NOON, MONDAY_NOON, old, never)

    assert kept == old


# --- очередь -------------------------------------------------------------------------------

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


def entry(
    *, night: bool = False, due: int | None = 60, responded: bool = False, age: int = 0
) -> QueueEntry:
    created = NOW - timedelta(minutes=120 + age)
    return QueueEntry(
        arrived_after_hours=night,
        created_at=created,
        due_at=None if due is None else NOW + timedelta(minutes=due),
        responded_at=created + timedelta(minutes=1) if responded else None,
    )


def test_queue_order() -> None:
    items = {
        "ночное без ответа": entry(night=True, due=300),
        "ночное с ответом": entry(night=True, due=-30, responded=True),
        "просрочено": entry(due=-10),
        "срок скоро": entry(due=5),
        "срок позже": entry(due=50),
        "срок не рассчитан": entry(due=None),
    }

    ordered = sorted(items, key=lambda name: queue_key(items[name], NOW))

    assert ordered == [
        "ночное без ответа",
        "просрочено",
        "ночное с ответом",
        "срок скоро",
        "срок позже",
        "срок не рассчитан",
    ]


def test_queue_ties_go_by_creation() -> None:
    older, newer = entry(due=None, age=30), entry(due=None)

    assert queue_key(older, NOW) < queue_key(newer, NOW)


def test_overdue_starts_exactly_at_due() -> None:
    assert queue_key(entry(due=0), NOW)[2] == 0


def test_done_tickets_go_after_open_ones() -> None:
    done = QueueEntry(
        arrived_after_hours=True, created_at=NOW, due_at=NOW - timedelta(hours=1),
        responded_at=None, done=True,
    )  # fmt: skip

    assert queue_key(entry(due=None), NOW) < queue_key(done, NOW)


def test_after_hours_reply_names_the_start_of_work() -> None:
    text = after_hours_reply(datetime(2027, 1, 11, 10, tzinfo=MSK))

    assert text.endswith("ответим 11.01.2027 с 10:00 (MSK).")
    assert after_hours_reply(None).endswith("ответим в ближайшее рабочее время.")


class TestCheckStatusFields:
    """Поля формы смены статуса без текущего статуса (#267)."""

    def test_final_with_reason_passes(self) -> None:
        check_status_fields(TicketStatus.RESOLVED, CLOSE_REASONS[0])

    def test_waiting_staff_with_note_passes(self) -> None:
        check_status_fields(TicketStatus.WAITING_STAFF, None, "Ждём инженера")

    @pytest.mark.parametrize(
        ("target", "reason", "note", "message"),
        [
            (TicketStatus.CLOSED, None, "", "Укажите причину"),
            (TicketStatus.CLOSED, "Своя причина", "", "Укажите причину"),
            (TicketStatus.IN_PROGRESS, CLOSE_REASONS[0], "", "Причина указывается только"),
            (TicketStatus.WAITING_STAFF, None, "  ", "Укажите, кого"),
            (TicketStatus.IN_PROGRESS, None, "заметка", "Заметка указывается только"),
        ],
    )
    def test_rejects_mismatched_fields(
        self, target: TicketStatus, reason: str | None, note: str, message: str
    ) -> None:
        with pytest.raises(TicketRuleError, match=message):
            check_status_fields(target, reason, note)


class TestIsLinkNote:
    @pytest.mark.parametrize("note", [problem_note(4), incident_note(12)])
    def test_recognizes_notes_written_by_linking(self, note: str) -> None:
        assert is_link_note(note)

    @pytest.mark.parametrize(
        "note", ["", "Ждём бухгалтерию", "Проблема P-4: ждём ответ", "Проблема"]
    )
    def test_keeps_staff_notes(self, note: str) -> None:
        assert not is_link_note(note)
