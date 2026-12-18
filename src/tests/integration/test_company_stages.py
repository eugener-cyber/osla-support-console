"""Ручная отметка об этапах 1–2: руководитель и аккаунт-менеджер (#84, #103, ADR-0012, ADR-0015)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    CompanyAssignment,
    CompanyStage,
    Escalation,
    StaffMember,
    Substitution,
)
from support.services.funnel import Stage
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

T0 = datetime(2026, 12, 1, tzinfo=UTC)
DAY = "2026-11-20T10:00:00+03:00"


def staff(role: StaffRole) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role}", yandex_login=f"{role}-{uuid4().hex[:8]}@osla.example",
        role=role,
    )  # fmt: skip


def client_for(member: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=member)  # type: ignore[arg-type]
    return api


@pytest.fixture
def lead() -> APIClient:
    return client_for(staff(StaffRole.LEAD))


@pytest.fixture
def company() -> ClientCompany:
    return ClientCompany.objects.create(
        id=uuid4(), name="СК Монолит", type="CUSTOMER", core_created_at=T0, core_updated_at=T0
    )


def url(company_id: Any, number: int) -> str:
    return f"/api/v1/companies/{company_id}/stages/{number}/"


def journal() -> list[dict[str, Any]]:
    entries = AuditEntry.objects.filter(action=AuditAction.COMPANY_STAGE_CHANGED).order_by("seq")
    return [
        {"company_id": e.company_id, "object_id": e.object_id, "details": e.details}
        for e in entries
    ]


def test_lead_marks_application_submitted(lead: APIClient, company: ClientCompany) -> None:
    response = lead.put(url(company.id, 1), {"reachedAt": DAY}, format="json")

    assert response.status_code == 200
    assert response.json() == {"stage": 1, "reachedAt": "2026-11-20T07:00:00Z"}
    mark = CompanyStage.objects.get(company_id=company.id)
    assert (mark.stage, mark.source, mark.set_by.role) == (  # type: ignore[union-attr]
        Stage.APPLICATION_SUBMITTED, "manual", "lead")  # fmt: skip
    assert journal() == [{
        "company_id": company.id, "object_id": "1",
        "details": {"stage": 1, "from": None, "to": "2026-11-20T07:00:00+00:00"},
    }]  # fmt: skip


def test_correction_journals_old_and_new_dates(lead: APIClient, company: ClientCompany) -> None:
    lead.put(url(company.id, 2), {"reachedAt": DAY}, format="json")

    lead.put(url(company.id, 2), {"reachedAt": "2026-11-21T10:00:00+03:00"}, format="json")

    assert CompanyStage.objects.get().stage == Stage.ORGANIZATION_VERIFIED
    assert journal()[-1]["details"] == {
        "stage": 2, "from": "2026-11-20T07:00:00+00:00", "to": "2026-11-21T07:00:00+00:00"}  # fmt: skip


def test_date_before_the_company_was_created_is_allowed(
    lead: APIClient, company: ClientCompany
) -> None:
    # Заявку подают раньше, чем компанию создают в Core.
    response = lead.put(url(company.id, 1), {"reachedAt": "2026-01-01T00:00:00Z"}, format="json")

    assert response.status_code == 200


def owner_of(company: ClientCompany) -> StaffMember:
    member = staff(StaffRole.OPERATOR)
    CompanyAssignment.objects.create(company_id=company.id, operator=member, starts_at=T0)
    return member


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.AUDITOR])
def test_roles_without_company_data_are_refused(role: StaffRole, company: ClientCompany) -> None:
    api = client_for(staff(role))

    assert api.put(url(company.id, 1), {"reachedAt": DAY}, format="json").status_code == 403
    assert api.delete(url(company.id, 1)).status_code == 403
    assert not CompanyStage.objects.exists() and not journal()


def test_engineer_sees_the_escalated_company_but_does_not_mark(company: ClientCompany) -> None:
    engineer = staff(StaffRole.ENGINEER)
    now = timezone.now()
    Escalation.objects.create(
        company_id=company.id, engineer=engineer, opened_by=owner_of(company),
        opened_at=now - timedelta(hours=1), due_at=now + timedelta(days=1),
    )  # fmt: skip

    response = client_for(engineer).put(url(company.id, 2), {"reachedAt": DAY}, format="json")

    assert response.status_code == 403
    assert not CompanyStage.objects.exists()


@pytest.mark.parametrize("number", [1, 2])
def test_account_manager_marks_own_client(number: int, company: ClientCompany) -> None:
    manager = owner_of(company)

    response = client_for(manager).put(url(company.id, number), {"reachedAt": DAY}, format="json")

    assert response.status_code == 200
    assert CompanyStage.objects.get().set_by == manager
    assert journal()[-1]["details"]["to"] == "2026-11-20T07:00:00+00:00"


def test_account_manager_corrects_and_removes_the_lead_mark(
    lead: APIClient, company: ClientCompany
) -> None:
    lead.put(url(company.id, 2), {"reachedAt": DAY}, format="json")
    manager = owner_of(company)
    api = client_for(manager)

    api.put(url(company.id, 2), {"reachedAt": "2026-11-21T10:00:00+03:00"}, format="json")

    assert CompanyStage.objects.get().set_by == manager
    assert journal()[-1]["details"]["from"] == "2026-11-20T07:00:00+00:00"
    assert api.delete(url(company.id, 2)).status_code == 204
    assert not CompanyStage.objects.exists()


def test_account_manager_gets_404_for_another_client(company: ClientCompany) -> None:
    owner_of(company)
    other = client_for(staff(StaffRole.OPERATOR))

    assert other.put(url(company.id, 2), {"reachedAt": DAY}, format="json").status_code == 404
    assert other.delete(url(company.id, 2)).status_code == 404
    assert not CompanyStage.objects.exists()


def test_substitute_marks_only_while_the_substitution_lasts(company: ClientCompany) -> None:
    absent = owner_of(company)
    substitute = staff(StaffRole.OPERATOR)
    now = timezone.now()
    substitution = Substitution.objects.create(
        absent=absent, substitute=substitute,
        starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=1),
    )  # fmt: skip
    api = client_for(substitute)

    assert api.put(url(company.id, 2), {"reachedAt": DAY}, format="json").status_code == 200

    substitution.ends_at = now - timedelta(minutes=1)
    substitution.save()
    assert api.put(url(company.id, 1), {"reachedAt": DAY}, format="json").status_code == 404


@pytest.mark.parametrize("role", [StaffRole.LEAD, StaffRole.OPERATOR])
def test_blocked_staff_is_refused(role: StaffRole, company: ClientCompany) -> None:
    member = owner_of(company) if role == StaffRole.OPERATOR else staff(role)
    member.is_blocked, member.blocked_at = True, timezone.now()
    member.save()

    response = client_for(member).put(url(company.id, 1), {"reachedAt": DAY}, format="json")

    assert response.status_code == 403


@pytest.mark.parametrize("number", [0, 3, 4, 9, 10])
def test_only_stages_one_and_two_are_marked(
    lead: APIClient, company: ClientCompany, number: int
) -> None:
    assert lead.put(url(company.id, number), {"reachedAt": DAY}, format="json").status_code == 404
    assert lead.delete(url(company.id, number)).status_code == 404


def test_unknown_company_is_404(lead: APIClient) -> None:
    assert lead.put(url(uuid4(), 1), {"reachedAt": DAY}, format="json").status_code == 404


@pytest.mark.parametrize("body", [{}, {"reachedAt": "вчера"}, {"reachedAt": None}])
def test_bad_date_is_400(lead: APIClient, company: ClientCompany, body: dict[str, Any]) -> None:
    assert lead.put(url(company.id, 1), body, format="json").status_code == 400


def test_future_date_is_400_beyond_clock_skew(lead: APIClient, company: ClientCompany) -> None:
    # Ревью плана #84, п. 6: иначе дата из будущего уронила бы расчёт портфеля.
    future = (timezone.now() + timedelta(minutes=10)).isoformat()
    almost = (timezone.now() + timedelta(minutes=2)).isoformat()

    response = lead.put(url(company.id, 1), {"reachedAt": future}, format="json")

    assert response.status_code == 400
    assert "reachedAt" in response.json()
    assert lead.put(url(company.id, 1), {"reachedAt": almost}, format="json").status_code == 200


def test_lead_removes_a_mark(lead: APIClient, company: ClientCompany) -> None:
    lead.put(url(company.id, 1), {"reachedAt": DAY}, format="json")

    assert lead.delete(url(company.id, 1)).status_code == 204

    assert not CompanyStage.objects.exists()
    assert journal()[-1]["details"] == {
        "stage": 1, "from": "2026-11-20T07:00:00+00:00", "to": None}  # fmt: skip


def test_removing_a_missing_mark_is_404(lead: APIClient, company: ClientCompany) -> None:
    assert lead.delete(url(company.id, 1)).status_code == 404
    assert not journal()


def test_delete_never_touches_dates_from_events(lead: APIClient, company: ClientCompany) -> None:
    CompanyStage.objects.create(
        company_id=company.id, stage=Stage.APPLICATION_SUBMITTED, reached_at=T0, source="events"
    )

    assert lead.delete(url(company.id, 1)).status_code == 404
    assert CompanyStage.objects.filter(source="events").exists()
