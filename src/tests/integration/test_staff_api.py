"""API администрирования сотрудников: формат, ошибки и права ролей (#124, ADR-0002)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from support import staff_admin as ops
from support.models import AuditEntry, StaffMember
from support.services.visibility import StaffRole
from tests.integration.test_staff_admin import T0, client_for, staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin() -> StaffMember:
    return staff(StaffRole.ADMIN)


@pytest.fixture
def api(admin: StaffMember) -> APIClient:
    return client_for(admin)


def test_api_lists_without_uid(api: APIClient, admin: StaffMember) -> None:
    staff(StaffRole.OPERATOR, "zed@osla.example", yandex_uid="uid-777-secret")
    staff(StaffRole.LEAD, "abe@osla.example", is_blocked=True, blocked_at=T0)
    response = api.get("/api/v1/staff/")
    assert response.status_code == 200
    rows = response.json()
    assert [r["isBlocked"] for r in rows] == [False, False, True]
    zed = next(r for r in rows if r["yandexLogin"] == "zed@osla.example")
    assert zed["bound"] is True and "uid-777-secret" not in str(rows)
    assert set(zed) == {"id", "fullName", "yandexLogin", "role", "bound", "isBlocked", "blockedAt"}
    assert AuditEntry.objects.filter(actor_id=admin.pk).count() == 0  # просмотр не журналируется


def test_api_create_update_block_unblock(api: APIClient) -> None:
    created = api.post(
        "/api/v1/staff/",
        {"fullName": "Анна", "yandexLogin": "anna@osla.example", "role": "operator"},
        format="json",
    )
    assert created.status_code == 201
    pk = created.json()["id"]
    assert created.json()["bound"] is False
    patched = api.patch(f"/api/v1/staff/{pk}/", {"role": "engineer"}, format="json")
    assert patched.status_code == 200 and patched.json()["role"] == "engineer"
    blocked = api.post(f"/api/v1/staff/{pk}/block/")
    assert blocked.status_code == 200 and blocked.json()["isBlocked"] is True
    unblocked = api.post(f"/api/v1/staff/{pk}/unblock/")
    assert unblocked.status_code == 200 and unblocked.json()["blockedAt"] is None


def test_api_errors(api: APIClient, admin: StaffMember) -> None:
    staff(StaffRole.OPERATOR, "anna@osla.example")
    duplicate = api.post(
        "/api/v1/staff/",
        {"fullName": "Анна", "yandexLogin": "anna@other.example", "role": "operator"},
        format="json",
    )
    assert duplicate.status_code == 400 and "уже есть" in duplicate.json()["detail"]
    assert api.post("/api/v1/staff/", {"role": "boss"}, format="json").status_code == 400
    assert (
        api.patch(f"/api/v1/staff/{uuid4()}/", {"fullName": "X"}, format="json").status_code == 404
    )
    assert api.post(f"/api/v1/staff/{admin.pk}/block/").status_code == 400
    long_name = api.patch(f"/api/v1/staff/{admin.pk}/", {"fullName": "Я" * 201}, format="json")
    assert long_name.status_code == 400


def test_api_maps_model_validation(api: APIClient, admin: StaffMember, monkeypatch: Any) -> None:
    from django.core.exceptions import ValidationError

    def broken(*args: Any, **kwargs: Any) -> StaffMember:
        raise ValidationError({"yandex_login": ["Слишком длинный"]})

    monkeypatch.setattr(ops, "create_staff", broken)
    response = api.post(
        "/api/v1/staff/",
        {"fullName": "Анна", "yandexLogin": "anna@osla.example", "role": "operator"},
        format="json",
    )
    assert response.status_code == 400 and response.json() == {"yandexLogin": ["Слишком длинный"]}


def test_api_author_blocked_after_permission_check_gets_403(
    api: APIClient, admin: StaffMember, monkeypatch: Any
) -> None:
    def refused(*args: Any, **kwargs: Any) -> StaffMember:
        raise ops.NotAdminError("Действие доступно только действующему администратору")

    monkeypatch.setattr(ops, "set_blocked", refused)
    assert api.post(f"/api/v1/staff/{admin.pk}/unblock/").status_code == 403


@pytest.mark.parametrize(
    "role", [StaffRole.LEAD, StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.AUDITOR]
)
def test_other_roles_get_403(role: StaffRole) -> None:
    member = staff(role)
    other = client_for(member)
    assert other.get("/api/v1/staff/").status_code == 403
    assert (
        other.patch(f"/api/v1/staff/{member.pk}/", {"fullName": "X"}, format="json").status_code
        == 403
    )
    assert other.post(f"/api/v1/staff/{member.pk}/block/").status_code == 403


def test_blocked_admin_gets_403() -> None:
    blocked = staff(StaffRole.ADMIN, is_blocked=True, blocked_at=T0)
    assert client_for(blocked).get("/api/v1/staff/").status_code == 403


def test_without_console_session_gets_401() -> None:
    assert APIClient().get("/api/v1/staff/").status_code == 401
