"""Вкладка «Права» (#166): права пользователей компании из Core, постранично, в бюджете."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from support.api import company_permissions
from support.core.gateway import CoreContractError
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    CompanyMembership,
    StaffMember,
)
from support.services.visibility import StaffRole
from tests.integration.fake_core import FakeCore, grant

pytestmark = pytest.mark.django_db

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def company() -> ClientCompany:
    return ClientCompany.objects.create(
        id=uuid4(), name="СК Монолит", type="CUSTOMER", core_created_at=T0, core_updated_at=T0
    )


def member(at: ClientCompany, name: str = "Петров Пётр", **over: Any) -> ClientUser:
    user = ClientUser.objects.create(
        id=uuid4(), full_name=name, email="u@example.test", is_active=True, is_blocked=False,
        core_created_at=T0,
    )  # fmt: skip
    CompanyMembership.objects.create(
        company_id=at.id, user=user, type="USER", core_created_at=T0, core_updated_at=T0, **over
    )
    return user


@pytest.fixture
def operator() -> StaffMember:
    return StaffMember.objects.create(
        full_name="Иванова Анна", yandex_login="a@osla.example", role=StaffRole.OPERATOR
    )


@pytest.fixture
def own(operator: StaffMember) -> ClientCompany:
    mine = company()
    CompanyAssignment.objects.create(
        company_id=mine.id, operator=operator, starts_at=timezone.now() - timedelta(days=1)
    )
    return mine


@pytest.fixture
def api(operator: StaffMember) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=operator)  # type: ignore[arg-type]
    return client


@pytest.fixture
def core(mocker: MockerFixture) -> FakeCore:
    fake = FakeCore()
    mocker.patch.object(company_permissions, "_gateway", fake.gateway)
    return fake


def url(at: ClientCompany, query: str = "") -> str:
    return f"/api/v1/companies/{at.id}/permissions/{query}"


def test_rights_come_from_core_for_the_company(
    api: APIClient, own: ClientCompany, core: FakeCore
) -> None:
    user = member(own)
    core.permissions[(str(user.id), str(own.id))] = [
        grant("TASK", "Задачи", create=True, actions={"approve": True, "export": False}),
        grant("DISK", "Диск", read=False),  # ничего не включено — не показываем
    ]

    response = api.get(url(own))

    assert response.status_code == 200
    assert response.json() == {
        "users": [{
            "userId": str(user.id), "name": "Петров Пётр", "roles": None,
            "granted": [{"module": "TASK", "name": "Задачи", "scope": "COMPANY",
                         "actions": ["read", "create", "approve"]}],
        }],
        "total": 1, "nextOffset": None, "denials": None,
    }  # fmt: skip
    assert core.requests[0].url.params["company_id"] == str(own.id)
    entry = AuditEntry.objects.get(action=AuditAction.COMPANY_VIEWED)
    assert (entry.company_id, entry.object_type) == (own.id, "company_permissions")


def test_missing_optional_fields_have_defaults(
    api: APIClient, own: ClientCompany, core: FakeCore
) -> None:
    user = member(own)
    row = grant("CHAT", "Чат")
    for name in ("read", "create", "update", "delete", "scope", "actions"):
        row.pop(name)
    core.permissions[(str(user.id), str(own.id))] = [row, grant("CC", "Согласования")]
    row_true = core.permissions[(str(user.id), str(own.id))][1]
    row_true.update(actions={"sign": "true", "send": 1, "close": True})

    granted = api.get(url(own)).json()["users"][0]["granted"]

    assert granted == [{"module": "CC", "name": "Согласования", "scope": "COMPANY",
                        "actions": ["read", "close"]}]  # fmt: skip


@pytest.mark.parametrize(
    "broken",
    [
        {"actions": ["approve"]},
        {"scope": 5},
        {"read": "yes"},
        {"permission": None},
        {"id": "not-a-uuid"},
    ],
)
def test_contract_errors_become_503(
    api: APIClient, own: ClientCompany, core: FakeCore, broken: dict[str, Any]
) -> None:
    user = member(own)
    core.permissions[(str(user.id), str(own.id))] = [grant() | broken]

    response = api.get(url(own))

    assert response.status_code == 503
    assert "Core не ответил" in response.json()["detail"]


def test_core_failure_is_503(api: APIClient, own: ClientCompany, core: FakeCore) -> None:
    member(own)
    core.fail = 500

    assert api.get(url(own)).status_code == 503


def test_unknown_user_in_core_has_no_rights(
    api: APIClient, own: ClientCompany, core: FakeCore, mocker: MockerFixture
) -> None:
    member(own)
    core.on_request = lambda request: None
    mocker.patch.object(core, "_page", return_value=httpx.Response(404, json={"detail": "нет"}))

    assert api.get(url(own)).json()["users"][0]["granted"] == []


def test_rights_are_read_page_by_page(api: APIClient, own: ClientCompany, core: FakeCore) -> None:
    user = member(own)
    core.permissions[(str(user.id), str(own.id))] = [grant() for _ in range(150)]

    granted = api.get(url(own)).json()["users"][0]["granted"]

    assert len(granted) == 150
    assert [r.url.params["offset"] for r in core.requests] == ["0", "100"]


def test_users_are_paged_in_a_stable_order(
    api: APIClient, own: ClientCompany, core: FakeCore
) -> None:
    for index in range(23):
        member(own, f"Сотрудник {index:02}")
    twins = sorted([member(own, "Аалто Ольга"), member(own, "Аалто Ольга")], key=lambda u: u.id)
    member(own, "Ушедший", removed_at=T0)

    first = api.get(url(own)).json()
    second = api.get(url(own, f"?offset={first['nextOffset']}")).json()
    small = api.get(url(own, "?offset=24&limit=5")).json()

    assert (first["total"], len(first["users"]), first["nextOffset"]) == (25, 20, 20)
    assert [u["userId"] for u in first["users"][:2]] == [str(t.id) for t in twins]
    assert (len(second["users"]), second["nextOffset"]) == (5, None)
    assert second["users"][-1]["name"] == "Сотрудник 22"
    assert (len(small["users"]), small["nextOffset"]) == (1, None)


@pytest.mark.parametrize("query", ["?limit=0", "?limit=21", "?limit=x", "?offset=-1", "?offset=a"])
def test_bad_paging_is_400(api: APIClient, own: ClientCompany, core: FakeCore, query: str) -> None:
    assert api.get(url(own, query)).status_code == 400


def test_budget_stops_calling_core(
    api: APIClient, own: ClientCompany, core: FakeCore, mocker: MockerFixture
) -> None:
    for name in ("А", "Б", "В"):
        member(own, name)
    clock = iter([0.0, 9.0, 16.0])
    mocker.patch("support.api.company_permissions.monotonic", lambda: 0.0)
    mocker.patch("support.core.gateway.monotonic", lambda: next(clock))

    response = api.get(url(own))

    assert response.status_code == 503
    assert len(core.requests) == 2  # третий пользователь — уже после бюджета


def test_each_call_gets_only_the_rest_of_the_budget(
    own: ClientCompany, core: FakeCore, mocker: MockerFixture
) -> None:
    user = member(own)
    mocker.patch("support.core.gateway.monotonic", lambda: 10.0)
    seen: list[Any] = []
    core.on_request = lambda request: seen.append(request.extensions["timeout"])

    core.gateway().permissions(user.id, own.id, deadline=12.5)

    assert seen[0]["read"] == pytest.approx(2.5)


def test_contract_error_class_is_core(own: ClientCompany, core: FakeCore) -> None:
    user = member(own)
    core.permissions[(str(user.id), str(own.id))] = [grant(actions="all")]

    with pytest.raises(CoreContractError, match=r"permissions\[0\]\.actions"):
        core.gateway().permissions(user.id, own.id, deadline=float("inf"))


def test_foreign_and_unknown_companies_are_404(
    api: APIClient, own: ClientCompany, core: FakeCore
) -> None:
    foreign = company()
    member(foreign)
    removed = company()
    CompanyAssignment.objects.create(
        company_id=removed.id,
        operator=StaffMember.objects.get(),
        starts_at=timezone.now() - timedelta(days=1),
    )
    ClientCompany.objects.filter(pk=removed.pk).update(removed_at=T0)

    assert api.get(url(foreign)).status_code == 404
    assert api.get(f"/api/v1/companies/{uuid4()}/permissions/").status_code == 404
    assert api.get(url(removed)).status_code == 404
    assert core.requests == []
    assert not AuditEntry.objects.filter(action=AuditAction.COMPANY_VIEWED).exists()


def test_real_gateway_is_core() -> None:
    from support.core.gateway import CoreGateway

    assert isinstance(company_permissions._gateway(), CoreGateway)
