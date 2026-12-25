"""Ядро макросов: журнал, неизменность истории, роль из базы и гонка правок (#331, ADR-0026).

Без ``pytestmark``: тесту с потоками нужна база через ``allow_test_flush``. Права и ответы API —
в ``test_macros.py``.
"""

from __future__ import annotations

import pytest
from django.db import connection, transaction

from support.audit import acting_as
from support.macros import (
    MacroConflictError,
    MacroFields,
    create_macro,
    edit_macro,
    restore_macro,
    set_macro_archived,
)
from support.models import AuditEntry, Macro, MacroVersion, StaffMember
from support.models.audit import AuditAction, AuditBypassError
from support.services.visibility import StaffRole
from support.work_hours import NotAllowedError
from tests.integration.test_applications_service import staff
from tests.integration.test_staffing_race import _queued

GOOD = MacroFields("Пароль", "Вход", "Нажмите «Забыли пароль»", True)
BAD = MacroFields("П", "", "Сломали", True)


@pytest.mark.django_db
def test_restore_adds_a_version_and_the_journal_has_no_text() -> None:
    author, lead = staff(), staff(StaffRole.LEAD)
    macro = create_macro(author, GOOD)
    edit_macro(author, macro.pk, BAD, 1)
    set_macro_archived(author, macro.pk, True, 2)
    set_macro_archived(author, macro.pk, False, 3)

    restored = restore_macro(lead, macro.pk, 1, 4)

    assert (restored.title, restored.category, restored.text) == ("Пароль", "Вход", GOOD.text)
    texts = MacroVersion.objects.order_by("version").values_list("text", flat=True)
    assert list(texts) == [GOOD.text, *["Сломали"] * 3, GOOD.text]
    entries = AuditEntry.objects.filter(action=AuditAction.MACRO_CHANGED).order_by("seq")
    ops = ("created", "edited", "archived", "unarchived", "restored")
    assert [e.details for e in entries] == [
        {"op": op, "macro": str(macro.pk), "version": n} for n, op in enumerate(ops, start=1)
    ]
    assert [e.actor_id for e in entries] == [author.pk] * 4 + [lead.pk]


@pytest.mark.django_db
def test_only_the_lead_restores() -> None:
    author = staff()
    macro = create_macro(author, GOOD)

    # Устаревшая версия отказа по праву не заслоняет (порядок проверок, ADR-0026).
    for version in (1, 99):
        with pytest.raises(NotAllowedError, match="возвращает руководитель"):
            restore_macro(author, macro.pk, 1, version)


@pytest.mark.django_db
def test_role_is_read_from_the_database_not_from_the_object() -> None:
    lead = staff(StaffRole.LEAD)
    macro = create_macro(lead, GOOD)
    with acting_as(lead):
        fresh = StaffMember.objects.get(pk=lead.pk)
        fresh.role = StaffRole.AUDITOR
        fresh.save()

    with pytest.raises(NotAllowedError):
        edit_macro(lead, macro.pk, BAD, 1)


@pytest.mark.django_db
def test_history_cannot_be_edited_or_deleted() -> None:
    author = staff()
    create_macro(author, GOOD)
    version = MacroVersion.objects.get()
    with acting_as(author), pytest.raises(AuditBypassError):
        version.save()
    with pytest.raises(AuditBypassError):
        version.delete()
    for sql in ("UPDATE support_macroversion SET text = ''", "DELETE FROM support_macroversion"):
        with pytest.raises(Exception, match="запрещён"), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(sql)


def test_second_of_two_edits_is_refused(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    author, lead = staff(), staff(StaffRole.LEAD)
    macro = create_macro(author, GOOD)
    refused: list[str] = []

    def second() -> None:
        try:
            edit_macro(lead, macro.pk, GOOD, 1)
        except MacroConflictError as error:
            refused.append(str(error))

    _queued(
        "SELECT id FROM support_macro WHERE id = %s FOR UPDATE", [str(macro.pk)],
        lambda: edit_macro(author, macro.pk, BAD, 1), second,
    )  # fmt: skip

    assert len(refused) == 1 and "уже изменили" in refused[0]
    assert Macro.objects.get().text == "Сломали" and MacroVersion.objects.count() == 2
