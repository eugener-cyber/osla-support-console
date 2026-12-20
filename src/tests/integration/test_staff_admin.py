"""Администрирование сотрудников: сервис, API и команда create_admin (#124, ADR-0002)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone
from rest_framework.test import APIClient

from support import staff_admin as ops
from support.models import (
    Application,
    AuditEntry,
    CompanyAssignment,
    Escalation,
    StaffMember,
    Substitution,
)
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def staff(role: StaffRole, login: str | None = None, **extra: Any) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role}", role=role,
        yandex_login=login or f"{role}-{uuid4().hex[:8]}@osla.example", **extra,
    )  # fmt: skip


def client_for(member: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=member)  # type: ignore[arg-type]
    return api


@pytest.fixture
def admin() -> StaffMember:
    return staff(StaffRole.ADMIN)


def changes(member: StaffMember) -> list[dict[str, Any]]:
    return [
        e.details
        for e in AuditEntry.objects.filter(action="staff_changed", object_id=str(member.pk))
    ]


# --- заведение и логин ---


def test_admin_creates_staff_with_normalized_login(admin: StaffMember) -> None:
    created = ops.create_staff(admin, "  Анна Петрова ", " Anna@OSLA.example ", "operator")
    assert (created.full_name, created.yandex_login, created.role) == (
        "Анна Петрова", "anna@osla.example", "operator",
    )  # fmt: skip
    assert created.yandex_uid is None and not created.is_blocked
    entry = AuditEntry.objects.get(action="staff_changed", object_id=str(created.pk))
    assert entry.actor_id == admin.pk and entry.details["op"] == "created"


@pytest.mark.parametrize("login", ["anna@osla.example", "ANNA@osla.example", "anna@other.example"])
def test_same_name_before_at_is_a_duplicate(admin: StaffMember, login: str) -> None:
    staff(StaffRole.OPERATOR, "anna@osla.example", is_blocked=True, blocked_at=T0)
    with pytest.raises(ops.StaffRuleError, match="уже есть"):
        ops.create_staff(admin, "Анна", login, "operator")


def test_name_that_only_starts_the_same_is_not_a_duplicate(admin: StaffMember) -> None:
    staff(StaffRole.OPERATOR, "anna@osla.example")
    assert ops.create_staff(admin, "Аннабель", "annabel@osla.example", "operator").pk


@pytest.mark.parametrize(
    "login", ["anna", "anna@", "@osla.example", "an na@osla.example", " ", "anna@b@osla.example"]
)
def test_login_needs_name_and_domain(admin: StaffMember, login: str) -> None:
    with pytest.raises(ops.StaffRuleError, match="имя@домен"):
        ops.create_staff(admin, "Анна", login, "operator")


def test_name_and_role_are_checked(admin: StaffMember) -> None:
    with pytest.raises(ops.StaffRuleError, match="ФИО"):
        ops.create_staff(admin, "  ", "anna@osla.example", "operator")
    with pytest.raises(ops.StaffRuleError, match="роль"):
        ops.create_staff(admin, "Анна", "anna@osla.example", "boss")


# --- правка ---


def test_login_changes_only_before_first_sign_in(admin: StaffMember) -> None:
    fresh = staff(StaffRole.OPERATOR, "anna@osla.example")
    updated = ops.update_staff(
        admin, fresh.pk, ops.StaffChanges(yandex_login="anna.p@osla.example")
    )
    assert updated.yandex_login == "anna.p@osla.example"
    bound = staff(StaffRole.OPERATOR, "boris@osla.example", yandex_uid="42")
    with pytest.raises(ops.StaffRuleError, match="до первого входа"):
        ops.update_staff(admin, bound.pk, ops.StaffChanges(yandex_login="b@osla.example"))
    # Тот же логин в другом регистре — не смена.
    same = ops.update_staff(admin, bound.pk, ops.StaffChanges(yandex_login="BORIS@osla.example"))
    assert same.yandex_login == "boris@osla.example"


def test_changed_login_must_not_collide(admin: StaffMember) -> None:
    staff(StaffRole.OPERATOR, "anna@osla.example")
    other = staff(StaffRole.OPERATOR, "boris@osla.example")
    with pytest.raises(ops.StaffRuleError, match="уже есть"):
        ops.update_staff(admin, other.pk, ops.StaffChanges(yandex_login="anna@other.example"))


def test_update_journals_field_names_and_skips_no_op(admin: StaffMember) -> None:
    member = staff(StaffRole.OPERATOR)
    ops.update_staff(admin, member.pk, ops.StaffChanges(full_name="Новое ФИО", role="engineer"))
    ops.update_staff(admin, member.pk, ops.StaffChanges(full_name="Новое ФИО", role="engineer"))
    updates = [d for d in changes(member) if d["op"] == "updated"]
    assert updates == [{"op": "updated", "fields": ["full_name", "role"]}]


def test_role_change_is_blocked_by_clients(admin: StaffMember) -> None:
    now = timezone.now()
    am = staff(StaffRole.OPERATOR)
    other = staff(StaffRole.OPERATOR)
    engineer = staff(StaffRole.ENGINEER)
    CompanyAssignment.objects.create(
        company_id=uuid4(), operator=am, starts_at=now + timedelta(days=1)
    )
    Substitution.objects.create(
        absent=other, substitute=am, starts_at=now, ends_at=now + timedelta(days=2)
    )
    Escalation.objects.create(
        company_id=uuid4(), engineer=engineer, opened_by=am, opened_at=now,
        due_at=now + timedelta(days=1),
    )  # fmt: skip
    with pytest.raises(ops.StaffRuleError) as error:
        ops.update_staff(admin, am.pk, ops.StaffChanges(role="lead"))
    assert "закрепления компаний: 1" in str(error.value)
    assert "замещения: 1" in str(error.value)
    with pytest.raises(ops.StaffRuleError, match="незакрытые эскалации: 1"):
        ops.update_staff(admin, engineer.pk, ops.StaffChanges(role="operator"))
    with pytest.raises(ops.StaffRuleError, match="замещения: 1"):
        ops.update_staff(admin, other.pk, ops.StaffChanges(role="lead"))


def application(assignee: StaffMember, status: str) -> Application:
    made = Application(
        source="phone", received_at=T0, organization="ООО Ромашка", inn="7707083893",
        contact_name="Контакт", contact_phone="+7 900", status=status,
        assignee=assignee, assigned_at=T0,
    )  # fmt: skip
    if status == "rejected":
        made.closed_at, made.reject_reason = T0, "no_answer"
    made.save()
    return made


def test_open_applications_block_role_change(admin: StaffMember) -> None:
    am = staff(StaffRole.OPERATOR)
    application(am, "rejected")
    assert ops.role_blockers(am, timezone.now(), set()) == []
    application(am, "in_work")
    application(am, "new")
    assert ops.role_blockers(am, timezone.now(), set()) == ["открытые заявки: 2"]


def test_ended_clients_do_not_block(admin: StaffMember) -> None:
    now = timezone.now()
    am = staff(StaffRole.OPERATOR)
    other = staff(StaffRole.OPERATOR)
    CompanyAssignment.objects.create(
        company_id=uuid4(), operator=am, starts_at=now - timedelta(days=2), ends_at=now
    )
    Substitution.objects.create(
        absent=am, substitute=other, starts_at=now - timedelta(days=2), ends_at=now
    )
    assert ops.update_staff(admin, am.pk, ops.StaffChanges(role="lead")).role == "lead"


def test_admin_cannot_change_own_role(admin: StaffMember) -> None:
    with pytest.raises(ops.StaffRuleError, match="Свою роль"):
        ops.update_staff(admin, admin.pk, ops.StaffChanges(role="lead"))
    # Своё ФИО — можно.
    assert (
        ops.update_staff(admin, admin.pk, ops.StaffChanges(full_name="Админ")).full_name == "Админ"
    )


# --- блокировка ---


def test_block_and_unblock(admin: StaffMember) -> None:
    member = staff(StaffRole.OPERATOR)
    blocked = ops.set_blocked(admin, member.pk, blocked=True)
    assert blocked.is_blocked and blocked.blocked_at is not None
    again = ops.set_blocked(admin, member.pk, blocked=True)
    assert again.blocked_at == blocked.blocked_at
    unblocked = ops.set_blocked(admin, member.pk, blocked=False)
    assert not unblocked.is_blocked and unblocked.blocked_at is None
    assert [d["fields"] for d in changes(member) if d["op"] == "updated"] == [
        ["blocked_at", "is_blocked"], ["blocked_at", "is_blocked"],
    ]  # fmt: skip


def test_admin_cannot_block_self(admin: StaffMember) -> None:
    with pytest.raises(ops.StaffRuleError, match="Себя"):
        ops.set_blocked(admin, admin.pk, blocked=True)


def test_last_active_admin_cannot_be_blocked_or_demoted(admin: StaffMember) -> None:
    # Автор и цель — разные администраторы; цель последняя действующая, если автор уже
    # заблокирован. Так бывает при встречных запросах: в сервисе автор перечитывается под
    # блокировкой и отсекается раньше, поэтому правило проверяем на самой функции.
    other = staff(StaffRole.ADMIN)
    assert ops._last_admin(other) is False
    ops.set_blocked(admin, other.pk, blocked=True)
    assert ops._last_admin(admin) is True
    assert ops._last_admin(other) is False  # заблокированный — не «последний действующий»
    assert ops._last_admin(staff(StaffRole.LEAD)) is False


def test_last_admin_rule_in_operations(admin: StaffMember, monkeypatch: Any) -> None:
    target = staff(StaffRole.ADMIN)
    monkeypatch.setattr(ops, "_last_admin", lambda member: member.pk == target.pk)
    with pytest.raises(ops.StaffRuleError, match="последний"):
        ops.set_blocked(admin, target.pk, blocked=True)
    with pytest.raises(ops.StaffRuleError, match="последний"):
        ops.update_staff(admin, target.pk, ops.StaffChanges(role="lead"))


def test_blocked_author_is_refused(admin: StaffMember) -> None:
    member = staff(StaffRole.OPERATOR)
    other = staff(StaffRole.ADMIN)
    ops.set_blocked(other, admin.pk, blocked=True)
    with pytest.raises(ops.NotAdminError):
        ops.set_blocked(admin, member.pk, blocked=True)
    with pytest.raises(ops.NotAdminError):
        ops.create_staff(admin, "Анна", "anna@osla.example", "operator")


# --- create_admin ---


def test_create_admin_only_without_active_admins() -> None:
    staff(StaffRole.ADMIN, "old@osla.example", is_blocked=True, blocked_at=T0)
    call_command("create_admin", "--login", "Root@OSLA.example", "--name", "Первый админ")
    created = StaffMember.objects.get(yandex_login="root@osla.example")
    assert created.role == "admin"
    entry = AuditEntry.objects.get(action="staff_changed", object_id=str(created.pk))
    assert entry.actor_id is None  # система
    with pytest.raises(CommandError, match="уже есть"):
        call_command("create_admin", "--login", "second@osla.example", "--name", "Второй")


def test_create_admin_checks_login() -> None:
    with pytest.raises(CommandError, match="имя@домен"):
        call_command("create_admin", "--login", "root", "--name", "Админ")
