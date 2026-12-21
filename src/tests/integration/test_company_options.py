"""Список компаний для отборов (#184): видимые по ``scope_for``, только id и название, без журнала."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from support.audit import acting_as
from support.models import AuditEntry, Escalation, StaffMember, Substitution
from support.services.visibility import StaffRole
from tests.integration.test_portfolio import client_for, company
from tests.integration.test_portfolio_substitution import assign, member

pytestmark = pytest.mark.django_db

URL = "/api/v1/companies/"
NOW = timezone.now()


def names(staff: StaffMember) -> list[str]:
    response = client_for(staff).get(URL)
    assert response.status_code == 200, response.content
    assert all(set(row) == {"id", "name"} for row in response.json())
    return [row["name"] for row in response.json()]


def test_operator_sees_own_and_substituted_sorted_by_name() -> None:
    me, absent = member(), member()
    assign(company("Яблоко").id, me)
    assign(company("Арбуз").id, absent)
    company("Чужая")
    company("Удалённая", removed_at=NOW)
    assert names(me) == ["Яблоко"]
    Substitution.objects.create(
        absent=absent, substitute=me, starts_at=NOW - timedelta(hours=1),
        ends_at=NOW + timedelta(hours=1),
    )  # fmt: skip
    assert names(me) == ["Арбуз", "Яблоко"]


def test_lead_sees_all_but_removed_and_nothing_is_journaled() -> None:
    company("Бета")
    company("Альфа")
    company("Удалённая", removed_at=NOW)
    lead = member(StaffRole.LEAD)
    before = AuditEntry.objects.count()
    assert names(lead) == ["Альфа", "Бета"]
    assert AuditEntry.objects.count() == before


def test_blocked_and_anonymous_are_refused() -> None:
    blocked = member()
    blocked.is_blocked, blocked.blocked_at = True, NOW
    with acting_as(blocked):
        blocked.save()
    assert client_for(blocked).get(URL).status_code == 403
    assert APIClient().get(URL).status_code in (401, 403)


@pytest.mark.parametrize("role", [StaffRole.ENGINEER, StaffRole.ADMIN, StaffRole.AUDITOR])
def test_roles_without_companies_get_empty_list(role: StaffRole) -> None:
    company("Альфа")
    assert names(member(role)) == []


def test_engineer_sees_exactly_the_escalated_company() -> None:
    owner, engineer = member(), member(StaffRole.ENGINEER)
    escalated = company("Эскалация")
    assign(escalated.id, owner)
    company("Другая")
    Escalation.objects.create(
        company_id=escalated.id, engineer=engineer, opened_by=owner,
        opened_at=NOW - timedelta(hours=1), due_at=NOW + timedelta(days=1),
    )  # fmt: skip
    assert names(engineer) == ["Эскалация"]
