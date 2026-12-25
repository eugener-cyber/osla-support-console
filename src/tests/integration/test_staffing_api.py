"""API закреплений и замещений руководителя: формат, ошибки и права ролей (#128, ADR-0002)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from support import staffing as ops
from support.models import AuditEntry, CompanyAssignment, StaffMember, Substitution, Ticket
from support.services.visibility import StaffRole
from tests.integration.test_application_link import free, named
from tests.integration.test_applications_service import company_of, staff
from tests.integration.test_contacts import member
from tests.integration.test_staff_admin import T0, client_for

pytestmark = pytest.mark.django_db

DAY = timedelta(days=1)


@pytest.fixture
def lead() -> StaffMember:
    return staff(StaffRole.LEAD)


@pytest.fixture
def api(lead: StaffMember) -> APIClient:
    return client_for(lead)


def test_managers_are_active_account_managers_including_absent(api: APIClient) -> None:
    away, here = named("Борис"), named("Анна")
    staff(is_blocked=True)
    staff(StaffRole.ENGINEER)
    now = timezone.now()
    Substitution.objects.create(absent=away, substitute=here, starts_at=now - DAY,
                                ends_at=now + DAY)  # fmt: skip
    response = api.get("/api/v1/staffing/managers/")
    assert response.status_code == 200
    assert response.json() == [
        {"id": str(here.pk), "fullName": "Анна"},
        {"id": str(away.pk), "fullName": "Борис"},
    ]


def test_specialists_are_active_commercial_staff_including_absent(api: APIClient) -> None:
    away, here = (
        StaffMember.objects.create(
            full_name=name, yandex_login=f"{uuid4().hex[:8]}@osla.example", role="commercial"
        )
        for name in ("Борис", "Анна")
    )
    staff(StaffRole.COMMERCIAL, is_blocked=True)
    staff()
    staff(StaffRole.ENGINEER)
    now = timezone.now()
    Substitution.objects.create(absent=away, substitute=here, starts_at=now - DAY,
                                ends_at=now + DAY)  # fmt: skip

    response = api.get("/api/v1/staffing/specialists/")

    assert response.status_code == 200
    assert [row["fullName"] for row in response.json()] == ["Анна", "Борис"]


def test_assignments_list_shows_owner_and_is_journaled(api: APIClient, lead: StaffMember) -> None:
    am = named("Анна")
    held = free(name="Альфа")
    CompanyAssignment.objects.create(company_id=held.id, operator=am, starts_at=T0)
    spare = free(name="Бета", inn=None)
    response = api.get("/api/v1/assignments/")
    assert response.status_code == 200
    rows = {r["companyId"]: r for r in response.json()}
    assert rows[str(held.id)]["operator"] == {"id": str(am.pk), "fullName": "Анна"}
    assert rows[str(held.id)]["since"] is not None
    assert rows[str(spare.id)] == {"companyId": str(spare.id), "name": "Бета", "inn": None,
                                   "operator": None, "since": None}  # fmt: skip
    [entry] = AuditEntry.objects.filter(action="portfolio_viewed")
    assert entry.actor_id == lead.pk and entry.details == {"view": "assignments"}


def test_assign_returns_moved_tickets(api: APIClient) -> None:
    old, new = staff(), named("Новый")
    company = company_of(old)
    Ticket.objects.create(company=company, author=member(company), subject="a", type="technical",
                          assignee=old)  # fmt: skip
    response = api.post("/api/v1/assignments/", {"company": str(company.id),
                        "operator": str(new.pk)}, format="json")  # fmt: skip
    assert response.status_code == 201
    assert response.json() == {"companyId": str(company.id),
                               "operator": {"id": str(new.pk), "fullName": "Новый"},
                               "movedTickets": 1}  # fmt: skip


def test_assign_errors(api: APIClient) -> None:
    am = staff()
    company = company_of(am)
    same = api.post("/api/v1/assignments/", {"company": str(company.id), "operator": str(am.pk)},
                    format="json")  # fmt: skip
    assert same.status_code == 400 and "уже закреплена" in same.json()["detail"]
    assert api.post("/api/v1/assignments/", {"company": "x"}, format="json").status_code == 400


def test_substitutions_create_list_end(api: APIClient) -> None:
    a, b = named("Анна"), named("Борис")
    start = timezone.now() + DAY
    created = api.post("/api/v1/substitutions/", {"absent": str(a.pk), "substitute": str(b.pk),
                       "startsAt": start.isoformat(), "endsAt": (start + DAY).isoformat()},
                       format="json")  # fmt: skip
    assert created.status_code == 201
    body = created.json()
    assert body["absent"] == {"id": str(a.pk), "fullName": "Анна"}
    assert set(body) == {"id", "absent", "substitute", "startsAt", "endsAt"}
    now = timezone.now()
    Substitution.objects.create(
        absent=b, substitute=a, starts_at=now - 3 * DAY, ends_at=now - 2 * DAY
    )  # fmt: skip — прошедшее не показываем
    assert [r["id"] for r in api.get("/api/v1/substitutions/").json()] == [body["id"]]

    ended = api.post(f"/api/v1/substitutions/{body['id']}/end/")
    assert ended.status_code == 200
    assert api.get("/api/v1/substitutions/").json() == []  # отменённое пропало
    again = api.post(f"/api/v1/substitutions/{body['id']}/end/")
    assert again.status_code == 400 and "отменено" in again.json()["detail"]
    assert api.post(f"/api/v1/substitutions/{uuid4()}/end/").status_code == 404


def test_substitution_rule_error_text(api: APIClient) -> None:
    a = staff()
    now = timezone.now()
    response = api.post("/api/v1/substitutions/", {"absent": str(a.pk), "substitute": str(a.pk),
                        "startsAt": now.isoformat(), "endsAt": (now + DAY).isoformat()},
                        format="json")  # fmt: skip
    assert response.status_code == 400 and "сам себя" in response.json()["detail"]
    assert api.post("/api/v1/substitutions/", {}, format="json").status_code == 400


def test_engineers_substitute_each_other_through_the_api(api: APIClient) -> None:
    absent, substitute, manager = staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER), staff()
    start = timezone.now() + DAY
    period = {"startsAt": start.isoformat(), "endsAt": (start + DAY).isoformat()}

    same = api.post("/api/v1/substitutions/",
                    {"absent": str(absent.pk), "substitute": str(substitute.pk)} | period,
                    format="json")  # fmt: skip
    mixed = api.post("/api/v1/substitutions/",
                     {"absent": str(manager.pk), "substitute": str(absent.pk)} | period,
                     format="json")  # fmt: skip

    assert same.status_code == 201
    assert mixed.status_code == 400 and "той же роли" in mixed.json()["detail"]


def test_lead_demoted_after_permission_check_gets_403(api: APIClient, monkeypatch: Any) -> None:
    def refused(*args: Any, **kwargs: Any) -> None:
        raise ops.NotLeadError("Закрепления и замещения меняет руководитель")

    monkeypatch.setattr(ops, "end_substitution", refused)
    assert api.post(f"/api/v1/substitutions/{uuid4()}/end/").status_code == 403


@pytest.mark.parametrize(
    "role", [StaffRole.ADMIN, StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.AUDITOR]
)
def test_other_roles_get_403(role: StaffRole) -> None:
    other = client_for(staff(role))
    for url in ("/api/v1/staffing/managers/", "/api/v1/staffing/specialists/",
                "/api/v1/assignments/", "/api/v1/substitutions/"):  # fmt: skip
        assert other.get(url).status_code == 403
    assert other.post("/api/v1/assignments/", {}, format="json").status_code == 403
    assert other.post("/api/v1/substitutions/", {}, format="json").status_code == 403
    assert other.post(f"/api/v1/substitutions/{uuid4()}/end/").status_code == 403


def test_blocked_lead_gets_403_and_anonymous_401() -> None:
    blocked = staff(StaffRole.LEAD, is_blocked=True, blocked_at=T0)
    assert client_for(blocked).get("/api/v1/assignments/").status_code == 403
    assert APIClient().get("/api/v1/assignments/").status_code == 401


def test_removed_companies_are_neither_listed_nor_assigned(api: APIClient) -> None:
    gone = free(name="Удалённая", inn=None)
    gone.removed_at = timezone.now()
    gone.save()
    assert str(gone.id) not in {r["companyId"] for r in api.get("/api/v1/assignments/").json()}
    response = api.post("/api/v1/assignments/", {"company": str(gone.id),
                        "operator": str(staff().pk)}, format="json")  # fmt: skip
    assert response.status_code == 400 and "не найдена" in response.json()["detail"]


def test_model_validation_becomes_400(api: APIClient, monkeypatch: Any) -> None:
    from django.core.exceptions import ValidationError

    def broken(*args: Any, **kwargs: Any) -> None:
        raise ValidationError(
            {"operator": ["Закрепить компанию можно только за аккаунт-менеджером"]}
        )

    monkeypatch.setattr(ops, "assign_company", broken)
    response = api.post("/api/v1/assignments/", {"company": str(uuid4()),
                        "operator": str(uuid4())}, format="json")  # fmt: skip
    assert response.status_code == 400
    assert response.json() == {"detail": ["Закрепить компанию можно только за аккаунт-менеджером"]}
