"""API заявок: права, видимость, журнал доступа, ввод, контакт, статус, переназначение (#105)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from support.applications import NewApplication, create_application
from support.models import Application, AuditAction, AuditEntry, StaffMember, Substitution
from support.scope import application_filter
from support.services.applications import ApplicationSource
from support.services.visibility import StaffRole
from tests.integration.test_applications_service import with_consent

pytestmark = pytest.mark.django_db

INN, INN2 = "7707083893", "500100732259"
URL = "/api/v1/applications/"


def staff(role: StaffRole = StaffRole.OPERATOR, **over: Any) -> StaffMember:
    if over.get("is_blocked"):
        over.setdefault("blocked_at", timezone.now())
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role}", yandex_login=f"{uuid4().hex[:8]}@osla.example",
        role=role, **over,
    )  # fmt: skip


def api(member: StaffMember) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=member)  # type: ignore[arg-type]
    return client


def site_app(**over: Any) -> Application:
    fields: dict[str, Any] = {
        "source": ApplicationSource.SITE,
        "received_at": timezone.now(),
        "organization": "ООО «Ромашка»",
        "inn": INN,
        "contact_name": "Иванова Анна",
        "contact_phone": "+7 900 123-45-67",
        "contact_email": "anna@example.test",
    }
    return create_application(NewApplication(**with_consent(fields | over)), None)


def body(**over: Any) -> dict[str, Any]:
    return {
        "channel": "phone",
        "organization": "ООО «Ромашка»",
        "inn": INN,
        "contactName": "Иванова Анна",
        "contactPhone": "+7 900 123-45-67",
    } | over


def journal(action: AuditAction) -> list[AuditEntry]:
    return list(AuditEntry.objects.filter(action=action).order_by("seq"))


# --- права и видимость ---


@pytest.mark.parametrize("role", [StaffRole.ENGINEER, StaffRole.ADMIN, StaffRole.AUDITOR])
def test_other_roles_are_refused(role: StaffRole) -> None:
    staff()
    app = site_app()
    client = api(staff(role))

    assert client.get(URL).status_code == 403
    assert client.post(URL, body(), format="json").status_code == 403
    assert client.get(f"{URL}{app.id}/").status_code == 403


def test_blocked_account_manager_is_refused() -> None:
    manager = staff()
    site_app()
    manager.is_blocked, manager.blocked_at = True, timezone.now()
    manager.save()

    assert api(manager).get(URL).status_code == 403


def test_account_manager_sees_only_own_applications_and_404_for_others() -> None:
    mine, theirs = staff(), staff()
    a, b = site_app(), site_app(inn=INN2)
    own = a if a.assignee == mine else b
    foreign = b if own is a else a
    assert foreign.assignee == theirs

    response = api(mine).get(URL)

    assert [row["id"] for row in response.json()] == [str(own.id)]
    for path in ("", "contacts/", "status/"):
        method = api(mine).get if path == "" else api(mine).post
        assert method(f"{URL}{foreign.id}/{path}", {}, format="json").status_code == 404
    assert api(mine).get(f"{URL}{uuid4()}/").status_code == 404


def test_substitute_sees_the_absent_colleague_applications_only_while_it_lasts() -> None:
    absent = staff()
    app = site_app()
    substitute = staff(is_blocked=False)
    now = timezone.now()
    substitution = Substitution.objects.create(
        absent=absent, substitute=substitute, starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(hours=1),
    )  # fmt: skip

    assert api(substitute).get(f"{URL}{app.id}/").status_code == 200

    substitution.ends_at = now - timedelta(minutes=1)
    substitution.save()
    assert api(substitute).get(f"{URL}{app.id}/").status_code == 404


def test_lead_sees_everything_including_the_unassigned_queue() -> None:
    lead = staff(StaffRole.LEAD)
    unassigned = site_app()
    manager = staff()
    assigned = site_app(inn=INN2)

    rows = api(lead).get(URL).json()

    assert {row["id"] for row in rows} == {str(unassigned.id), str(assigned.id)}
    assert unassigned.assignee is None and assigned.assignee == manager


# --- список ---


def test_list_order_without_contact_first_no_due_first_then_by_due() -> None:
    lead = staff(StaffRole.LEAD)
    now = timezone.now()
    contacted = site_app()
    contacted.first_contact_at, contacted.status = now, "in_work"
    contacted.save()
    late = site_app(inn=INN2)
    late.first_contact_due_at = now + timedelta(hours=2)
    late.save()
    soon = site_app()
    soon.first_contact_due_at = now - timedelta(minutes=1)
    soon.save()
    no_due = site_app()
    no_due.first_contact_due_at = None
    no_due.save()

    rows = api(lead).get(URL).json()

    assert [row["id"] for row in rows] == [str(a.id) for a in (no_due, soon, late, contacted)]
    assert [row["overdue"] for row in rows] == [False, True, False, False]


def test_list_has_no_personal_data_and_is_journaled() -> None:
    lead = staff(StaffRole.LEAD)
    app = site_app()

    response = api(lead).get(URL, {"status": "all"})

    text = response.content.decode()
    # Телефон — целиком, хвостом и цифрами подряд: «900» бывает в UUID и времени (#161).
    for value in ("Иванова", "anna@", app.contact_phone, "123-45-67", "9001234567"):
        assert value not in text
    entry = journal(AuditAction.APPLICATIONS_VIEWED)[-1]
    assert entry.details == {"status": "all", "count": 1}


def test_list_filters_by_status() -> None:
    manager = staff()
    app = site_app()
    api(manager).post(f"{URL}{app.id}/status/", {"status": "spam"}, format="json")

    assert api(manager).get(URL).json() == []
    assert len(api(manager).get(URL, {"status": "spam"}).json()) == 1
    assert api(manager).get(URL, {"status": "нечто"}).status_code == 400


# --- карточка ---


def test_card_shows_contact_details_and_is_journaled_without_them() -> None:
    manager = staff()
    app = site_app()

    card = api(manager).get(f"{URL}{app.id}/").json()

    assert (card["contactName"], card["channel"], card["number"]) == (
        "Иванова Анна", "site", app.number)  # fmt: skip
    assert [e["kind"] for e in card["events"]] == ["created", "assigned"]
    entry = journal(AuditAction.APPLICATION_VIEWED)[-1]
    assert (entry.object_id, entry.details) == (str(app.id), {"number": app.number})


# --- ручной ввод ---


def test_account_manager_creates_an_application_that_stays_with_them() -> None:
    manager = staff()

    response = api(manager).post(URL, body(services="Диск"), format="json")

    assert response.status_code == 201
    card = response.json()
    assert (card["status"], card["assignee"]["id"]) == ("in_work", str(manager.id))
    entry = journal(AuditAction.APPLICATION_CHANGED)[-1]
    assert entry.details == {
        "number": card["number"], "action": "created", "source": "phone",
        "assignee": str(manager.id)}  # fmt: skip


def test_lead_creates_an_application_that_is_distributed() -> None:
    manager = staff()

    card = api(staff(StaffRole.LEAD)).post(URL, body(channel="email"), format="json").json()

    assert (card["status"], card["assignee"]["id"]) == ("new", str(manager.id))


@pytest.mark.parametrize(
    ("over", "expected"),
    [
        ({"inn": "7707083894"}, {"detail": "Неверный ИНН"}),
        ({"channel": "site"}, {"channel": "допустимых"}),
        ({"contactPhone": ""}, {"detail": "Укажите телефон или почту"}),
        ({"contactPhone": "()"}, {"contactPhone": "Телефон: цифры"}),
        ({"organization": "О" * 256}, {"organization": "255"}),
        ({"receivedAt": "2099-01-01T10:00:00+03:00"}, {"detail": "в будущем"}),
    ],
)
def test_bad_input_is_400(over: dict[str, Any], expected: dict[str, str]) -> None:
    response = api(staff()).post(URL, body(**over), format="json")

    assert response.status_code == 400
    [(field, fragment)] = expected.items()
    assert fragment in str(response.json()[field])
    assert not Application.objects.exists()


def test_counter_counts_visible_applications_without_first_contact() -> None:
    lead = staff(StaffRole.LEAD)
    site_app()  # АМ ещё нет — очередь руководителя
    manager, absent, other = staff(), staff(), staff()
    now = timezone.now()

    def give(member: StaffMember, **over: Any) -> None:
        app = site_app()
        Application.objects.filter(pk=app.pk).update(assignee=member, assigned_at=now, **over)

    give(manager)
    give(absent)  # замещаемый коллега — считается замещающему
    give(other)  # чужая — не видна
    give(manager, status="in_work", first_contact_at=now)  # контакт был — не считается
    give(manager, status="spam", closed_at=now)  # закрыта — не считается
    Substitution.objects.create(
        absent=absent, substitute=manager, starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(hours=1),
    )  # fmt: skip
    engineer = staff(StaffRole.ENGINEER)
    before = AuditEntry.objects.count()

    mine = api(manager).get(f"{URL}counter/")
    everyone = api(lead).get(f"{URL}counter/")
    refused = api(engineer).get(f"{URL}counter/")

    assert (mine.json(), everyone.json()) == ({"waiting": 2}, {"waiting": 4})
    assert refused.status_code == 403
    assert AuditEntry.objects.count() == before  # только число — журнал доступа не пишется


def test_only_the_lead_lists_assignees_with_their_load() -> None:
    busy, free = staff(), staff()
    site_app()
    staff(is_blocked=True)
    lead = staff(StaffRole.LEAD)

    refused = api(busy).get(f"{URL}assignees/")
    rows = api(lead).get(f"{URL}assignees/").json()

    assert refused.status_code == 403
    assert sorted((r["id"], r["load"]) for r in rows) == sorted(
        [(str(busy.id), Application.objects.filter(assignee=busy).count()),
         (str(free.id), Application.objects.filter(assignee=free).count())])  # fmt: skip


# --- контакт ---


def test_contact_moves_to_in_work_and_is_journaled_without_text() -> None:
    manager = staff()
    app = site_app()

    response = api(manager).post(
        f"{URL}{app.id}/contacts/", {"channel": "phone", "text": "Иванова просит демо"},
        format="json",
    )  # fmt: skip

    assert response.status_code == 200 and response.json()["status"] == "in_work"
    entry = journal(AuditAction.APPLICATION_CHANGED)[-1]
    assert entry.details == {"number": app.number, "action": "contact", "channel": "phone"}


def test_contact_on_closed_application_is_400() -> None:
    manager = staff()
    app = site_app()
    api(manager).post(f"{URL}{app.id}/status/", {"status": "spam"}, format="json")

    response = api(manager).post(f"{URL}{app.id}/contacts/", {"channel": "phone"}, format="json")

    assert response.status_code == 400 and "закрыта" in response.json()["detail"]


# --- статус ---


def test_reject_with_reason() -> None:
    manager = staff()
    app = site_app()

    card = api(manager).post(
        f"{URL}{app.id}/status/", {"status": "rejected", "rejectReason": "not_target"},
        format="json",
    ).json()  # fmt: skip

    assert (card["status"], card["rejectReason"]) == ("rejected", "not_target")
    assert card["closedAt"] is not None


def test_reject_without_reason_is_400() -> None:
    manager = staff()
    app = site_app()

    response = api(manager).post(f"{URL}{app.id}/status/", {"status": "rejected"}, format="json")

    assert response.status_code == 400


def test_duplicate_of_a_visible_original_by_number() -> None:
    manager = staff()
    original, app = site_app(), site_app()

    card = api(manager).post(
        f"{URL}{app.id}/status/", {"status": "duplicate", "duplicateOf": original.number},
        format="json",
    ).json()  # fmt: skip

    assert (card["status"], card["duplicateOf"]) == ("duplicate", original.number)


def test_invisible_original_answers_like_a_missing_one() -> None:
    mine, theirs = staff(), staff()
    a, b = site_app(), site_app(inn=INN2)
    own, foreign = (a, b) if a.assignee == mine else (b, a)
    assert foreign.assignee == theirs
    client = api(mine)

    answers = [
        client.post(
            f"{URL}{own.id}/status/", {"status": "duplicate", "duplicateOf": number},
            format="json",
        )
        for number in (foreign.number, 999999)
    ]  # fmt: skip

    assert [r.status_code for r in answers] == [400, 400]
    assert answers[0].json() == answers[1].json() == {"detail": "Основная заявка не найдена"}


# --- переназначение ---


def test_only_the_lead_reassigns() -> None:
    first = staff()
    app = site_app()
    second, lead = staff(), staff(StaffRole.LEAD)

    refused = api(first).post(f"{URL}{app.id}/assignee/", {"assignee": str(second.id)},
                              format="json")  # fmt: skip
    card = api(lead).post(f"{URL}{app.id}/assignee/", {"assignee": str(second.id)},
                          format="json").json()  # fmt: skip

    assert refused.status_code == 403
    assert card["assignee"]["id"] == str(second.id)
    entry = journal(AuditAction.APPLICATION_CHANGED)[-1]
    assert entry.details == {"number": app.number, "action": "assignee", "to": str(second.id)}


def test_reassign_to_an_inactive_account_manager_is_400() -> None:
    staff()
    app = site_app()
    lead = staff(StaffRole.LEAD)

    response = api(lead).post(f"{URL}{app.id}/assignee/", {"assignee": str(lead.id)}, format="json")

    assert response.status_code == 400


@pytest.mark.parametrize("role", [StaffRole.ENGINEER, StaffRole.ADMIN, StaffRole.AUDITOR])
def test_application_filter_sees_nothing_for_other_roles(role: StaffRole) -> None:
    """Вторая линия за ``IsApplicationStaff``: правило само не открывает заявки."""
    now = timezone.now()
    assert application_filter(staff(role), now) is None
    assert application_filter(staff(is_blocked=True), now) is None
    assert application_filter(object(), now) is None
