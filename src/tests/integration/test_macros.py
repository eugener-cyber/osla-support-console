"""Макросы: права, личные и общие, история и возврат версии (#331, ADR-0026)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from django.db import connection, transaction
from rest_framework.test import APIClient

from support.audit import acting_as
from support.macros import MacroFields, edit_macro
from support.models import AuditEntry, Macro, MacroVersion, StaffMember
from support.models.audit import AuditAction, AuditBypassError
from support.services.visibility import StaffRole
from support.work_hours import NotAllowedError
from tests.integration.test_applications_service import staff

pytestmark = pytest.mark.django_db

URL = "/api/v1/macros/"
BODY = {"title": "Пароль", "category": "Вход", "text": "Нажмите «Забыли пароль»", "shared": True}
ACTIONS = ("edit", "archive", "restore")


def client_of(who: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=who)  # type: ignore[arg-type]
    return api


def make(who: StaffMember, **over: Any) -> dict[str, Any]:
    response = client_of(who).post(URL, BODY | over, format="json")
    assert response.status_code == 201, response.content
    data: dict[str, Any] = response.json()
    return data


def act(who: StaffMember, action: str, macro: dict[str, Any], **over: Any) -> Any:
    url, version = f"{URL}{macro['id']}/", {"version": macro["version"]}
    api = client_of(who)
    if action == "edit":
        content = {k: macro[k] for k in BODY}
        return api.put(url, content | version | over, format="json")
    if action == "history":
        return api.get(url + "history/")
    body: dict[str, Any] = {"archived": True} if action == "archive" else {"to": 1}
    return api.post(f"{url}{action}/", body | version | over, format="json")


def ok(response: Any) -> Any:
    assert response.status_code == 200, response.content
    return response.json()


@pytest.mark.parametrize(
    "role", [StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.COMMERCIAL, StaffRole.LEAD]
)
def test_those_who_answer_create_and_use(role: StaffRole) -> None:
    author = staff(role)
    macro = make(author)

    assert macro["canEdit"] and macro["version"] == 1
    assert macro["author"] == {"id": str(author.pk), "fullName": author.full_name}
    [seen] = client_of(staff(StaffRole.ENGINEER)).get(URL).json()
    assert seen == macro | {"canEdit": False}


@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.AUDITOR, StaffRole.SALES, None])
def test_other_roles_and_the_blocked_are_refused_everywhere(role: StaffRole | None) -> None:
    macro = make(staff())
    who = staff(role) if role else staff(StaffRole.LEAD, is_blocked=True)
    api = client_of(who)

    codes = [api.get(URL).status_code, api.post(URL, BODY, format="json").status_code]
    codes += [act(who, action, macro).status_code for action in (*ACTIONS, "history")]

    assert codes == [403] * 6
    assert MacroVersion.objects.count() == 1


def test_private_macro_does_not_exist_for_others_even_the_lead() -> None:
    macro = make(staff(), shared=False)
    # Устаревшая версия не должна ответить 409 и выдать, что макрос есть.
    stale = macro | {"version": 99}
    for who in (staff(StaffRole.LEAD), staff(StaffRole.ENGINEER)):
        assert client_of(who).get(URL).json() == []
        assert act(who, "edit", stale).status_code == 404
        assert act(who, "archive", stale).status_code == 404
    lead = staff(StaffRole.LEAD)
    assert act(lead, "history", macro).status_code == 404
    assert act(lead, "restore", stale).status_code == 404


def test_history_and_restore_hide_existence_from_those_who_are_not_the_lead() -> None:
    author = staff()
    macro = make(author)
    missing = macro | {"id": str(uuid4())}

    for action in ("history", "restore"):
        for target in (macro, missing):
            assert act(author, action, target).status_code == 403


def test_shared_macro_is_changed_by_the_author_and_the_lead_only() -> None:
    author, lead, other = staff(), staff(StaffRole.LEAD), staff()
    macro = make(author)

    assert act(other, "edit", macro, text="Чужая правка").status_code == 403
    assert act(other, "archive", macro).status_code == 403
    macro = ok(act(author, "edit", macro, text="Правка автора"))
    macro = ok(act(lead, "edit", macro, text="Правка руководителя"))

    assert (macro["text"], macro["version"]) == ("Правка руководителя", 3)


@pytest.mark.parametrize("action", ACTIONS)
def test_stale_version_is_409_and_changes_nothing(action: str) -> None:
    lead = staff(StaffRole.LEAD)
    old = make(lead)
    ok(act(lead, "edit", old, text="Новый текст"))

    response = act(lead, action, old)

    assert response.status_code == 409 and "уже изменили" in response.json()["detail"]
    macro = Macro.objects.get()
    assert (macro.text, macro.archived, macro.version) == ("Новый текст", False, 2)


def test_the_same_data_writes_no_version() -> None:
    lead = staff(StaffRole.LEAD)
    macro = make(lead)

    assert ok(act(lead, "edit", macro))["version"] == 1
    assert ok(act(lead, "archive", macro, archived=False))["version"] == 1
    assert ok(act(lead, "restore", macro))["version"] == 1
    assert MacroVersion.objects.count() == 1


def test_shared_macro_cannot_become_private() -> None:
    author = staff()
    response = act(author, "edit", make(author), shared=False)

    assert response.status_code == 400 and "пропадёт у коллег" in response.json()["detail"]


def test_archived_macro_is_only_returned() -> None:
    lead = staff(StaffRole.LEAD)
    macro = ok(act(lead, "edit", make(lead), text="Новый"))
    macro = ok(act(lead, "archive", macro))

    assert macro["archived"]
    for action in ("edit", "restore"):
        response = act(lead, action, macro, **({"text": "Ещё"} if action == "edit" else {}))
        assert response.status_code == 400 and "в архиве" in response.json()["detail"]
    assert not ok(act(lead, "archive", macro, archived=False))["archived"]


def test_lead_sees_who_changed_what_and_restores() -> None:
    author, lead = staff(), staff(StaffRole.LEAD)
    good = make(author)
    broken = ok(act(author, "edit", good, title="П", category="", text="Сломали"))

    restored = ok(act(lead, "restore", broken, to=1))
    history = ok(act(lead, "history", restored))

    assert {k: restored[k] for k in BODY} == BODY
    assert [(v["version"], v["op"], v["restoredFrom"]) for v in history] == [
        (3, "restored", 1), (2, "edited", None), (1, "created", None),
    ]  # fmt: skip
    assert [v["changedBy"]["id"] for v in history] == [
        str(lead.pk), str(author.pk), str(author.pk),
    ]  # fmt: skip
    assert history[1]["text"] == "Сломали"


def test_restore_of_a_version_saved_in_the_archive_does_not_archive() -> None:
    lead = staff(StaffRole.LEAD)
    macro = ok(act(lead, "archive", make(lead)))  # версия 2 — в архиве
    macro = ok(act(lead, "archive", macro, archived=False))
    macro = ok(act(lead, "edit", macro, text="Новый"))

    restored = ok(act(lead, "restore", macro, to=2))

    assert (restored["text"], restored["archived"]) == (BODY["text"], False)


def test_private_drafts_stay_out_of_the_history() -> None:
    author, lead = staff(), staff(StaffRole.LEAD)
    draft = make(author, shared=False, text="Личный черновик")
    macro = ok(act(author, "edit", draft, shared=True, text="Для всех"))

    response = act(lead, "history", macro)

    assert [(v["version"], v["op"]) for v in response.json()] == [(2, "shared")]
    assert "Личный черновик" not in response.content.decode()
    assert act(lead, "restore", macro, to=1).status_code == 404
    assert act(lead, "restore", macro, to=9).status_code == 404


@pytest.mark.parametrize(
    "bad", [{"title": " "}, {"title": "я" * 201}, {"text": ""}, {"text": "я" * 10_001},
            {"category": "я" * 61}, {"shared": None}],
)  # fmt: skip
def test_bad_fields_are_400(bad: dict[str, Any]) -> None:
    author = staff()
    assert client_of(author).post(URL, BODY | bad, format="json").status_code == 400
    assert act(author, "edit", make(author), **bad).status_code == 400


def test_role_is_read_from_the_database_not_from_the_request() -> None:
    lead = staff(StaffRole.LEAD)
    macro = Macro.objects.get(pk=make(lead)["id"])
    with acting_as(lead):
        fresh = StaffMember.objects.get(pk=lead.pk)
        fresh.role = StaffRole.AUDITOR
        fresh.save()

    with pytest.raises(NotAllowedError):
        edit_macro(lead, macro.pk, MacroFields("А", "", "Б", True), 1)


def test_journal_has_the_operation_without_the_text() -> None:
    author = staff()
    macro = make(author)
    ok(act(author, "archive", macro))

    entries = AuditEntry.objects.filter(action=AuditAction.MACRO_CHANGED).order_by("seq")

    assert [e.details for e in entries] == [
        {"op": "created", "macro": macro["id"], "version": 1},
        {"op": "archived", "macro": macro["id"], "version": 2},
    ]
    assert {e.actor_id for e in entries} == {author.pk}


def test_history_cannot_be_edited_or_deleted() -> None:
    author = staff()
    make(author)
    version = MacroVersion.objects.get()
    with acting_as(author), pytest.raises(AuditBypassError):
        version.save()
    with pytest.raises(AuditBypassError):
        version.delete()
    for sql in ("UPDATE support_macroversion SET text = ''", "DELETE FROM support_macroversion"):
        with pytest.raises(Exception, match="запрещён"), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(sql)
