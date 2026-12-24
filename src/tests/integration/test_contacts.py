"""Контакты, заметки и уведомления пользователю (WP8e, #63)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from support import tickets
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    CompanyMembership,
    ContactEntry,
    StaffMember,
    Ticket,
)
from support.notifications import tasks
from support.notifications.gateway import NotificationsGateway, NotificationsUnavailable
from support.services.tickets import TicketType
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def company() -> ClientCompany:
    return ClientCompany.objects.create(
        id=uuid4(), name="СК Монолит", type="CUSTOMER", core_created_at=T0, core_updated_at=T0
    )


def member(at: ClientCompany, **over: Any) -> ClientUser:
    user = ClientUser.objects.create(
        **({"id": uuid4(), "full_name": "Петров Пётр", "email": "petrov@example.test",
            "is_active": True, "is_blocked": False, "core_created_at": T0} | over)
    )  # fmt: skip
    CompanyMembership.objects.create(
        company_id=at.id, user=user, type="USER", core_created_at=T0, core_updated_at=T0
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
def delays(mocker: MockerFixture) -> dict[str, Any]:
    return {
        "in_app": mocker.patch.object(tasks.send_in_app, "delay"),
        "email": mocker.patch.object(tasks.send_email, "delay"),
    }


def contacts(company_id: Any) -> str:
    return f"/api/v1/companies/{company_id}/contacts/"


def notes(company_id: Any) -> str:
    return f"/api/v1/companies/{company_id}/notes/"


# --- лента контактов -----------------------------------------------------------------------


def test_contact_note_and_feed(
    api: APIClient,
    own: ClientCompany,
    delays: dict[str, Any],
    django_capture_on_commit_callbacks: Callable[..., Any],
) -> None:
    user = member(own)
    ticket = Ticket.objects.create(
        company=own, author=user, subject="Файл", type=TicketType.BLOCKING
    )

    with django_capture_on_commit_callbacks(execute=True):
        sent = api.post(
            contacts(own.id),
            {"userId": str(user.id), "text": " Загрузите устав ",
             "followUp": {"scenario": "disk", "step": "upload_charter"}},
            format="json",
        )  # fmt: skip
        noted = api.post(notes(own.id), {"text": "Звонил, перезвонит"}, format="json")
    feed = api.get(contacts(own.id)).json()

    assert sent.status_code == noted.status_code == 201
    assert sent.json() == sent.json() | {
        "author": "Иванова Анна", "channel": "operator_message", "recipient": "Петров Пётр",
        "text": "Загрузите устав", "followUp": {"step": "disk: upload_charter", "doneAt": None},
    }  # fmt: skip
    assert noted.json()["recipient"] is None and noted.json()["followUp"] is None
    assert [e["channel"] for e in feed["entries"]] == ["note", "operator_message"]
    assert feed["tickets"] == [
        {"id": str(ticket.id), "number": ticket.number, "subject": "Файл", "status": "new",
         "blocking": True, "createdAt": feed["tickets"][0]["createdAt"], "mergedInto": None}
    ]  # fmt: skip
    for channel in ("in_app", "email"):
        delays[channel].assert_called_once_with("contact", sent.json()["id"])
    logged = AuditEntry.objects.filter(
        company_id=own.id, action__in=[AuditAction.CONTACT_ADDED, AuditAction.CONTACTS_VIEWED]
    ).values_list("action", flat=True)
    assert sorted(logged) == ["contact_added", "contact_added", "contacts_viewed"]
    assert "Загрузите" not in str(list(AuditEntry.objects.values_list("details", flat=True)))


def test_other_company_is_404(api: APIClient, delays: dict[str, Any]) -> None:
    other = company()
    user = member(other)

    responses = [
        api.get(contacts(other.id)),
        api.post(contacts(other.id), {"userId": str(user.id), "text": "x"}, format="json"),
        api.post(notes(other.id), {"text": "x"}, format="json"),
    ]

    assert [r.status_code for r in responses] == [404, 404, 404]
    assert not ContactEntry.objects.exists()
    delays["in_app"].assert_not_called()


@pytest.mark.parametrize(
    "case",
    ["stranger", "removed", "inactive", "blocked", "left", "blank", "bad-scenario", "bad-step"],
)
def test_bad_contact(api: APIClient, own: ClientCompany, delays: dict[str, Any], case: str) -> None:
    user = member(own)
    body: dict[str, Any] = {"userId": str(user.id), "text": "Добрый день"}
    match case:
        case "stranger":
            body["userId"] = str(member(company()).id)
        case "removed":
            ClientUser.objects.filter(id=user.id).update(removed_at=T0)
        case "inactive":
            ClientUser.objects.filter(id=user.id).update(is_active=False)
        case "blocked":
            ClientUser.objects.filter(id=user.id).update(is_blocked=True)
        case "left":
            CompanyMembership.objects.filter(user=user).update(removed_at=T0)
        case "blank":
            body["text"] = "   "
        case "bad-scenario":
            body["followUp"] = {"scenario": "crm", "step": "x"}
        case _:
            body["followUp"] = {"scenario": "disk", "step": "два слова"}

    response = api.post(contacts(own.id), body, format="json")

    assert response.status_code == 400
    assert not ContactEntry.objects.exists()
    delays["in_app"].assert_not_called()


def test_blank_note_is_refused(api: APIClient, own: ClientCompany) -> None:
    assert api.post(notes(own.id), {"text": "  "}, format="json").status_code == 400


# --- уведомления ---------------------------------------------------------------------------


def test_operator_reply_notifies_after_commit_only(
    api: APIClient,
    own: ClientCompany,
    delays: dict[str, Any],
    django_capture_on_commit_callbacks: Callable[..., Any],
    mocker: MockerFixture,
) -> None:
    ticket = Ticket.objects.create(
        company=own, author=member(own), subject="Файл", type=TicketType.TECHNICAL
    )
    reply = f"/api/v1/tickets/{ticket.id}/reply/"

    with django_capture_on_commit_callbacks(execute=True):
        ok = api.post(reply, {"text": "Проверьте формат"}, format="json")
    mocker.patch("support.api.tickets.record", side_effect=RuntimeError("журнал недоступен"))
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        with pytest.raises(RuntimeError):
            api.post(reply, {"text": "Второй ответ"}, format="json")

    assert ok.status_code == 200
    delays["email"].assert_called_once_with("reply", ok.json()["messages"][-1]["id"])
    assert callbacks == []


class FakeNotifications:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.fail: int | None = None
        self.codes: dict[str, int] = {}

    def count(self, path: str) -> int:
        return sum(1 for r in self.requests if r.url.path == path)

    def gateway(self) -> NotificationsGateway:
        return NotificationsGateway(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.codes.get(request.url.path, self.fail or 201), json={})


@pytest.fixture
def notifications(mocker: MockerFixture) -> FakeNotifications:
    fake = FakeNotifications()
    mocker.patch("support.notifications.tasks.NotificationsGateway", side_effect=fake.gateway)
    return fake


def test_reply_tasks_send_in_app_and_email(
    own: ClientCompany, operator: StaffMember, notifications: FakeNotifications
) -> None:
    user = member(own)
    ticket = Ticket.objects.create(company=own, author=user, subject="Файл", type="technical")
    message = tickets.operator_reply(ticket.id, operator, "Проверьте формат")

    tasks.send_in_app("reply", str(message.id))
    tasks.send_email("reply", str(message.id))

    in_app, email = notifications.requests
    assert (in_app.url.path, email.url.path) == (
        "/api/internal/v1/notifications/",
        "/api/internal/v1/emails/",
    )
    assert in_app.url.host == "notifications.test"
    assert json.loads(in_app.content) == json.loads(in_app.content) | {
        "recipient_id": str(user.id),
        "title": f"Ответ поддержки OSLA по обращению №{ticket.number}",
        "message": "Проверьте формат",
        "data": {"ticket_id": str(ticket.id)},
        "channels": ["IN_APP"],
    }
    assert json.loads(email.content)["email"] == "petrov@example.test"


def test_contact_task_sends_with_a_hint_to_reply(
    own: ClientCompany, operator: StaffMember, notifications: FakeNotifications
) -> None:
    entry = ContactEntry.objects.create(
        company_id=own.id, author=operator, channel="operator_message", recipient=member(own),
        text="Загрузите устав",
    )  # fmt: skip

    tasks.send_in_app("contact", str(entry.id))

    body = json.loads(notifications.requests[0].content)
    assert body["message"].startswith("Загрузите устав\n\nОтветить можно")
    assert body["data"] == {"contact_id": str(entry.id)}


@pytest.fixture
def reply_id(own: ClientCompany, operator: StaffMember) -> str:
    ticket = Ticket.objects.create(company=own, author=member(own), subject="Ф", type="technical")
    return str(tickets.operator_reply(ticket.id, operator, "Ответ").id)


IN_APP_PATH, EMAIL_PATH = "/api/internal/v1/notifications/", "/api/internal/v1/emails/"


def run_both(reply_id: str) -> None:
    """Как в работе: обе задачи с повторами Celery (eager)."""
    tasks.send_in_app.apply(args=("reply", reply_id))
    tasks.send_email.apply(args=("reply", reply_id))


@pytest.mark.parametrize("code", [400, 404, 422])
def test_rejected_email_is_not_retried_and_does_not_repeat_the_in_app(
    notifications: FakeNotifications,
    reply_id: str,
    code: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    notifications.codes[EMAIL_PATH] = code

    run_both(reply_id)

    assert (notifications.count(IN_APP_PATH), notifications.count(EMAIL_PATH)) == (1, 1)
    assert f"NOTIFICATIONS ответил {code}" in caplog.text
    assert "petrov@" not in caplog.text  # в журнал — только вид и id, без адреса


def test_rejected_in_app_does_not_stop_the_email(
    notifications: FakeNotifications, reply_id: str, caplog: pytest.LogCaptureFixture
) -> None:
    notifications.codes[IN_APP_PATH] = 400

    run_both(reply_id)

    assert (notifications.count(IN_APP_PATH), notifications.count(EMAIL_PATH)) == (1, 1)
    assert "отклонил уведомление" in caplog.text


@pytest.mark.parametrize("code", [408, 429, 500, 503])
def test_transient_email_failure_retries_only_the_email(
    notifications: FakeNotifications, reply_id: str, mocker: MockerFixture, code: int
) -> None:
    mocker.patch.object(tasks.send_email, "retry_backoff", False)
    notifications.codes[EMAIL_PATH] = code

    run_both(reply_id)

    assert notifications.count(IN_APP_PATH) == 1
    assert notifications.count(EMAIL_PATH) == 1 + tasks.MAX_RETRIES


def test_transient_failure_raises_for_celery(
    notifications: FakeNotifications, reply_id: str
) -> None:
    notifications.fail = 503

    with pytest.raises(NotificationsUnavailable, match="NOTIFICATIONS ответил 503"):
        tasks.send_in_app.run("reply", reply_id)

    assert (
        tasks.send_in_app.autoretry_for
        == tasks.send_email.autoretry_for
        == (NotificationsUnavailable,)
    )


def test_unreachable_notifications() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("нет сети")

    gateway = NotificationsGateway(transport=httpx.MockTransport(down))

    with pytest.raises(NotificationsUnavailable, match="NOTIFICATIONS недоступен"):
        gateway.email("a@example.test", "Тема", "Текст")


@pytest.mark.parametrize(
    "fields",
    [
        {"channel": "note", "recipient": "user"},
        {"channel": "operator_message"},
        {"channel": "note", "follow_up_scenario": "disk"},
        {"channel": "note", "text": ""},
    ],
    ids=["note-with-recipient", "message-without-recipient", "half-follow-up", "empty"],
)
def test_contact_constraints(
    own: ClientCompany, operator: StaffMember, fields: dict[str, Any]
) -> None:
    from django.db import IntegrityError, transaction

    if fields.get("recipient") == "user":
        fields["recipient"] = member(own)
    with pytest.raises(IntegrityError), transaction.atomic():
        ContactEntry.objects.create(
            **({"company_id": own.id, "author": operator, "text": "x"} | fields)
        )


def test_app_role_can_write_contacts(own: ClientCompany, operator: StaffMember) -> None:
    import io

    from django.core.management import call_command
    from django.db import connection

    role = f"support_app_{uuid4().hex[:8]}"
    with connection.cursor() as cursor:
        cursor.execute(f'CREATE ROLE "{role}" NOLOGIN')
    call_command("grant_app_role", role, stdout=io.StringIO())

    with connection.cursor() as cursor:
        cursor.execute(f'SET LOCAL ROLE "{role}"')
        ContactEntry.objects.create(company_id=own.id, author=operator, channel="note", text="x")
        cursor.execute("RESET ROLE")

    assert ContactEntry.objects.count() == 1
