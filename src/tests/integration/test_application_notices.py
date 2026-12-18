"""Письмо ответственному АМ и очистка закрытых заявок по сроку (#111, ADR-0015)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest
from django.db import transaction
from django.test import override_settings
from django.utils import timezone
from pytest_mock import MockerFixture

from support import applications as ops
from support.audit import SYSTEM, acting_as
from support.models import Application, ApplicationEvent, AuditEntry
from support.notifications import tasks
from support.notifications.gateway import NotificationsGateway, NotificationsUnavailable
from support.services.applications import ApplicationRuleError, ApplicationStatus, RejectReason
from support.services.visibility import StaffRole
from tests.integration.test_applications_service import create, staff

pytestmark = pytest.mark.django_db

S = ApplicationStatus
EMAIL_PATH = "/api/internal/v1/emails/"


@pytest.fixture
def delay(mocker: MockerFixture) -> MagicMock:
    mock: MagicMock = mocker.patch.object(tasks.send_application_notice, "delay")
    return mock


# --- когда письмо ставится ---


def test_assignment_by_load_and_by_inn_notify_the_assignee(
    delay: MagicMock, django_capture_on_commit_callbacks: Callable[..., Any]
) -> None:
    manager = staff()
    with django_capture_on_commit_callbacks(execute=True):
        first = create()
        second = create()  # тот же ИНН — тому же АМ

    assert delay.call_args_list == [
        ((str(first.pk), str(manager.pk)),),
        ((str(second.pk), str(manager.pk)),),
    ]


def test_reassign_notifies_the_new_assignee(
    delay: MagicMock, django_capture_on_commit_callbacks: Callable[..., Any]
) -> None:
    staff()
    app = create()
    second, lead = staff(), staff(StaffRole.LEAD)

    with django_capture_on_commit_callbacks(execute=True):
        ops.reassign(app.pk, lead, second.pk)

    delay.assert_called_once_with(str(app.pk), str(second.pk))
    with pytest.raises(ApplicationRuleError, match="уже у этого"):
        ops.reassign(app.pk, lead, second.pk)
    assert app.events.filter(kind="reassigned").count() == 1


def test_no_email_to_the_author_without_assignee_or_after_rollback(
    delay: MagicMock, django_capture_on_commit_callbacks: Callable[..., Any]
) -> None:
    lead = staff(StaffRole.LEAD)
    with django_capture_on_commit_callbacks(execute=True):
        create(by=lead)  # никого нет — очередь руководителя
        create(by=staff())  # ручная заявка — автору
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        with pytest.raises(RuntimeError), transaction.atomic():
            create()
            raise RuntimeError("откат")

    delay.assert_not_called()
    assert callbacks == []


# --- текст ---


def test_notice_has_no_client_data_and_links_the_card() -> None:
    staff()
    app = create(received_at=datetime(2026, 12, 15, 7, 0, tzinfo=UTC))

    title, text = tasks.application_notice(app, "https://console.test")
    bare = tasks.application_notice(app, "")[1]

    assert title == f"Заявка №{app.number} в консоли OSLA"
    assert text == (
        f"Вам назначена заявка №{app.number} (канал: сайт).\n"
        "Первый контакт — до 15.12.2026 12:00 МСК.\n"
        f"Открыть: https://console.test/applications/{app.pk}"
    )
    assert "Открыть" not in bare
    for secret in ("Ромашка", "7707083893", "Иванова", "123-45-67", "anna@"):
        assert secret not in title + text


def test_notice_without_calendar_says_the_deadline_is_unknown() -> None:
    staff()
    app = create()
    Application.objects.filter(pk=app.pk).update(first_contact_due_at=None)
    app.refresh_from_db()

    assert "Срок первого контакта не рассчитан" in tasks.application_notice(app, "")[1]


# --- отправка ---


class Fake:
    def __init__(self, code: int = 201) -> None:
        self.code, self.requests = code, list[httpx.Request]()

    def gateway(self) -> NotificationsGateway:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(self.code, json={})

        return NotificationsGateway(transport=httpx.MockTransport(handle))


@pytest.fixture
def fake(mocker: MockerFixture) -> Fake:
    stub = Fake()
    mocker.patch("support.notifications.tasks.NotificationsGateway", side_effect=stub.gateway)
    return stub


def test_task_emails_the_staff_address(fake: Fake) -> None:
    manager = staff()
    app = create()

    tasks.send_application_notice(str(app.pk), str(manager.pk))

    [request] = fake.requests
    body = json.loads(request.content)
    assert request.url.path == EMAIL_PATH
    assert (body["email"], body["title"]) == (
        manager.yandex_login,
        f"Заявка №{app.number} в консоли OSLA",
    )


def test_switched_off_closed_reassigned_or_blocked_sends_nothing(fake: Fake) -> None:
    manager = staff()
    app = create()
    other = create(inn="500100732259")
    ops.change_status(other.pk, manager, S.SPAM)

    with override_settings(APPLICATION_EMAIL_ENABLED=False):
        tasks.send_application_notice(str(app.pk), str(manager.pk))
    tasks.send_application_notice(str(app.pk), str(uuid4()))
    tasks.send_application_notice(str(other.pk), str(manager.pk))
    tasks.send_application_notice(str(uuid4()), str(manager.pk))
    manager.is_blocked, manager.blocked_at = True, timezone.now()
    with acting_as(SYSTEM):
        manager.save()
    tasks.send_application_notice(str(app.pk), str(manager.pk))

    assert fake.requests == []


def test_rejected_email_is_logged_without_address(
    fake: Fake, caplog: pytest.LogCaptureFixture
) -> None:
    fake.code = 400
    manager = staff()
    app = create()

    tasks.send_application_notice(str(app.pk), str(manager.pk))

    assert f"письмо о заявке №{app.number} сотруднику {manager.pk}: NotificationsRejected" in (
        caplog.text
    )
    assert manager.yandex_login not in caplog.text
    assert "ответил" not in caplog.text


def test_transient_failure_is_retried(fake: Fake) -> None:
    fake.code = 503
    manager = staff()
    app = create()

    with pytest.raises(NotificationsUnavailable):
        tasks.send_application_notice.run(str(app.pk), str(manager.pk))
    assert tasks.send_application_notice.autoretry_for == (NotificationsUnavailable,)


# --- очистка ---


def closed(status: ApplicationStatus, days_ago: float, now: datetime, **over: Any) -> Application:
    app = create(inn=over.pop("inn", "7707083893"))
    reason = RejectReason.NO_ANSWER.value if status is S.REJECTED else None
    Application.objects.filter(pk=app.pk).update(
        status=status.value, reject_reason=reason, closed_at=now - timedelta(days=days_ago), **over
    )
    return app


def test_cleanup_respects_periods_and_keeps_open_and_linked() -> None:
    staff()
    now = timezone.now()
    keep = [
        closed(S.SPAM, 30, now),
        closed(S.REJECTED, 365, now),
        create(),
    ]
    linked = create()
    Application.objects.filter(pk=linked.pk).update(
        status=S.LINKED.value, company_id=uuid4(), received_at=now - timedelta(days=4000)
    )
    gone = [closed(S.SPAM, 30.01, now), closed(S.REJECTED, 365.01, now)]

    counts = ops.delete_expired_applications(now)

    assert counts == {"spam": 1, "rejected": 1, "duplicate": 0}
    assert set(Application.objects.values_list("pk", flat=True)) == {a.pk for a in [*keep, linked]}
    assert not ApplicationEvent.objects.filter(application_id__in=[a.pk for a in gone]).exists()
    entry = AuditEntry.objects.get(action="applications_deleted")
    assert (entry.actor_id, entry.actor_role, entry.object_type, entry.details) == (
        None, "system", "support.application", counts)  # fmt: skip


def test_duplicate_lives_as_long_as_its_original() -> None:
    staff()
    now = timezone.now()
    original = create()
    old_duplicate = closed(S.DUPLICATE, 4000, now, duplicate_of=original)
    rejected_original = closed(S.REJECTED, 400, now)
    cascaded = closed(S.DUPLICATE, 10, now, duplicate_of=rejected_original)

    counts = ops.delete_expired_applications(now)

    assert counts == {"spam": 0, "rejected": 1, "duplicate": 1}
    assert Application.objects.filter(pk=old_duplicate.pk).exists()
    assert not Application.objects.filter(pk=cascaded.pk).exists()


def test_cleanup_with_nothing_to_delete_writes_no_audit(mocker: MockerFixture) -> None:
    mocker.patch.object(ops, "CLEANUP_BATCH", 1)
    staff()
    now = timezone.now()
    closed(S.SPAM, 31, now)
    closed(S.SPAM, 31, now, inn="500100732259")

    assert ops.delete_expired_applications(now)["spam"] == 2  # пачками по одной
    assert ops.delete_expired_applications(now) == {"spam": 0, "rejected": 0, "duplicate": 0}
    assert AuditEntry.objects.filter(action="applications_deleted").count() == 1


def test_scheduled_task_runs_the_cleanup(mocker: MockerFixture) -> None:
    from support.tasks import delete_expired_applications_task

    run = mocker.patch("support.applications.delete_expired_applications", return_value={"spam": 0})

    assert delete_expired_applications_task() == {"spam": 0}
    run.assert_called_once()
