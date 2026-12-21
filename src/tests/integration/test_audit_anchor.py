"""Якорь журнала доступа вне БД (#55): строка в логе, письма аудиторам, сверка по якорю."""

from __future__ import annotations

import json
import logging
from io import StringIO
from typing import Any

import httpx
import pytest
from django.core.management import CommandError, call_command
from django.db import connection
from pytest_mock import MockerFixture

from support import tasks
from support.audit import record
from support.audit_anchor import Anchor
from support.models import AuditAction, AuditEntry
from support.notifications.gateway import NotificationsGateway
from support.services.audit_chain import GENESIS_HASH, chain_hash

pytestmark = pytest.mark.django_db

TABLE = "support_auditentry"
EMAIL_PATH = "/api/internal/v1/emails/"
AUDITORS = ("ib1@osla.example", "ib2@osla.example")


def sql(statement: str, params: list[Any] | None = None) -> None:
    with connection.cursor() as cursor:
        cursor.execute(statement, params)


class FakeNotifications:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.codes: dict[str, int] = {}

    def gateway(self) -> NotificationsGateway:
        return NotificationsGateway(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.sent.append(body)
        return httpx.Response(self.codes.get(body["email"], 201), json={})

    def to(self, address: str) -> int:
        return sum(1 for body in self.sent if body["email"] == address)


@pytest.fixture
def mail(mocker: MockerFixture, settings: Any) -> FakeNotifications:
    settings.AUDIT_ANCHOR_EMAILS = AUDITORS
    fake = FakeNotifications()
    mocker.patch("support.tasks.NotificationsGateway", side_effect=fake.gateway)
    mocker.patch.object(tasks.send_audit_anchor_email, "retry_backoff", False)
    # Как в работе: каждое письмо — своя задача с повторами Celery (eager).
    mocker.patch.object(
        tasks.send_audit_anchor_email,
        "delay",
        lambda *args: tasks.send_audit_anchor_email.apply(args=args),
    )
    return fake


def entries(count: int) -> list[AuditEntry]:
    return [record(AuditAction.EXPORT) for _ in range(count)]


def verify(*anchors: str) -> str:
    out = StringIO()
    call_command("audit_verify", *[f"--anchor={a}" for a in anchors], stdout=out)
    return out.getvalue()


# --- задача ------------------------------------------------------------------------------------


def test_anchor_goes_to_the_log_and_to_every_auditor(
    mail: FakeNotifications, caplog: pytest.LogCaptureFixture
) -> None:
    last = entries(3)[-1]

    with caplog.at_level(logging.WARNING):
        assert tasks.audit_anchor_task() == 2

    assert f"seq=3 hash={last.hash}" in caplog.text
    assert [body["email"] for body in mail.sent] == list(AUDITORS)
    body = mail.sent[0]
    assert body["title"].startswith("Контрольная отметка журнала консоли за ")
    assert f"Отметка: 3:{last.hash}" in body["message"]
    assert "не должен уменьшаться" in body["message"]
    assert f"audit_verify --anchor 3:{last.hash}" in body["message"]


def test_broken_chain_is_in_the_subject(mail: FakeNotifications) -> None:
    entries(3)
    sql(f"ALTER TABLE {TABLE} DISABLE TRIGGER support_auditentry_no_change")
    sql(f"UPDATE {TABLE} SET object_id = 'forged' WHERE seq = 2")

    tasks.audit_anchor_task()

    body = mail.sent[0]
    assert body["title"].startswith("Журнал консоли: нарушена цепочка")
    assert "запись 2" in body["message"] and "инцидент" in body["message"]


def test_empty_log(mail: FakeNotifications) -> None:
    tasks.audit_anchor_task()

    assert "Журнал пуст" in mail.sent[0]["message"]


def test_without_addresses_only_the_log(
    mail: FakeNotifications, settings: Any, caplog: pytest.LogCaptureFixture
) -> None:
    settings.AUDIT_ANCHOR_EMAILS = ()
    entries(1)

    with caplog.at_level(logging.WARNING):
        assert tasks.audit_anchor_task() == 0

    assert mail.sent == []
    assert "только в логах" in caplog.text


@pytest.mark.parametrize("code", [500, 503])
def test_failed_address_is_retried_alone(
    mail: FakeNotifications, caplog: pytest.LogCaptureFixture, code: int
) -> None:
    entries(1)
    mail.codes[AUDITORS[0]] = code

    with caplog.at_level(logging.WARNING):
        tasks.audit_anchor_task()

    assert mail.to(AUDITORS[0]) == 1 + 3
    assert mail.to(AUDITORS[1]) == 1
    assert caplog.text.count("Якорь журнала доступа") == 1


def test_rejected_address_is_not_retried(
    mail: FakeNotifications, caplog: pytest.LogCaptureFixture
) -> None:
    mail.codes[AUDITORS[1]] = 422

    tasks.audit_anchor_task()

    assert (mail.to(AUDITORS[0]), mail.to(AUDITORS[1])) == (1, 1)
    assert "отклонил письмо с якорем журнала (адрес №1)" in caplog.text
    assert AUDITORS[1] not in caplog.text


def test_address_removed_before_sending(
    mail: FakeNotifications, settings: Any, caplog: pytest.LogCaptureFixture
) -> None:
    settings.AUDIT_ANCHOR_EMAILS = AUDITORS[:1]

    tasks.send_audit_anchor_email.run(1, "Тема", "Текст")

    assert mail.sent == []
    assert "адреса №1 больше нет" in caplog.text


def test_task_is_scheduled(settings: Any) -> None:
    entry = settings.CELERY_BEAT_SCHEDULE["audit_anchor_task"]
    assert entry["task"] == "support.tasks.audit_anchor_task"


# --- сверка ------------------------------------------------------------------------------------


def test_matching_anchor_passes() -> None:
    first = entries(3)[0]
    entries(2)

    assert "Якорь 1 сходится" in verify(f"1:{first.hash}")


def test_deleted_tail_is_found() -> None:
    log = entries(5)
    anchor = f"5:{log[-1].hash}"
    sql(f"ALTER TABLE {TABLE} DISABLE TRIGGER support_auditentry_no_change")
    sql(f"DELETE FROM {TABLE} WHERE seq >= 4")

    assert "Цепочка цела" in verify()  # без якоря удаление хвоста не видно
    with pytest.raises(CommandError, match="записи с номером 5 нет"):
        verify(anchor)


def test_recomputed_chain_is_found() -> None:
    log = entries(4)
    anchor = f"4:{log[-1].hash}"
    sql(f"ALTER TABLE {TABLE} DISABLE TRIGGER support_auditentry_no_change")
    sql(f"UPDATE {TABLE} SET object_id = 'forged' WHERE seq = 2")
    previous = GENESIS_HASH
    for entry in AuditEntry.objects.order_by("seq"):
        new = chain_hash(previous, entry.seq, entry.chain_record())
        sql(
            f"UPDATE {TABLE} SET prev_hash = %s, hash = %s WHERE seq = %s",
            [previous, new, entry.seq],
        )
        previous = new

    assert "Цепочка цела" in verify()  # пересчитанная цепочка сама по себе цела
    with pytest.raises(CommandError, match="запись 4: хеш не совпадает"):
        verify(anchor)


def test_broken_chain_is_reported_before_anchors() -> None:
    log = entries(2)
    sql(f"ALTER TABLE {TABLE} DISABLE TRIGGER support_auditentry_no_change")
    sql(f"UPDATE {TABLE} SET object_id = 'forged' WHERE seq = 1")

    with pytest.raises(CommandError, match="Цепочка нарушена"):
        verify(f"2:{log[-1].hash}")


@pytest.mark.parametrize("raw", ["5", "0:" + "a" * 64, "5:" + "a" * 63, "5:" + "A" * 64, "x:y"])
def test_bad_anchor_format(raw: str) -> None:
    with pytest.raises(CommandError, match="ожидалось НОМЕР:ХЕШ"):
        verify(raw)


def test_anchor_parse_trims_spaces() -> None:
    assert Anchor.parse(" 7:" + "b" * 64 + " ") == Anchor(7, "b" * 64)
