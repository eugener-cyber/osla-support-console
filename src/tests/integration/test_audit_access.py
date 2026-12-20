"""Права роли приложения и выгрузка журнала для аудитора (ADR-0003)."""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, transaction
from django.http import StreamingHttpResponse
from pytest_mock import MockerFixture
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from support.api.audit import FORMULA_PREFIXES, csv_safe
from support.audit import record
from support.models import AuditAction, AuditEntry, StaffMember
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

URL = "/api/v1/audit/entries/"


def sql(statement: str) -> Any:
    with connection.cursor() as cursor:
        cursor.execute(statement)
        return cursor.fetchone() if cursor.description else None


def denied(statement: str, match: str = "permission denied|must be owner") -> None:
    with pytest.raises(DatabaseError, match=match), transaction.atomic():
        sql(statement)


@contextmanager
def as_role(role: str) -> Iterator[None]:
    sql(f'SET LOCAL ROLE "{role}"')
    try:
        yield
    finally:
        sql("RESET ROLE")


@pytest.fixture
def app_role() -> str:
    """Роль приложения; CREATE ROLE в транзакции теста откатывается вместе с ней."""
    name = f"support_app_{uuid4().hex[:8]}"
    sql(f'CREATE ROLE "{name}" NOLOGIN')
    return name


def member(role: StaffRole = StaffRole.OPERATOR) -> StaffMember:
    uid = uuid4().hex[:8]
    return StaffMember.objects.create(
        full_name=f"С {uid}", yandex_login=f"{uid}@osla.example", role=role
    )


# --- права роли приложения -------------------------------------------------------------------


def test_app_role_can_append_and_update_staff_but_not_change_the_log(app_role: str) -> None:
    person = member()
    record(AuditAction.EXPORT)
    call_command("grant_app_role", app_role, stdout=io.StringIO())

    with as_role(app_role):
        record(AuditAction.COMPANY_VIEWED)  # чтение последней записи и добавление — можно
        person.full_name = "Изменено"
        person.save()  # UPDATE сотрудника — можно
        denied("UPDATE support_auditentry SET object_id = 'x'")
        denied("DELETE FROM support_auditentry")
        denied("TRUNCATE support_auditentry")
        for table in (
            "support_staffmember",
            "support_companyassignment",
            "support_substitution",
            "support_escalation",
        ):
            denied(f"DELETE FROM {table}")
            denied(f"TRUNCATE {table}")
        # Снять защиту нельзя: триггеры и схема принадлежат владельцу.
        denied("ALTER TABLE support_auditentry DISABLE TRIGGER support_auditentry_no_change")
        denied("CREATE TABLE support_shadow (id int)")

    assert AuditEntry.objects.count() >= 3


def test_future_tables_get_rights_through_default_privileges(app_role: str) -> None:
    call_command("grant_app_role", app_role, stdout=io.StringIO())
    sql("CREATE TABLE support_future_table (id int)")  # как будущая миграция владельца

    with as_role(app_role):
        sql("INSERT INTO support_future_table VALUES (1)")
        denied("TRUNCATE support_future_table")


def test_command_can_run_again(app_role: str) -> None:
    out = io.StringIO()
    call_command("grant_app_role", app_role, stdout=out)
    call_command("grant_app_role", app_role, stdout=out)

    assert out.getvalue().count(f"Права выданы роли {app_role}") == 2
    with as_role(app_role):
        denied("DELETE FROM support_auditentry")


def test_command_refuses_unknown_role() -> None:
    with pytest.raises(CommandError, match="нет в БД"):
        call_command("grant_app_role", "no_such_role_" + uuid4().hex[:6])


@pytest.mark.parametrize(
    "make_dangerous",
    [
        lambda r: sql(f'ALTER ROLE "{r}" SUPERUSER'),
        lambda r: sql(f'ALTER ROLE "{r}" CREATEROLE'),
        lambda r: sql(f'GRANT "{sql("SELECT current_user")[0]}" TO "{r}"'),
        lambda r: sql(f'GRANT CREATE ON SCHEMA public TO "{r}"'),
        lambda r: (
            sql("CREATE TABLE support_owned (id int)"),
            sql(f'ALTER TABLE support_owned OWNER TO "{r}"'),
        ),
    ],
    ids=["superuser", "createrole", "member-of-owner", "create-on-schema", "owns-a-table"],
)
def test_command_refuses_role_that_could_lift_the_protection(
    app_role: str, make_dangerous: Callable[[str], Any]
) -> None:
    make_dangerous(app_role)

    with pytest.raises(CommandError, match=app_role):
        call_command("grant_app_role", app_role)


def test_command_refuses_the_owner_itself() -> None:
    owner = sql("SELECT current_user")[0]

    with pytest.raises(CommandError, match="владелец"):
        call_command("grant_app_role", owner)


# --- выгрузка для аудитора -------------------------------------------------------------------


def client_for(role: StaffRole) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=member(role))  # type: ignore[arg-type]
    return client


def csv_period() -> dict[str, str]:
    now = datetime.now(UTC)
    return {
        "from": (now - timedelta(days=1)).isoformat(),
        "to": (now + timedelta(days=1)).isoformat(),
    }


def test_auditor_gets_entries_and_export_is_logged(mocker: MockerFixture) -> None:
    record(AuditAction.COMPANY_VIEWED, company_id=uuid4())
    client = client_for(StaffRole.AUDITOR)
    verify = mocker.patch("support.api.audit.verify_log")

    body = client.get(URL, {"limit": 50}).json()

    assert "chain" not in body
    verify.assert_not_called()  # полный проход журнала — только для CSV (#153)
    assert [e["seq"] for e in body["results"]] == list(range(1, body["count"] + 1))
    export = AuditEntry.objects.order_by("seq").last()
    assert export is not None and export.action == AuditAction.EXPORT
    assert export.actor_role == "auditor"
    assert export.details["limit"] == 50 and export.details["offset"] == 0
    assert export.details["rows"] == body["count"]


@pytest.mark.parametrize("role", [r for r in StaffRole if r is not StaffRole.AUDITOR])
def test_other_roles_cannot_export(role: StaffRole) -> None:
    assert client_for(role).get(URL).status_code == 403


def test_blocked_auditor_cannot_export() -> None:
    auditor = member(StaffRole.AUDITOR)
    client = APIClient()
    client.force_authenticate(user=auditor)  # type: ignore[arg-type]
    auditor.is_blocked, auditor.blocked_at = True, datetime.now(UTC)
    auditor.save()

    assert client.get(URL).status_code == 403


def test_asu_jwt_and_anonymous_cannot_export() -> None:
    token = AccessToken()
    token["user_id"] = str(uuid4())

    assert APIClient().get(URL, headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert APIClient().get(URL).status_code == 401


def test_period_is_half_open(mocker: MockerFixture) -> None:
    t0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    mocker.patch(
        "support.audit.timezone.now", side_effect=[t0 + timedelta(hours=h) for h in range(3)]
    )
    for _ in range(3):
        record(AuditAction.COMPANY_VIEWED)
    mocker.stopall()

    body = (
        client_for(StaffRole.AUDITOR)
        .get(
            URL,
            {
                "from": (t0 + timedelta(hours=1)).isoformat(),
                "to": (t0 + timedelta(hours=2)).isoformat(),
            },
        )
        .json()
    )

    assert [e["seq"] for e in body["results"]] == [2]


@pytest.mark.parametrize(
    "params",
    [
        {"from": "2026-12-01T09:00:00"},
        {"to": "2026-12-01"},
        {"from": "вчера"},
        {"from": "2026-12-02T00:00:00Z", "to": "2026-12-01T00:00:00Z"},
        {"output": "xlsx"},
        {"output": "csv"},
        {"output": "csv", "from": "2026-01-01T00:00:00Z"},
        {"output": "csv", "to": "2026-01-01T00:00:00Z"},
        {"output": "csv", "from": "2025-01-01T00:00:00Z", "to": "2026-01-02T00:00:01Z"},
    ],
    ids=[
        "naive-from",
        "naive-date-to",
        "not-a-date",
        "reversed",
        "unknown-output",
        "csv-no-period",
        "csv-no-end",
        "csv-no-start",
        "csv-over-366-days",
    ],
)
def test_bad_parameters_are_400(params: dict[str, str]) -> None:
    assert client_for(StaffRole.AUDITOR).get(URL, params).status_code == 400


def test_csv_period_of_exactly_366_days_is_allowed() -> None:
    period = {"from": "2025-01-01T00:00:00Z", "to": "2026-01-02T00:00:00Z"}
    response = client_for(StaffRole.AUDITOR).get(URL, {"output": "csv", **period})
    assert response.status_code == 200


def test_csv_refusal_explains_the_period_limit() -> None:
    period = {"from": "2025-01-01T00:00:00Z", "to": "2026-06-01T00:00:00Z"}
    response = client_for(StaffRole.AUDITOR).get(URL, {"output": "csv", **period})
    assert "не больше 366 дней" in str(response.json())
    missing = client_for(StaffRole.AUDITOR).get(URL, {"output": "csv"})
    assert "задайте начало и конец периода" in str(missing.json())


def test_json_page_is_at_most_two_hundred() -> None:
    for _ in range(3):
        record(AuditAction.EXPORT)
    client = client_for(StaffRole.AUDITOR)
    client.get(URL, {"limit": 1000})
    export = AuditEntry.objects.order_by("seq").last()
    assert export is not None and export.details["limit"] == 200


def test_broken_chain_is_reported() -> None:
    record(AuditAction.EXPORT)
    record(AuditAction.EXPORT)
    sql("ALTER TABLE support_auditentry DISABLE TRIGGER support_auditentry_no_change")
    sql("UPDATE support_auditentry SET object_id = 'forged' WHERE seq = 1")

    response = client_for(StaffRole.AUDITOR).get(URL, {"output": "csv", **csv_period()})

    assert response["X-Audit-Chain-Ok"] == "false"


@pytest.mark.parametrize("prefix", FORMULA_PREFIXES, ids=["eq", "plus", "minus", "at", "tab", "cr"])
def test_csv_escapes_cells_that_would_run_as_formulas(prefix: str) -> None:
    record(AuditAction.EXPORT, object_id=f"{prefix}HYPERLINK(1)")

    response = client_for(StaffRole.AUDITOR).get(URL, {"output": "csv", **csv_period()})

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    assert response["X-Audit-Chain-Ok"] == "true"
    assert isinstance(response, StreamingHttpResponse)
    body = b"".join(bytes(chunk) for chunk in response.streaming_content).decode()
    rows = list(csv.DictReader(io.StringIO(body)))
    assert rows[0]["object_id"] == f"'{prefix}HYPERLINK(1)"
    assert rows[0]["details"].startswith("{")
    export = AuditEntry.objects.order_by("seq").last()
    assert export is not None and export.details["output"] == "csv"


def test_csv_safe_leaves_ordinary_values() -> None:
    assert csv_safe("2026-12-01T09:00:00+00:00") == "2026-12-01T09:00:00+00:00"
    assert csv_safe("") == ""


def test_command_before_migrate_explains_what_to_do(app_role: str, mocker: MockerFixture) -> None:
    mocker.patch.object(AuditEntry._meta, "db_table", "support_not_migrated_yet")

    with pytest.raises(CommandError, match="migrate"):
        call_command("grant_app_role", app_role)
