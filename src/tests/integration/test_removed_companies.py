"""Удалённые в Core компании в заявках и смене роли (#131, ADR-0015, ADR-0002)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from support import applications as ops
from support.models import AuditEntry, ClientCompany, CompanyAssignment, StaffMember, Ticket
from support.services.applications import ApplicationRuleError, ApplicationStatus
from support.services.tickets import CLOSE_REASONS
from support.services.visibility import StaffRole
from support.staff_admin import StaffChanges, StaffRuleError, role_blockers, update_staff
from support.tickets import assignee_for
from tests.integration.test_application_link import free
from tests.integration.test_applications_service import INN, company_of, create, staff
from tests.integration.test_contacts import member

pytestmark = pytest.mark.django_db


def removed(company: ClientCompany) -> ClientCompany:
    company.removed_at = timezone.now()
    company.save()
    return company


def test_removed_company_gives_no_inn_match_and_no_flags() -> None:
    other = staff()
    removed(company_of(other, inn=INN))
    app = create(by=staff())
    now = timezone.now()

    assert ops.inn_matches(INN, now) == []
    flags = ops.inn_flags([app], now)[app.pk]
    assert (flags.company_match, flags.elsewhere) == (False, None)


def test_removed_company_is_not_offered_for_manual_link() -> None:
    gone = removed(free(name="Альфа удалённая", inn=None))
    alive = free(name="Альфа", inn=None)
    found = [m.company_id for m in ops.free_companies("альфа", timezone.now())]
    assert found == [alive.id] and gone.id not in found


def test_link_to_removed_company_is_refused_and_application_stays_open() -> None:
    manager = staff()
    app = create(by=manager)
    gone = removed(free())
    with pytest.raises(ApplicationRuleError, match="Компания не найдена"):
        ops.link_application(app.pk, gone.id, manager)
    app.refresh_from_db()
    assert app.status != ApplicationStatus.LINKED and app.company_id is None


def test_removed_company_adds_no_load() -> None:
    with_removed, with_live = staff(), staff()
    removed(company_of(with_removed, inn=None))
    company_of(with_live, inn=None)
    load = {c.id: c.load for c in ops.candidates(timezone.now())}
    assert load[with_removed.pk] == 0 and load[with_live.pk] == 1


def test_returning_client_still_goes_to_the_previous_manager() -> None:
    previous = staff()
    removed(company_of(previous, inn=INN))
    staff()  # у другого АМ нагрузка та же: решает ИНН, а не очередь
    app = create(inn=INN)
    assert app.assignee == previous
    assert app.events.get(kind="assigned").details["reason"] != "load"


def test_removed_company_does_not_block_a_role_change() -> None:
    manager = staff()
    gone = removed(company_of(manager, inn=None))
    assert role_blockers(manager, timezone.now(), {gone.id}) == []

    company_of(manager, inn=None)  # смешанный случай: считается только неудалённая
    assert role_blockers(manager, timezone.now(), {gone.id}) == ["закрепления компаний: 1"]
    assert manager.role == StaffRole.OPERATOR


# --- освобождение при смене роли (#135) ---


def _role_change() -> tuple[StaffMember, StaffMember, ClientCompany]:
    admin, manager = staff(StaffRole.ADMIN), staff()
    return admin, manager, removed(company_of(manager, inn=None))


def _active(company: ClientCompany) -> list[CompanyAssignment]:
    now = timezone.now()
    return [
        a
        for a in CompanyAssignment.objects.filter(company_id=company.id)
        if a.starts_at <= now and (a.ends_at is None or a.ends_at > now)
    ]


def test_role_change_releases_a_removed_company_for_the_lead() -> None:
    admin, manager, gone = _role_change()

    update_staff(admin, manager.pk, StaffChanges(role="engineer"))

    assert _active(gone) == []
    # Первая запись — само закрепление из подготовки теста; закрытие пишет администратор.
    entry = AuditEntry.objects.filter(action="assignment_changed", company_id=gone.id).latest("seq")
    assert entry.actor_id == admin.pk
    gone.removed_at = None  # Core вернул компанию
    gone.save()
    assert [m.company_id for m in ops.free_companies("СК", timezone.now())] == [gone.id]
    assert assignee_for(gone.id, timezone.now()) is None


def test_open_tickets_of_a_released_company_lose_their_assignee() -> None:
    admin, manager, gone = _role_change()
    user = member(gone)
    open_ticket = Ticket.objects.create(company=gone, author=user, subject="a",
                                        type="technical", assignee=manager)  # fmt: skip
    closed = Ticket.objects.create(company=gone, author=user, subject="b", type="technical",
                                   assignee=manager, status="closed", close_reason=CLOSE_REASONS[0],
                                   resolved_at=timezone.now())  # fmt: skip

    update_staff(admin, manager.pk, StaffChanges(role="engineer"))

    assert {t.pk: t.assignee for t in Ticket.objects.all()} == {
        open_ticket.pk: None,
        closed.pk: manager,
    }
    [moved] = AuditEntry.objects.filter(action="ticket_changed")
    assert moved.actor_id == admin.pk and moved.details == {
        "assignee": None,
        "from": str(manager.pk),
        "reason": "role_change",
    }


def test_planned_assignment_of_a_removed_company_blocks_the_role_change() -> None:
    admin, manager = staff(StaffRole.ADMIN), staff()
    gone = removed(free(inn=None))
    later = timezone.now() + timedelta(days=1)
    CompanyAssignment.objects.create(company_id=gone.id, operator=manager, starts_at=later)

    with pytest.raises(StaffRuleError, match="обратитесь к разработчикам"):
        update_staff(admin, manager.pk, StaffChanges(role="engineer"))
    manager.refresh_from_db()
    assert manager.role == StaffRole.OPERATOR


def test_live_company_still_blocks_and_nothing_is_released() -> None:
    admin, manager, gone = _role_change()
    company_of(manager, inn=None)

    with pytest.raises(StaffRuleError, match="закрепления компаний: 1"):
        update_staff(admin, manager.pk, StaffChanges(role="engineer"))
    assert len(_active(gone)) == 1


def test_editing_the_name_releases_nothing() -> None:
    admin, manager, gone = _role_change()
    update_staff(admin, manager.pk, StaffChanges(full_name="Новое Имя"))
    assert len(_active(gone)) == 1
