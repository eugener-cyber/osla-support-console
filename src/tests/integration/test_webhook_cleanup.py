"""Очистка принятых вебхуков (#81): тела обработанных стираются, отклонённые удаляются."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import pytest
from asu_s_sdk.django.webhooks.enums import WebhookEventStatus as Status
from asu_s_sdk.django.webhooks.models import WebhookEvent
from django.conf import settings
from django.utils import timezone

from support.tasks import trim_webhook_events_task
from support.webhooks.cleanup import trim_events

pytestmark = pytest.mark.django_db

BODY = {"type": "entity_changed", "data": {"event_id": "x"}}


def event(status: str, *, age_days: float = 0, **over: Any) -> WebhookEvent:
    fields: dict[str, Any] = {
        "body": BODY,
        "headers": {"User-Agent": "core"},
        "content": "{}",
        "ip_address": "10.0.0.1",
        "status": status,
    }
    created = WebhookEvent.objects.create(**(fields | over))
    WebhookEvent.objects.filter(pk=created.pk).update(
        created_at=timezone.now() - timedelta(days=age_days)
    )
    return created


def fresh(item: WebhookEvent) -> WebhookEvent:
    return WebhookEvent.objects.get(pk=item.pk)


def test_complete_events_are_trimmed_once(caplog: pytest.LogCaptureFixture) -> None:
    done = event(Status.COMPLETE)
    partly = event(Status.COMPLETE, body={}, headers={}, content=None)  # остался только адрес

    with caplog.at_level(logging.INFO, logger="support.webhooks.cleanup"):
        assert trim_events(timezone.now()) == (2, 0)

    for item in (done, partly):
        row = fresh(item)
        assert (row.body, row.headers, row.content, row.ip_address) == ({}, {}, None, None)
        assert row.status == Status.COMPLETE
    assert "очищено обработанных 2, удалено отклонённых 0" in caplog.text
    assert "10.0.0.1" not in caplog.text and str(done.pk) not in caplog.text

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="support.webhooks.cleanup"):
        assert trim_events(timezone.now()) == (0, 0)
    assert caplog.text == ""


def test_null_fields_count_as_trimmed() -> None:
    event(Status.COMPLETE, body=None, headers=None, content=None, ip_address=None)

    assert trim_events(timezone.now()) == (0, 0)


def test_errors_are_kept_until_the_retention_ends() -> None:
    days = settings.WEBHOOK_ERROR_RETENTION_DAYS
    young = event(Status.ERROR, age_days=days - 0.5)
    old = event(Status.ERROR, age_days=days + 0.5)
    old_complete = event(Status.COMPLETE, age_days=days + 30)

    assert trim_events(timezone.now()) == (1, 1)

    assert fresh(young).body == BODY  # ещё можно повторить
    assert not WebhookEvent.objects.filter(pk=old.pk).exists()
    assert WebhookEvent.objects.filter(pk=old_complete.pk).exists()


def test_new_and_running_events_are_untouched() -> None:
    waiting = [event(Status.NEW, age_days=100), event(Status.IN_PROGRESS, age_days=100)]

    assert trim_events(timezone.now()) == (0, 0)

    for item in waiting:
        assert fresh(item).body == BODY


def test_retention_comes_from_settings(settings: Any) -> None:
    settings.WEBHOOK_ERROR_RETENTION_DAYS = 30
    kept = event(Status.ERROR, age_days=10)

    assert trim_events(timezone.now()) == (0, 0)
    assert WebhookEvent.objects.filter(pk=kept.pk).exists()


def test_task_runs_the_cleanup_and_is_scheduled() -> None:
    event(Status.COMPLETE)

    assert trim_webhook_events_task() == (1, 0)
    entry = settings.CELERY_BEAT_SCHEDULE["trim_webhook_events_task"]
    assert entry["task"] == "support.tasks.trim_webhook_events_task"
