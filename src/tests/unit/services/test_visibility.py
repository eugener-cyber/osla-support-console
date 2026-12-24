"""Тесты области видимости сотрудника (support.services.visibility)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, tzinfo
from uuid import UUID, uuid4

import pytest

from support.services.tickets import TicketStatus
from support.services.visibility import (
    ALL_COMPANIES,
    NOTHING,
    Assignment,
    Escalation,
    OpenTicket,
    Staff,
    StaffRole,
    Substitution,
    can_see,
    own_tickets,
    visible_access,
    visible_companies,
)

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
SECOND = timedelta(seconds=1)

A, B, C = uuid4(), uuid4(), uuid4()  # компании


def staff(role: StaffRole, *, blocked: bool = False) -> Staff:
    return Staff(id=uuid4(), role=role, is_blocked=blocked)


def assign(
    company: UUID,
    operator: Staff,
    starts: datetime = NOW - HOUR,
    ends: datetime | None = None,
) -> Assignment:
    return Assignment(company, operator.id, starts, ends)


def substitute(
    absent: Staff, sub: Staff, starts: datetime = NOW - HOUR, ends: datetime = NOW + HOUR
) -> Substitution:
    return Substitution(absent.id, sub.id, starts, ends)


def escalate(
    company: UUID,
    engineer: Staff,
    opened: datetime = NOW - HOUR,
    due: datetime = NOW + HOUR,
    closed: datetime | None = None,
) -> Escalation:
    return Escalation(company, engineer.id, opened, due, closed)


# --- роли ---------------------------------------------------------------------------------


def test_operator_sees_only_own_assignments() -> None:
    me, other = staff(StaffRole.OPERATOR), staff(StaffRole.OPERATOR)

    scope = visible_companies(me, NOW, [assign(A, me), assign(B, other)])

    assert scope == frozenset({A})
    assert can_see(scope, A) and not can_see(scope, B)


def test_operator_without_assignments_sees_nothing() -> None:
    assert visible_companies(staff(StaffRole.OPERATOR), NOW) == NOTHING


def test_lead_sees_all_companies() -> None:
    scope = visible_companies(staff(StaffRole.LEAD), NOW)

    assert scope is ALL_COMPANIES
    assert can_see(scope, uuid4())


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.AUDITOR])
def test_admin_and_auditor_see_no_company_data(role: StaffRole) -> None:
    person = staff(role)
    # Даже если записи по ошибке указывают на них, роль сильнее записей.
    records = dict(
        assignments=[Assignment(A, person.id, NOW - HOUR, None)],
        escalations=[Escalation(B, person.id, NOW - HOUR, NOW + HOUR, None)],
    )

    assert visible_companies(person, NOW, **records) == NOTHING  # type: ignore[arg-type]


@pytest.mark.parametrize("role", list(StaffRole))
def test_only_lead_gets_all_companies(role: StaffRole) -> None:
    scope = visible_companies(staff(role), NOW)

    assert (scope is ALL_COMPANIES) == (role is StaffRole.LEAD)


@pytest.mark.parametrize("role", list(StaffRole))
def test_blocked_staff_sees_nothing_whatever_the_role(role: StaffRole) -> None:
    person = staff(role, blocked=True)

    scope = visible_companies(
        person,
        NOW,
        assignments=[Assignment(A, person.id, NOW - HOUR, None)],
        escalations=[Escalation(B, person.id, NOW - HOUR, NOW + HOUR, None)],
    )

    assert scope == NOTHING
    assert not can_see(scope, A)


# --- периоды закрепления -------------------------------------------------------------------


def test_assignment_visible_from_its_exact_start() -> None:
    me = staff(StaffRole.OPERATOR)

    assert visible_companies(me, NOW, [assign(A, me, starts=NOW)]) == frozenset({A})


def test_assignment_not_visible_before_start() -> None:
    me = staff(StaffRole.OPERATOR)

    assert visible_companies(me, NOW, [assign(A, me, starts=NOW + SECOND)]) == NOTHING


def test_assignment_visible_a_second_before_end() -> None:
    me = staff(StaffRole.OPERATOR)

    assert visible_companies(me, NOW, [assign(A, me, ends=NOW + SECOND)]) == frozenset({A})


def test_assignment_not_visible_at_its_exact_end() -> None:
    me = staff(StaffRole.OPERATOR)

    assert visible_companies(me, NOW, [assign(A, me, ends=NOW)]) == NOTHING


def test_open_ended_assignment_stays_visible() -> None:
    me = staff(StaffRole.OPERATOR)
    long_ago = NOW - timedelta(days=400)

    assert visible_companies(me, NOW, [assign(A, me, starts=long_ago)]) == frozenset({A})


# --- замещения -----------------------------------------------------------------------------


def test_substitute_sees_absent_operators_companies_during_period() -> None:
    me, absent = staff(StaffRole.OPERATOR), staff(StaffRole.OPERATOR)

    scope = visible_companies(me, NOW, [assign(A, me), assign(B, absent)], [substitute(absent, me)])

    assert scope == frozenset({A, B})


def test_absent_operator_keeps_own_companies() -> None:
    me, absent = staff(StaffRole.OPERATOR), staff(StaffRole.OPERATOR)

    assert visible_companies(
        absent, NOW, [assign(B, absent)], [substitute(absent, me)]
    ) == frozenset({B})


@pytest.mark.parametrize(
    ("starts", "ends"),
    [(NOW + SECOND, NOW + HOUR), (NOW - HOUR, NOW)],
    ids=["not-started", "ended"],
)
def test_substitution_outside_period_gives_nothing(starts: datetime, ends: datetime) -> None:
    me, absent = staff(StaffRole.OPERATOR), staff(StaffRole.OPERATOR)

    scope = visible_companies(me, NOW, [assign(B, absent)], [substitute(absent, me, starts, ends)])

    assert scope == NOTHING


def test_substitution_is_not_transitive() -> None:
    me, middle, absent = (staff(StaffRole.OPERATOR) for _ in range(3))

    scope = visible_companies(
        me,
        NOW,
        [assign(B, middle), assign(C, absent)],
        [substitute(middle, me), substitute(absent, middle)],
    )

    assert scope == frozenset({B})


def test_substitution_gives_only_currently_assigned_companies() -> None:
    me, absent = staff(StaffRole.OPERATOR), staff(StaffRole.OPERATOR)

    scope = visible_companies(
        me, NOW, [assign(B, absent, ends=NOW - SECOND)], [substitute(absent, me)]
    )

    assert scope == NOTHING


def test_substitution_does_not_help_non_operator() -> None:
    engineer, absent = staff(StaffRole.ENGINEER), staff(StaffRole.OPERATOR)

    scope = visible_companies(engineer, NOW, [assign(B, absent)], [substitute(absent, engineer)])

    assert scope == NOTHING


# --- эскалации L3 --------------------------------------------------------------------------


def test_engineer_sees_open_escalation() -> None:
    me = staff(StaffRole.ENGINEER)

    scope = visible_companies(
        me, NOW, escalations=[escalate(A, me), escalate(B, staff(StaffRole.ENGINEER))]
    )

    assert scope == frozenset({A})


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(opened=NOW + SECOND),
        dict(due=NOW),
        dict(due=NOW - HOUR, opened=NOW - 2 * HOUR),
        dict(closed=NOW),
        dict(closed=NOW - SECOND),
    ],
    ids=["future", "due-now", "overdue", "closed-now", "closed"],
)
def test_engineer_loses_escalation_outside_its_term(kwargs: dict[str, datetime]) -> None:
    me = staff(StaffRole.ENGINEER)

    assert visible_companies(me, NOW, escalations=[escalate(A, me, **kwargs)]) == NOTHING


def test_escalation_visible_from_exact_opening_until_closing() -> None:
    me = staff(StaffRole.ENGINEER)

    scope = visible_companies(
        me, NOW, escalations=[escalate(A, me, opened=NOW, closed=NOW + SECOND)]
    )

    assert scope == frozenset({A})


def test_engineer_assignments_give_nothing() -> None:
    me = staff(StaffRole.ENGINEER)

    assert visible_companies(me, NOW, [Assignment(A, me.id, NOW - HOUR, None)]) == NOTHING


def test_operator_escalations_give_nothing() -> None:
    me = staff(StaffRole.OPERATOR)

    assert (
        visible_companies(me, NOW, escalations=[Escalation(A, me.id, NOW - HOUR, NOW + HOUR, None)])
        == NOTHING
    )


# --- доступ по обращению (#285) ------------------------------------------------------------


def ticket(
    company: UUID,
    assignee: Staff,
    number: int = 1,
    status: TicketStatus = TicketStatus.IN_PROGRESS,
) -> OpenTicket:
    return OpenTicket(
        id=uuid4(), company_id=company, assignee_id=assignee.id, number=number, status=status
    )


def test_engineer_sees_company_of_open_ticket_and_basis() -> None:
    me = staff(StaffRole.ENGINEER)

    access = visible_access(me, NOW, open_tickets=[ticket(A, me, 7), ticket(A, me, 3)])

    assert access.scope == frozenset({A})
    assert access.by_tickets == {A: (3, 7)}


@pytest.mark.parametrize("status", [TicketStatus.RESOLVED, TicketStatus.CLOSED])
def test_final_ticket_gives_nothing(status: TicketStatus) -> None:
    me = staff(StaffRole.ENGINEER)

    access = visible_access(me, NOW, open_tickets=[ticket(A, me, status=status)])

    assert access.scope == NOTHING and access.by_tickets == {}


@pytest.mark.parametrize(
    "status", [TicketStatus.NEW, TicketStatus.WAITING_USER, TicketStatus.WAITING_STAFF]
)
def test_waiting_ticket_still_gives_access(status: TicketStatus) -> None:
    me = staff(StaffRole.ENGINEER)

    assert visible_access(me, NOW, open_tickets=[ticket(A, me, status=status)]).scope == frozenset(
        {A}
    )


def test_ticket_of_other_engineer_gives_nothing() -> None:
    me, other = staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER)

    assert visible_access(me, NOW, open_tickets=[ticket(A, other)]).scope == NOTHING


def test_escalation_and_ticket_together_have_no_ticket_basis() -> None:
    me = staff(StaffRole.ENGINEER)

    access = visible_access(
        me, NOW, escalations=[escalate(A, me)], open_tickets=[ticket(A, me), ticket(B, me, 2)]
    )

    assert access.scope == frozenset({A, B})
    assert access.by_tickets == {B: (2,)}


def test_operator_ticket_gives_nothing() -> None:
    me = staff(StaffRole.OPERATOR)

    access = visible_access(me, NOW, [assign(A, me)], open_tickets=[ticket(B, me)])

    assert access.scope == frozenset({A}) and access.by_tickets == {}


def test_lead_ticket_keeps_all_without_basis() -> None:
    me = staff(StaffRole.LEAD)

    access = visible_access(me, NOW, open_tickets=[ticket(A, me)])

    assert access.scope is ALL_COMPANIES and access.by_tickets == {}


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.AUDITOR, StaffRole.SALES])
def test_roles_without_companies_ignore_tickets(role: StaffRole) -> None:
    me = staff(role)

    assert visible_access(me, NOW, open_tickets=[ticket(A, me)]).scope == NOTHING


def test_blocked_engineer_with_ticket_sees_nothing() -> None:
    me = staff(StaffRole.ENGINEER, blocked=True)

    access = visible_access(me, NOW, open_tickets=[ticket(A, me)])

    assert access.scope == NOTHING and access.by_tickets == {}


# --- ошибки и маркер -----------------------------------------------------------------------


def test_naive_now_is_rejected() -> None:
    with pytest.raises(ValueError, match="^now: "):
        visible_companies(staff(StaffRole.LEAD), NOW.replace(tzinfo=None))


class _NoOffset(tzinfo):
    """Пояс без смещения: формально tzinfo задан, но время всё равно наивное."""

    def utcoffset(self, dt: datetime | None) -> None:
        return None

    def dst(self, dt: datetime | None) -> None:
        return None

    def tzname(self, dt: datetime | None) -> None:
        return None


def test_time_zone_without_offset_is_rejected() -> None:
    with pytest.raises(ValueError, match="^now: "):
        visible_companies(staff(StaffRole.LEAD), NOW.replace(tzinfo=_NoOffset()))


@pytest.mark.parametrize(
    "record",
    [
        lambda me: Assignment(A, me.id, (NOW - HOUR).replace(tzinfo=None), None),
        lambda me: Assignment(A, me.id, NOW - HOUR, (NOW + HOUR).replace(tzinfo=None)),
    ],
    ids=["starts_at", "ends_at"],
)
def test_naive_record_time_is_rejected(record: object, request: pytest.FixtureRequest) -> None:
    me = staff(StaffRole.OPERATOR)
    field = request.node.callspec.id

    with pytest.raises(ValueError, match=f"^{field}: "):
        visible_companies(me, NOW, [record(me)])  # type: ignore[operator]


def test_naive_closing_time_is_rejected() -> None:
    me = staff(StaffRole.ENGINEER)
    record = Escalation(A, me.id, NOW - HOUR, NOW + HOUR, (NOW + SECOND).replace(tzinfo=None))

    with pytest.raises(ValueError, match="^closed_at: "):
        visible_companies(me, NOW, escalations=[record])


def test_all_companies_marker_is_not_a_set() -> None:
    assert not isinstance(ALL_COMPANIES, frozenset)
    assert repr(ALL_COMPANIES) == "ALL_COMPANIES"
    assert not can_see(NOTHING, A)


# --- свои обращения коммерческого специалиста (#285, П3а) ----------------------------------


def test_commercial_specialist_sees_own_open_tickets_only() -> None:
    me, other = staff(StaffRole.COMMERCIAL), staff(StaffRole.COMMERCIAL)
    mine, waiting = ticket(A, me), ticket(B, me, status=TicketStatus.WAITING_USER)
    done = ticket(A, me, status=TicketStatus.RESOLVED)

    assert own_tickets(me, [mine, waiting, done, ticket(A, other)]) == {mine.id, waiting.id}
    assert visible_access(me, NOW, open_tickets=[mine]).scope == NOTHING  # компаний не даёт


@pytest.mark.parametrize("role", [r for r in StaffRole if r is not StaffRole.COMMERCIAL])
def test_other_roles_get_no_extra_tickets(role: StaffRole) -> None:
    me = staff(role)

    assert own_tickets(me, [ticket(A, me)]) == frozenset()


def test_blocked_commercial_specialist_gets_nothing() -> None:
    me = staff(StaffRole.COMMERCIAL, blocked=True)

    assert own_tickets(me, [ticket(A, me)]) == frozenset()
