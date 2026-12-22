"""Эскалации на L3: открытие, продление, закрытие, письмо инженеру (#210, ADR-0002)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from django.test import override_settings
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from support import escalations as ops
from support import staffing
from support.audit import SYSTEM, acting_as
from support.models import AuditEntry, ClientCompany, Escalation, StaffMember
from support.notifications import tasks
from support.scope import scope_for
from support.services.visibility import StaffRole
from support.staff_admin import StaffRuleError, role_blockers
from tests.integration.test_application_link import free
from tests.integration.test_application_notices import Fake
from tests.integration.test_applications_service import company_of, staff

pytestmark = pytest.mark.django_db

DAY = timedelta(days=1)


def now() -> Any:
    return timezone.now()


@pytest.fixture
def delay(mocker: MockerFixture) -> MagicMock:
    mock: MagicMock = mocker.patch.object(tasks.send_escalation_notice, "delay")
    return mock


def sees(engineer: StaffMember, company: ClientCompany, at: Any = None) -> bool:
    scope = scope_for(engineer, at or now())
    return isinstance(scope, frozenset) and company.pk in scope


# --- открытие ---


def test_manager_escalates_own_company_and_engineer_sees_it(
    delay: MagicMock, django_capture_on_commit_callbacks: Callable[..., Any]
) -> None:
    am, engineer = staff(), staff(StaffRole.ENGINEER)
    company = company_of(am)
    with django_capture_on_commit_callbacks(execute=True):
        made = ops.open_escalation(am, company.id, engineer.pk, now() + 3 * DAY, now())
    assert sees(engineer, company) and made.opened_by == am
    delay.assert_called_once_with(str(made.pk))
    [entry] = AuditEntry.objects.filter(action="escalation_changed")
    assert entry.actor_id == am.pk and entry.company_id == company.id
    assert [e.pk for e in ops.company_escalations(engineer, company.id, now())] == [made.pk]


def test_open_rules(delay: MagicMock) -> None:
    lead, am, engineer = staff(StaffRole.LEAD), staff(), staff(StaffRole.ENGINEER)
    company, other = company_of(am), free()
    due = now() + DAY
    ops.open_escalation(lead, other.id, engineer.pk, due, now())  # руководитель — любую
    with pytest.raises(ClientCompany.DoesNotExist):
        ops.open_escalation(am, other.id, engineer.pk, due, now())  # чужая компания
    with pytest.raises(ClientCompany.DoesNotExist):
        ops.open_escalation(lead, uuid4(), engineer.pk, due, now())
    for role in (StaffRole.ENGINEER, StaffRole.AUDITOR, StaffRole.ADMIN, StaffRole.SALES):
        with pytest.raises(ops.EscalationForbiddenError):
            ops.open_escalation(staff(role), company.id, engineer.pk, due, now())
    with pytest.raises(ops.EscalationForbiddenError):
        ops.open_escalation(staff(StaffRole.LEAD, is_blocked=True), company.id, engineer.pk,
                            due, now())  # fmt: skip
    for target in (staff(), staff(StaffRole.ENGINEER, is_blocked=True)):
        with pytest.raises(StaffRuleError, match="технический специалист"):
            ops.open_escalation(am, company.id, target.pk, due, now())
    moment = now()
    for bad in (moment, moment - DAY, moment + 30 * DAY + timedelta(seconds=1)):
        with pytest.raises(StaffRuleError, match="Срок"):
            ops.open_escalation(am, company.id, engineer.pk, bad, moment)
    ops.open_escalation(am, company.id, engineer.pk, moment + 30 * DAY, moment)
    with pytest.raises(ops.EscalationConflictError, match="уже эскалирована"):
        ops.open_escalation(am, company.id, engineer.pk, due, now())
    ops.open_escalation(am, company.id, staff(StaffRole.ENGINEER).pk, due, now())  # другому — можно


def test_lead_closes_escalation_of_a_removed_company(delay: MagicMock) -> None:
    lead, am, engineer = staff(StaffRole.LEAD), staff(), staff(StaffRole.ENGINEER)
    company = company_of(am)
    made = ops.open_escalation(am, company.id, engineer.pk, now() + DAY, now())
    company.removed_at = now()
    with acting_as(SYSTEM):
        company.save()
    with pytest.raises(ClientCompany.DoesNotExist):
        ops.close_escalation(am, made.pk, now())
    assert ops.close_escalation(lead, made.pk, now()).closed_at is not None
    assert role_blockers(engineer, now(), ()) == []


def test_race_is_caught_by_the_database(mocker: MockerFixture, delay: MagicMock) -> None:
    """Два одновременных запроса проходят проверку модели; второй останавливает БД → 409."""
    am, engineer = staff(), staff(StaffRole.ENGINEER)
    company = company_of(am)
    ops.open_escalation(am, company.id, engineer.pk, now() + DAY, now())
    mocker.patch.object(Escalation, "validate_constraints")
    mocker.patch(
        "support.escalations.Escalation.objects.filter", return_value=Escalation.objects.none()
    )
    with pytest.raises(ops.EscalationConflictError):
        ops.open_escalation(am, company.id, engineer.pk, now() + DAY, now())
    assert Escalation.objects.count() == 1


def test_substitute_escalates_only_while_substituting(delay: MagicMock) -> None:
    lead, absent, substitute = staff(StaffRole.LEAD), staff(), staff()
    engineer = staff(StaffRole.ENGINEER)
    company = company_of(absent)
    start = now()
    staffing.create_substitution(lead, absent.pk, substitute.pk, start, start + DAY)
    made = ops.open_escalation(substitute, company.id, engineer.pk, start + 2 * DAY, now())
    later = start + DAY + timedelta(hours=1)
    with pytest.raises(ClientCompany.DoesNotExist):
        ops.extend_escalation(substitute, made.pk, later + DAY, later)
    with pytest.raises(ClientCompany.DoesNotExist):
        ops.close_escalation(substitute, made.pk, later)


# --- продление и закрытие ---


def test_extend_returns_visibility_after_due(delay: MagicMock) -> None:
    am, engineer = staff(), staff(StaffRole.ENGINEER)
    company = company_of(am)
    start = now()
    made = ops.open_escalation(am, company.id, engineer.pk, start + DAY, start)
    after = start + 2 * DAY
    assert not sees(engineer, company, after)
    ops.extend_escalation(am, made.pk, after + DAY, after)
    assert sees(engineer, company, after)
    with pytest.raises(ops.EscalationForbiddenError):
        ops.extend_escalation(engineer, made.pk, after + DAY, after)
    with pytest.raises(StaffRuleError, match="Срок"):
        ops.extend_escalation(am, made.pk, after, after)
    ops.close_escalation(am, made.pk, after)
    with pytest.raises(ops.EscalationConflictError, match="закрыта"):
        ops.extend_escalation(am, made.pk, after + DAY, after)
    with pytest.raises(Escalation.DoesNotExist):
        ops.extend_escalation(am, uuid4(), after + DAY, after)


def test_engineer_closes_own_escalation_even_after_due(delay: MagicMock) -> None:
    am, engineer, stranger = staff(), staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER)
    company = company_of(am)
    start = now()
    made = ops.open_escalation(am, company.id, engineer.pk, start + DAY, start)
    after = start + 3 * DAY
    assert role_blockers(engineer, after, ()) == ["незакрытые эскалации: 1"]
    with pytest.raises(Escalation.DoesNotExist):
        ops.close_escalation(stranger, made.pk, after)
    with pytest.raises(ops.EscalationForbiddenError):
        ops.close_escalation(staff(StaffRole.AUDITOR), made.pk, after)
    closed = ops.close_escalation(engineer, made.pk, after)
    assert closed.closed_at == after and role_blockers(engineer, after, ()) == []
    assert ops.close_escalation(engineer, made.pk, after + DAY).closed_at == after


def test_closing_removes_visibility(delay: MagicMock) -> None:
    am, engineer = staff(), staff(StaffRole.ENGINEER)
    company = company_of(am)
    made = ops.open_escalation(am, company.id, engineer.pk, now() + DAY, now())
    assert sees(engineer, company)
    ops.close_escalation(staff(StaffRole.LEAD), made.pk, now())
    assert not sees(engineer, company)


# --- письмо ---


@pytest.fixture
def fake(mocker: MockerFixture) -> Fake:
    stub = Fake()
    mocker.patch("support.notifications.tasks.NotificationsGateway", side_effect=stub.gateway)
    return stub


def test_letter_has_due_and_link_only(fake: Fake, delay: MagicMock) -> None:
    am, engineer = staff(), staff(StaffRole.ENGINEER)
    company = company_of(am)
    made = ops.open_escalation(am, company.id, engineer.pk, now() + DAY, now())
    with override_settings(CONSOLE_PUBLIC_URL="https://console.test"):
        tasks.send_escalation_notice(str(made.pk))
    [request] = fake.requests
    body = json.loads(request.content)
    assert (body["email"], body["title"]) == (engineer.yandex_login, "Эскалация в консоли OSLA")
    assert f"https://console.test/companies/{company.id}" in body["message"]
    local = timezone.localtime(made.due_at, timezone.get_fixed_timezone(180))
    assert body["message"] == (
        f"Вам эскалирована компания в консоли OSLA, срок — до {local:%d.%m.%Y %H:%M} МСК.\n"
        f"Открыть: https://console.test/companies/{company.id}"
    )
    assert "Открыть" not in tasks.escalation_notice(made, "")[1]


def test_no_letter_when_off_closed_blocked_or_role_changed(fake: Fake, delay: MagicMock) -> None:
    am = staff()
    company = company_of(am)
    first, second = staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER)
    one = ops.open_escalation(am, company.id, first.pk, now() + DAY, now())
    two = ops.open_escalation(am, company.id, second.pk, now() + DAY, now())
    with override_settings(ESCALATION_EMAIL_ENABLED=False):
        tasks.send_escalation_notice(str(one.pk))
    tasks.send_escalation_notice(str(uuid4()))
    ops.close_escalation(am, one.pk, now())
    tasks.send_escalation_notice(str(one.pk))
    second.is_blocked, second.blocked_at = True, now()
    with acting_as(SYSTEM):
        second.save()
    tasks.send_escalation_notice(str(two.pk))
    second.is_blocked, second.blocked_at, second.role = False, None, StaffRole.OPERATOR
    with acting_as(SYSTEM):
        second.save()
    tasks.send_escalation_notice(str(two.pk))
    assert fake.requests == []


def test_rejected_letter_is_logged_without_address(
    fake: Fake, delay: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    fake.code = 400
    am, engineer = staff(), staff(StaffRole.ENGINEER)
    made = ops.open_escalation(am, company_of(am).id, engineer.pk, now() + DAY, now())
    tasks.send_escalation_notice(str(made.pk))
    assert f"об эскалации {made.pk} сотруднику {engineer.pk}: NotificationsRejected" in caplog.text
    assert engineer.yandex_login not in caplog.text


# --- API ---


def client(member: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=member)  # type: ignore[arg-type]
    return api


def test_api(delay: MagicMock) -> None:
    am, engineer = staff(), staff(StaffRole.ENGINEER)
    company = company_of(am)
    api = client(am)
    assert api.get("/api/v1/staffing/engineers/").json() == [
        {"id": str(engineer.pk), "fullName": engineer.full_name}
    ]
    assert client(engineer).get("/api/v1/staffing/engineers/").status_code == 403
    url = f"/api/v1/companies/{company.id}/escalations/"
    due = (now() + DAY).isoformat()
    made = api.post(url, {"engineerId": str(engineer.pk), "dueAt": due}, format="json")
    assert made.status_code == 201, made.content
    assert (
        api.post(url, {"engineerId": str(engineer.pk), "dueAt": due}, format="json").status_code
        == 409
    )
    assert api.post(url, {"engineerId": str(am.pk), "dueAt": due}, format="json").status_code == 400
    assert api.post(url, {}, format="json").status_code == 400
    assert client(engineer).post(url, {"engineerId": str(engineer.pk), "dueAt": due},
                                 format="json").status_code == 403  # fmt: skip
    assert [row["id"] for row in client(engineer).get(url).json()] == [made.json()["id"]]
    assert client(staff()).get(url).status_code == 404
    eid = made.json()["id"]
    later = (now() + 2 * DAY).isoformat()
    extended = api.post(f"/api/v1/escalations/{eid}/extend/", {"dueAt": later}, format="json")
    assert extended.status_code == 200 and extended.json()["dueAt"] is not None
    assert api.post(f"/api/v1/escalations/{eid}/extend/", {}, format="json").status_code == 400
    assert client(engineer).post(f"/api/v1/escalations/{eid}/extend/", {"dueAt": later},
                                 format="json").status_code == 403  # fmt: skip
    assert (
        client(staff(StaffRole.AUDITOR)).post(f"/api/v1/escalations/{eid}/close/").status_code
        == 403
    )
    assert api.post(f"/api/v1/escalations/{uuid4()}/close/").status_code == 404
    closed = client(engineer).post(f"/api/v1/escalations/{eid}/close/")
    assert closed.status_code == 200 and closed.json()["closedAt"] is not None
    assert (
        api.post(f"/api/v1/escalations/{eid}/extend/", {"dueAt": later}, format="json").status_code
        == 409
    )
