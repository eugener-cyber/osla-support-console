"""Удалённые в Core компании в заявках и смене роли (#131, ADR-0015, ADR-0002)."""

from __future__ import annotations

import pytest
from django.utils import timezone

from support import applications as ops
from support.models import ClientCompany
from support.services.applications import ApplicationRuleError, ApplicationStatus
from support.services.visibility import StaffRole
from support.staff_admin import role_blockers
from tests.integration.test_application_link import free
from tests.integration.test_applications_service import INN, company_of, create, staff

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
    removed(company_of(manager, inn=None))
    assert role_blockers(manager, timezone.now()) == []

    company_of(manager, inn=None)  # смешанный случай: считается только неудалённая
    assert role_blockers(manager, timezone.now()) == ["закрепления компаний: 1"]
    assert manager.role == StaffRole.OPERATOR
