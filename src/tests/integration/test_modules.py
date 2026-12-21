"""Выключатель модулей консоли (#193, ADR-0018)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from support.models import AuditAction, AuditEntry, ConsoleModule, ModuleKey, StaffMember
from support.modules import enabled_modules, module_enabled, toggle
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

LIST = "/api/v1/modules/"
CRM = "/api/v1/modules/crm/"


def staff(role: StaffRole) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role}", role=role, yandex_login=f"{uuid4().hex[:8]}@osla.example"
    )


def client_for(member: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=member)  # type: ignore[arg-type]
    return api


def toggles() -> list[dict[str, Any]]:
    return [
        e.details
        for e in AuditEntry.objects.filter(action=AuditAction.MODULE_TOGGLED).order_by("seq")
    ]


def test_crm_is_off_after_migration() -> None:
    assert ConsoleModule.objects.get(key=ModuleKey.CRM).enabled is False
    assert module_enabled(ModuleKey.CRM) is False
    assert enabled_modules() == {"crm": False}


def test_missing_row_reads_as_off() -> None:
    ConsoleModule.objects.all().delete()
    assert module_enabled(ModuleKey.CRM) is False
    assert enabled_modules() == {"crm": False}


def test_admin_lists_modules() -> None:
    response = client_for(staff(StaffRole.ADMIN)).get(LIST)
    assert response.status_code == 200
    assert response.json() == [
        {"key": "crm", "name": "Продажи (CRM)", "enabled": False, "changedAt": None,
         "changedBy": None},
    ]  # fmt: skip


def test_admin_toggles_and_journal_keeps_old_and_new_value() -> None:
    admin = staff(StaffRole.ADMIN)
    api = client_for(admin)
    on = api.put(CRM, {"enabled": True}, format="json")
    assert on.status_code == 200
    assert on.json()["enabled"] is True
    assert on.json()["changedBy"] == {"id": str(admin.pk), "fullName": admin.full_name}
    assert module_enabled(ModuleKey.CRM) is True
    api.put(CRM, {"enabled": False}, format="json")
    assert toggles() == [
        {"key": "crm", "from": "off", "to": "on"},
        {"key": "crm", "from": "on", "to": "off"},
    ]
    entry = AuditEntry.objects.filter(action=AuditAction.MODULE_TOGGLED).first()
    assert entry is not None
    assert (entry.actor_id, entry.object_type, entry.object_id) == (admin.pk, "module", "crm")


def test_same_value_writes_nothing() -> None:
    api = client_for(staff(StaffRole.ADMIN))
    response = api.put(CRM, {"enabled": False}, format="json")
    assert response.status_code == 200
    assert response.json()["changedAt"] is None
    assert toggles() == []


def test_toggle_creates_missing_row() -> None:
    ConsoleModule.objects.all().delete()
    module = toggle(staff(StaffRole.ADMIN), ModuleKey.CRM, True)
    assert module.enabled is True
    assert module_enabled(ModuleKey.CRM) is True


@pytest.mark.parametrize(
    "role", [StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.LEAD, StaffRole.AUDITOR]
)
def test_only_admin(role: StaffRole) -> None:
    api = client_for(staff(role))
    assert api.get(LIST).status_code == 403
    assert api.put(CRM, {"enabled": True}, format="json").status_code == 403
    assert module_enabled(ModuleKey.CRM) is False


def test_unknown_module_and_bad_body() -> None:
    api = client_for(staff(StaffRole.ADMIN))
    assert api.put("/api/v1/modules/bot/", {"enabled": True}, format="json").status_code == 404
    assert api.put(CRM, {"enabled": "maybe"}, format="json").status_code == 400
    assert api.put(CRM, {}, format="json").status_code == 400
    assert toggles() == []


def test_me_reports_modules() -> None:
    admin = staff(StaffRole.ADMIN)
    operator = client_for(staff(StaffRole.OPERATOR))
    assert operator.get("/api/v1/me/").json()["modules"] == {"crm": False}
    toggle(admin, ModuleKey.CRM, True)
    assert operator.get("/api/v1/me/").json()["modules"] == {"crm": True}


def test_module_reads_as_its_name() -> None:
    assert str(ConsoleModule.objects.get(key=ModuleKey.CRM)) == "Продажи (CRM)"
