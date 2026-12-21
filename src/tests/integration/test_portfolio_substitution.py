"""Признак «На замещении» в портфеле (#180): компания видна, потому что я замещаю её АМ."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone

from support.models import CompanyAssignment, StaffMember, Substitution
from support.scope import substituting_companies
from support.services.visibility import StaffRole
from tests.integration.test_portfolio import client_for, company

pytestmark = pytest.mark.django_db

URL = "/api/v1/portfolio/"
NOW = timezone.now()
H = timedelta(hours=1)


def member(role: StaffRole = StaffRole.OPERATOR) -> StaffMember:
    uid = uuid4().hex[:8]
    return StaffMember.objects.create(
        full_name=f"Сотрудник {uid}", yandex_login=f"{uid}@osla.example", role=role
    )


def assign(company_id: Any, operator: StaffMember) -> None:
    CompanyAssignment.objects.create(
        company_id=company_id, operator=operator, starts_at=NOW - timedelta(days=1)
    )


def flags(staff: StaffMember) -> dict[str, bool]:
    response = client_for(staff).get(URL)
    assert response.status_code == 200, response.content
    return {row["name"]: row["onSubstitution"] for row in response.json()}


@pytest.fixture
def team() -> dict[str, Any]:
    me, absent = member(), member()
    mine, theirs = company("Моя"), company("Замещаемая")
    assign(mine.id, me)
    assign(theirs.id, absent)
    return {"me": me, "absent": absent}


def test_flag_only_for_companies_seen_through_substitution(team: dict[str, Any]) -> None:
    Substitution.objects.create(
        absent=team["absent"], substitute=team["me"], starts_at=NOW - H, ends_at=NOW + H
    )
    assert flags(team["me"]) == {"Моя": False, "Замещаемая": True}


@pytest.mark.parametrize(
    ("starts", "ends"), [(-3 * H, -H), (H, 2 * H)], ids=["истекло", "не началось"]
)
def test_no_flag_outside_substitution(team: dict[str, Any], starts: Any, ends: Any) -> None:
    Substitution.objects.create(
        absent=team["absent"], substitute=team["me"], starts_at=NOW + starts, ends_at=NOW + ends
    )
    assert flags(team["me"]) == {"Моя": False}


@pytest.mark.parametrize("role", [StaffRole.LEAD, StaffRole.ADMIN])
def test_lead_and_admin_never_flagged(team: dict[str, Any], role: StaffRole) -> None:
    other = member(role)
    Substitution.objects.create(
        absent=team["absent"], substitute=team["me"], starts_at=NOW - H, ends_at=NOW + H
    )
    if role == StaffRole.LEAD:
        assert set(flags(other).values()) == {False}
    assert substituting_companies(other, NOW) == frozenset()


def test_not_staff_gets_nothing() -> None:
    assert substituting_companies(object(), NOW) == frozenset()


@pytest.mark.parametrize("role", [StaffRole.LEAD, StaffRole.ENGINEER])
def test_substitute_promoted_out_of_account_managers_gets_no_flags(
    team: dict[str, Any], role: StaffRole
) -> None:
    """Замещение назначается только между АМ; роль могли сменить позже."""
    Substitution.objects.create(
        absent=team["absent"], substitute=team["me"], starts_at=NOW - H, ends_at=NOW + H
    )
    me = team["me"]
    me.role = role
    assert substituting_companies(me, NOW) == frozenset()


def test_blocked_substitute_gets_no_flags(team: dict[str, Any]) -> None:
    Substitution.objects.create(
        absent=team["absent"], substitute=team["me"], starts_at=NOW - H, ends_at=NOW + H
    )
    me = team["me"]
    me.is_blocked, me.blocked_at = True, NOW
    assert substituting_companies(me, NOW) == frozenset()
