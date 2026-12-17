"""Журнал доступа: цепочка, запрет изменений, журналирование моделей (ADR-0003)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from support.audit import SYSTEM, acting_as, record
from support.models import (
    AuditAction,
    AuditEntry,
    CompanyAssignment,
    Escalation,
    StaffMember,
    Substitution,
)
from support.models.audit import CHAIN_COLUMNS, AuditBypassError
from support.models.staff import JournaledModel
from support.services.audit_chain import GENESIS_HASH, BrokenReason, verify_chain
from support.services.visibility import StaffRole

TABLE = "support_auditentry"


def chain_ok() -> bool:
    return verify_chain(e.chain_entry() for e in AuditEntry.objects.order_by("seq")).ok


def sql(statement: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(statement)


def operator() -> StaffMember:
    uid = uuid4().hex[:8]
    return StaffMember.objects.create(
        full_name=f"Оператор {uid}", yandex_login=f"{uid}@osla.example", role=StaffRole.OPERATOR
    )


# --- цепочка ---------------------------------------------------------------------------------


@pytest.mark.django_db
def test_records_form_a_chain_from_genesis() -> None:
    first = record(AuditAction.COMPANY_VIEWED, company_id=uuid4())
    second = record(AuditAction.EXPORT, details={"rows": 3})

    assert (first.seq, first.prev_hash) == (1, GENESIS_HASH)
    assert (second.seq, second.prev_hash) == (2, first.hash)
    assert (first.actor_id, first.actor_role) == (None, "system")
    assert repr(SYSTEM) == "SYSTEM"
    assert chain_ok()


@pytest.mark.django_db
def test_staff_member_is_recorded_as_actor() -> None:
    lead = StaffMember.objects.create(
        full_name="Руководитель", yandex_login="lead@osla.example", role=StaffRole.LEAD
    )

    with acting_as(lead):
        entry = record(AuditAction.COMPANY_VIEWED)

    assert (entry.actor_id, entry.actor_role) == (lead.id, "lead")


def test_every_column_is_hashed() -> None:
    columns = {f.attname for f in AuditEntry._meta.concrete_fields} - CHAIN_COLUMNS
    sample = AuditEntry(occurred_at=timezone.now(), actor_role="system", action="export")

    assert set(sample.chain_record()) == columns == set(TAMPER)


TAMPER = {
    "occurred_at": "occurred_at = occurred_at + interval '1 second'",
    "actor_id": "actor_id = gen_random_uuid()",
    "actor_role": "actor_role = 'lead'",
    "action": "action = 'export'",
    "company_id": "company_id = gen_random_uuid()",
    "object_type": "object_type = 'forged'",
    "object_id": "object_id = 'forged'",
    "details": """details = '{"op": "forged"}'""",
}


@pytest.mark.django_db
@pytest.mark.parametrize("column", sorted(TAMPER))
def test_tampering_any_column_breaks_the_chain(column: str) -> None:
    record(AuditAction.COMPANY_VIEWED, company_id=uuid4(), object_type="t", object_id="1")
    record(AuditAction.EXPORT)
    assert chain_ok()

    # Как злоумышленник с правами владельца: снять триггер и править напрямую (в транзакции теста).
    sql(f"ALTER TABLE {TABLE} DISABLE TRIGGER support_auditentry_no_change")
    sql(f"UPDATE {TABLE} SET {TAMPER[column]} WHERE seq = 1")

    result = verify_chain(e.chain_entry() for e in AuditEntry.objects.order_by("seq"))
    assert (result.ok, result.index, result.reason) == (False, 0, BrokenReason.HASH_MISMATCH)


@pytest.mark.django_db
def test_strings_are_normalized_to_nfc_at_any_depth() -> None:
    decomposed = "й"  # «й» из двух кодовых точек

    entry = record(AuditAction.EXPORT, details={decomposed: [{"note": decomposed}]})

    assert entry.details == {"й": [{"note": "й"}]}
    assert chain_ok()


# --- запрет изменений ------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    "statement",
    [f"UPDATE {TABLE} SET object_id = 'x'", f"DELETE FROM {TABLE}", f"TRUNCATE {TABLE}"],
    ids=["update", "delete", "truncate"],
)
def test_database_rejects_changes_to_the_log(statement: str) -> None:
    record(AuditAction.EXPORT)

    with pytest.raises(DatabaseError, match="запрещён"), transaction.atomic():
        sql(statement)


@pytest.mark.django_db
def test_orm_cannot_change_the_log() -> None:
    entry = record(AuditAction.EXPORT)
    entries = AuditEntry.objects.all()

    for attempt in (
        lambda: entries.update(object_id="x"),
        lambda: entries.delete(),
        lambda: entries.bulk_create([AuditEntry()]),
        lambda: entries.bulk_update([entry], ["object_id"]),
        entry.save,
        entry.delete,
    ):
        with pytest.raises(AuditBypassError):
            attempt()


# --- журналирование моделей ------------------------------------------------------------------


@pytest.mark.django_db
def test_assignment_change_is_recorded_with_changed_fields() -> None:
    company, now = uuid4(), timezone.now()
    assignment = CompanyAssignment.objects.create(
        company_id=company, operator=operator(), starts_at=now
    )
    assignment.ends_at = now + timedelta(days=1)
    assignment.save()

    created, updated = AuditEntry.objects.filter(action=AuditAction.ASSIGNMENT_CHANGED).order_by(
        "seq"
    )
    assert created.company_id == updated.company_id == company
    assert created.object_id == updated.object_id == str(assignment.pk)
    assert created.details == {"op": "created", "fields": []}
    assert updated.details == {"op": "updated", "fields": ["ends_at"]}


@pytest.mark.django_db
def test_staff_change_records_field_names_but_not_values() -> None:
    member = operator()
    member.full_name = "Новое Имя"
    member.save()

    entry = AuditEntry.objects.filter(action=AuditAction.STAFF_CHANGED).order_by("seq").last()
    assert entry is not None
    assert entry.details == {"op": "updated", "fields": ["full_name"]}
    assert "Новое Имя" not in str(entry.chain_record())


@pytest.mark.django_db
def test_change_without_actor_is_rejected_and_nothing_saved() -> None:
    with acting_as(None), pytest.raises(AuditBypassError, match="acting_as"):
        StaffMember.objects.create(full_name="x", yandex_login="x@osla.example", role="lead")

    assert not StaffMember.objects.exists()
    assert not AuditEntry.objects.exists()


@pytest.mark.django_db
def test_rolled_back_change_leaves_no_log_entry() -> None:
    with pytest.raises(RuntimeError), transaction.atomic():
        CompanyAssignment.objects.create(
            company_id=uuid4(), operator=operator(), starts_at=timezone.now()
        )
        raise RuntimeError("действие отменено")

    assert not AuditEntry.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("model", [StaffMember, CompanyAssignment, Substitution, Escalation])
def test_journaled_models_forbid_bypassing_save(model: type[JournaledModel]) -> None:
    rows = model._default_manager.all()

    for attempt in (
        lambda: rows.update(updated_at=timezone.now()),
        lambda: rows.delete(),
        lambda: rows.bulk_create([]),
        lambda: rows.bulk_update([], ["updated_at"]),
        lambda: model().delete(),
    ):
        with pytest.raises(AuditBypassError):
            attempt()


@pytest.mark.django_db
def test_database_rejects_deleting_journaled_rows() -> None:
    operator()

    with pytest.raises(DatabaseError, match="DELETE запрещён"), transaction.atomic():
        sql("DELETE FROM support_staffmember")


# --- команда проверки ------------------------------------------------------------------------


@pytest.mark.django_db
def test_verify_command_reports_empty_intact_and_broken_log() -> None:
    out = StringIO()
    call_command("audit_verify", stdout=out)
    assert "пуст" in out.getvalue()

    last = [record(AuditAction.EXPORT) for _ in range(3)][-1]
    out = StringIO()
    call_command("audit_verify", stdout=out)
    assert f"3 записей, последний hash={last.hash}" in out.getvalue()

    sql(f"ALTER TABLE {TABLE} DISABLE TRIGGER support_auditentry_no_change")
    sql(f"UPDATE {TABLE} SET object_id = 'forged' WHERE seq = 2")
    with pytest.raises(CommandError, match="seq=2: хеш не сходится"):
        call_command("audit_verify")


# --- конкурентная запись ---------------------------------------------------------------------


@pytest.fixture
def restore_truncate_guard(django_db_blocker: pytest.FixtureRequest) -> Iterator[None]:
    """Возвращает запрет TRUNCATE после очистки базы pytest-django (см. allow_test_flush)."""
    yield
    with django_db_blocker.unblock():  # type: ignore[attr-defined]
        sql(f"ALTER TABLE {TABLE} ENABLE TRIGGER support_auditentry_no_truncate")


@pytest.fixture
def allow_test_flush(transactional_db: None) -> Iterator[None]:
    """pytest-django чистит базу после теста через TRUNCATE, который триггер запрещает.

    Триггер снимается только на время этой очистки и сразу возвращается фикстурой
    ``restore_truncate_guard``. Обхода в самом триггере нет (ADR-0003).
    """
    yield
    sql(f"ALTER TABLE {TABLE} DISABLE TRIGGER support_auditentry_no_truncate")


def test_concurrent_writers_keep_the_chain_continuous(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    writers, per_writer = 20, 10
    start = threading.Barrier(writers)

    def write() -> None:
        try:
            start.wait()
            with acting_as(SYSTEM):
                for _ in range(per_writer):
                    record(AuditAction.COMPANY_VIEWED, company_id=uuid4())
        finally:
            connection.close()

    with ThreadPoolExecutor(writers) as pool:
        for future in [pool.submit(write) for _ in range(writers)]:
            future.result()

    seqs = list(AuditEntry.objects.order_by("seq").values_list("seq", flat=True))
    assert seqs == list(range(1, writers * per_writer + 1))
    assert chain_ok()


@pytest.mark.django_db
def test_truncate_guard_is_back_after_the_concurrent_test() -> None:
    with pytest.raises(DatabaseError, match="TRUNCATE запрещён"), transaction.atomic():
        sql(f"TRUNCATE {TABLE}")
