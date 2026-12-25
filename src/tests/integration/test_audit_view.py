"""Экран аудитора: просмотр журнала с фильтрами и проверка цепочки (#136, ADR-0003)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from support.audit import acting_as, record
from support.models import AuditAction, AuditEntry, StaffMember
from support.services.visibility import StaffRole
from tests.integration.test_audit_access import member

pytestmark = pytest.mark.django_db

VIEW = "/api/v1/audit/view/"
CHAIN = "/api/v1/audit/chain/"


def client_of(staff: StaffMember) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=staff)  # type: ignore[arg-type]
    return client


@pytest.fixture
def auditor() -> StaffMember:
    return member(StaffRole.AUDITOR)


@pytest.fixture
def api(auditor: StaffMember) -> APIClient:
    return client_of(auditor)


def last() -> AuditEntry:
    entry = AuditEntry.objects.order_by("seq").last()
    assert entry is not None
    return entry


def test_view_is_newest_first_with_labels_and_is_logged(
    api: APIClient, auditor: StaffMember
) -> None:
    anna = member()
    anna.full_name = "Анна"
    anna.save(update_fields=["full_name"])
    company = uuid4()
    with acting_as(anna):
        record(AuditAction.COMPANY_VIEWED, company_id=company)
    record(AuditAction.EVENT_RETRIED)  # от имени системы

    body = api.get(VIEW).json()

    first, second = body["results"][:2]
    assert first["seq"] > second["seq"]
    assert (first["actionLabel"], first["actorName"]) == ("Повторная обработка события", "Система")
    assert (second["actorName"], second["company_id"]) == ("Анна", str(company))
    assert "companyName" not in second  # аудитор не видит данных компаний (ADR-0002)
    assert {"value": "audit_viewed", "label": "Просмотр журнала доступа"} in body["actions"]
    # Продукт называется SupDesk (#307); эти же подписи журнал выводит в actionLabel.
    assert not [option for option in body["actions"] if "консол" in option["label"].lower()]
    entry = last()
    assert (entry.action, entry.actor_id) == (AuditAction.AUDIT_VIEWED, auditor.pk)
    assert entry.details["view"] == "entries" and entry.details["rows"] == len(body["results"])


def test_filters_alone_and_together(api: APIClient) -> None:
    anna, boris = member(), member()
    company = uuid4()
    with acting_as(anna):
        record(AuditAction.COMPANY_VIEWED, company_id=company)
        record(AuditAction.DASHBOARD_VIEWED)
    with acting_as(boris):
        record(AuditAction.COMPANY_VIEWED, company_id=company)
    record(AuditAction.EVENT_RETRIED)

    def seqs(**params: str) -> list[str]:
        return [r["action"] for r in api.get(VIEW, params).json()["results"]]

    assert seqs(actor=str(anna.pk)) == ["dashboard_viewed", "company_viewed"]
    assert seqs(actor="system", action="event_retried") == ["event_retried"]
    assert "staff_changed" in seqs(actor="system")  # заведение сотрудников в тесте
    assert seqs(company=str(company)) == ["company_viewed", "company_viewed"]
    assert seqs(company=str(company), actor=str(boris.pk)) == ["company_viewed"]
    assert seqs(action="dashboard_viewed") == ["dashboard_viewed"]
    details = last().details
    assert details["action"] == "dashboard_viewed" and details["actor"] is None


def test_period_and_paging(api: APIClient) -> None:
    for _ in range(3):
        record(AuditAction.EVENT_RETRIED)
    now = datetime.now(UTC)
    future = (now + timedelta(days=1)).isoformat()
    past = (now - timedelta(days=1)).isoformat()
    assert api.get(VIEW, {"from": future}).json()["count"] == 0
    assert api.get(VIEW, {"from": past, "to": future}).json()["count"] >= 3

    page = api.get(VIEW, {"limit": 2, "offset": 1}).json()
    assert len(page["results"]) == 2 and page["count"] > 2
    assert last().details["limit"] == 2 and last().details["offset"] == 1


@pytest.mark.parametrize(
    "params",
    [
        {"from": "2026-12-20T10:00"},  # без пояса
        {"from": "2026-12-20T10:00Z", "to": "2026-12-20T09:00Z"},
        {"action": "boss"},
        {"actor": "anna"},
        {"company": "x"},
        {"limit": "500"},
        {"offset": "-1"},
    ],
)
def test_bad_query_is_400_and_not_logged(api: APIClient, params: dict[str, str]) -> None:
    before = AuditEntry.objects.count()
    assert api.get(VIEW, params).status_code == 400
    assert AuditEntry.objects.count() == before


def test_chain_check_is_logged_after_counting(api: APIClient) -> None:
    record(AuditAction.EVENT_RETRIED)
    before = AuditEntry.objects.count()

    body = api.get(CHAIN).json()

    assert body["ok"] is True and body["entries"] == before
    entry = last()
    assert entry.seq == before + 1  # запись о проверке — после подсчёта
    assert entry.details == {"view": "chain", "result": "ok", "entries": before}


def test_staff_changed_details_hold_only_field_names(api: APIClient) -> None:
    admin = member(StaffRole.ADMIN)
    target = member()
    target.full_name = "Секретное Имя"
    with acting_as(admin):
        target.save()
    row = next(
        r
        for r in api.get(VIEW, {"action": "staff_changed"}).json()["results"]
        if r["object_id"] == str(target.pk)
    )
    assert "Секретное Имя" not in str(row["details"])


@pytest.mark.parametrize("role", [r for r in StaffRole if r is not StaffRole.AUDITOR])
def test_other_roles_get_403(role: StaffRole) -> None:
    client = client_of(member(role))
    assert client.get(VIEW).status_code == 403
    assert client.get(CHAIN).status_code == 403


def test_blocked_auditor_403_and_anonymous_401(auditor: StaffMember) -> None:
    client = client_of(auditor)
    auditor.is_blocked, auditor.blocked_at = True, datetime.now(UTC)
    auditor.save()
    assert client.get(VIEW).status_code == 403
    assert APIClient().get(CHAIN).status_code == 401
