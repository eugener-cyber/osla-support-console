"""Гонки переназначения со связью заявки, передачей компании и сменой роли (#285, П5).

Отдельный модуль без ``pytestmark``: тестам с потоками нужна база через ``allow_test_flush``.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from support import applications, staff_admin, staffing
from support.applications import ASSIGNMENT_LOCK
from support.models import ClientCompany, StaffMember, Ticket
from support.services.tickets import TicketType
from support.services.visibility import StaffRole
from support.staff_admin import STAFF_LOCK, StaffChanges
from tests.integration.test_applications_service import company_of, create, staff
from tests.integration.test_staffing_race import _queued
from tests.integration.test_ticket_reassign import give, give_all
from tests.integration.test_ticket_routing import new


def _both(key: int, first: Callable[[], object], second: Callable[[], object]) -> tuple[str, str]:
    return _queued("SELECT pg_advisory_xact_lock(%s)", [key], first, second)


def _unassigned(company: ClientCompany) -> Ticket:
    ticket = new(company, TicketType.TECHNICAL)  # инженеров нет
    assert ticket.assignee is None
    return ticket


@pytest.mark.parametrize("link_first", [True, False])
def test_reassign_and_application_link(
    link_first: bool, restore_truncate_guard: None, allow_test_flush: None
) -> None:
    """Связь заявки забирает компанию у ``old``: обращение у него остаться не может."""
    lead, old, fresh = staff(StaffRole.LEAD), staff(), staff()
    company = company_of(old)
    ticket, app = _unassigned(company), create(by=fresh)
    codes: list[int] = []

    def link() -> None:
        applications.link_application(app.pk, company.id, lead)

    def hand() -> None:
        codes.append(give(lead, ticket, old).status_code)

    outcome = _both(ASSIGNMENT_LOCK, *((link, hand) if link_first else (hand, link)))

    assert outcome == ("ok", "ok")
    ticket.refresh_from_db()
    assert codes == [400 if link_first else 200]
    assert ticket.assignee_id == (None if link_first else fresh.pk)


@pytest.mark.parametrize("transfer_first", [True, False])
def test_group_and_company_transfer(
    transfer_first: bool, restore_truncate_guard: None, allow_test_flush: None
) -> None:
    lead, old, fresh = staff(StaffRole.LEAD), staff(), staff()
    company = company_of(old)
    group = [_unassigned(company), _unassigned(company)]
    done: list[int] = []

    def transfer() -> None:
        staffing.assign_company(lead, company.id, fresh.pk)

    def hand() -> None:
        done.append(len(give_all(lead, group, old).json()["done"]))

    outcome = _both(STAFF_LOCK, *((transfer, hand) if transfer_first else (hand, transfer)))

    assert outcome == ("ok", "ok")
    assert done == [0 if transfer_first else 2]
    owners = {Ticket.objects.get(pk=t.pk).assignee_id for t in group}
    assert owners == {None if transfer_first else fresh.pk}


def test_role_change_first_refuses_the_reassignment(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    lead, admin = staff(StaffRole.LEAD), staff(StaffRole.ADMIN)
    ticket = _unassigned(company_of(staff()))
    engineer: StaffMember = staff(StaffRole.ENGINEER)
    codes: list[int] = []

    outcome = _both(
        ASSIGNMENT_LOCK,
        lambda: staff_admin.update_staff(admin, engineer.pk, StaffChanges(role="auditor")),
        lambda: codes.append(give(lead, ticket, engineer).status_code),
    )

    assert outcome == ("ok", "ok") and codes == [400]
    ticket.refresh_from_db()
    assert ticket.assignee is None
