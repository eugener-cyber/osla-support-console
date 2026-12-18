"""Правила заявки: ИНН, переходы статусов, выбор ответственного (#105, ADR-0015)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import pytest

from support.services.applications import (
    ApplicationRuleError,
    ApplicationStatus,
    Candidate,
    check_open,
    check_transition,
    normalize_inn,
    pick_assignee,
    valid_inn,
)

S = ApplicationStatus
A, B, C = (UUID(int=n) for n in (1, 2, 3))
T1 = datetime(2026, 12, 1, 10, tzinfo=UTC)
T2 = datetime(2026, 12, 2, 10, tzinfo=UTC)


@pytest.mark.parametrize(
    "value", ["7707083893", "0274062111", "0012345602", "500100732259", "001234567887"]
)
def test_valid_inn(value: str) -> None:
    assert valid_inn(value)


@pytest.mark.parametrize(
    "value",
    [
        "7707083894",  # неверная контрольная цифра юрлица
        "500100732269",  # неверная первая контрольная цифра ИП
        "500100732258",  # неверная вторая контрольная цифра ИП
        "77070838",  # не та длина
        "77070838931",
        "770708389a",
        "７７０７０８３８９３",  # не ASCII-цифры
        "",
    ],
)
def test_invalid_inn(value: str) -> None:
    assert not valid_inn(value)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(" 7707 083893 ", "7707083893"), ("7707083894", None), ("", None), (None, None)],
)
def test_normalize_inn(raw: str | None, expected: str | None) -> None:
    assert normalize_inn(raw) == expected


@pytest.mark.parametrize(
    ("current", "target"),
    [(s, t) for s in (S.NEW, S.IN_WORK) for t in (S.REJECTED, S.DUPLICATE, S.SPAM, S.LINKED)]
    + [(S.NEW, S.IN_WORK)],
)
def test_allowed_transitions(current: S, target: S) -> None:
    check_transition(current, target)


def test_in_work_does_not_go_back_to_new() -> None:
    with pytest.raises(ApplicationRuleError, match="недопустим"):
        check_transition(S.IN_WORK, S.NEW)


@pytest.mark.parametrize("current", [S.REJECTED, S.DUPLICATE, S.SPAM, S.LINKED])
@pytest.mark.parametrize("target", list(S))
def test_closed_application_has_no_transitions(current: S, target: S) -> None:
    with pytest.raises(ApplicationRuleError, match="уже закрыта"):
        check_transition(current, target)


def test_check_open() -> None:
    check_open(S.IN_WORK)
    with pytest.raises(ApplicationRuleError):
        check_open(S.SPAM)


def test_lowest_load_wins() -> None:
    assert pick_assignee([Candidate(A, 3, None), Candidate(B, 1, T2)]) == B


def test_tie_goes_to_whoever_waited_longest_and_never_first() -> None:
    assert pick_assignee([Candidate(A, 1, T2), Candidate(B, 1, T1)]) == B
    assert pick_assignee([Candidate(A, 1, T1), Candidate(C, 1, None)]) == C


def test_full_tie_is_decided_by_id() -> None:
    assert pick_assignee([Candidate(B, 0, None), Candidate(A, 0, None)]) == A


def test_no_candidates_means_lead_queue() -> None:
    assert pick_assignee([]) is None
