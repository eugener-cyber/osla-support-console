"""Приём и хранение событий продукта (#80, ADR-0011)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from asu_s_sdk.django.webhooks.enums import WebhookEventStatus
from django.conf import settings
from django.utils import timezone
from pytest_mock import MockerFixture

from support.models import ProductEvent
from support.product_events import store
from support.product_events.store import PRODUCT_TYPES, delete_expired, store_event
from support.services.events import EventValidationError
from support.tasks import delete_expired_events_task
from tests.integration.webhook_client import deliver, queued  # noqa: F401  # фикстура
from tests.unit.services.event_examples import (
    COMPANY_ID,
    REQUEST_ID,
    USER_ID,
    VALID,
)

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)


def example(event_type: str, **over: Any) -> dict[str, Any]:
    return dict(VALID[event_type]) | {"event_id": str(uuid4())} | over


@pytest.mark.parametrize("event_type", [t.value for t in PRODUCT_TYPES])
def test_every_product_type_is_stored_with_contract_fields(event_type: str) -> None:
    data = example(event_type)

    assert store_event(event_type, data, now=NOW) is True

    saved = ProductEvent.objects.get(pk=data["event_id"])
    assert saved.type == event_type
    assert saved.occurred_at == datetime.fromisoformat(str(data["occurred_at"]))
    assert {"event_id", "occurred_at", "schema_version"}.isdisjoint(saved.data)
    # Всё, что прислали, кроме служебных полей, лежит либо в колонке, либо в data.
    columns = {"company_id", "user_id", "platform", "request_id"}
    assert set(data) - {"event_id", "occurred_at", "schema_version"} <= set(saved.data) | columns


def test_columns_of_a_login() -> None:
    store_event("user_login", example("user_login"), now=NOW)

    saved = ProductEvent.objects.get()
    assert (saved.company_id, saved.user_id, saved.platform, saved.request_id) == (
        UUID(COMPANY_ID), UUID(USER_ID), "web", None)  # fmt: skip
    assert saved.data == {"method": "oidc", "app_version": "1.4.142", "browser": "chrome-131",
                          "os": "windows-11"}  # fmt: skip


def test_request_id_is_a_column() -> None:
    store_event("permission_denied", example("permission_denied"), now=NOW)

    assert ProductEvent.objects.get().request_id == UUID(REQUEST_ID)


def test_failure_without_company_is_kept() -> None:
    data = example("action_failed", company_id=None, user_id=None)

    store_event("action_failed", data, now=NOW)

    saved = ProductEvent.objects.get()
    assert (saved.company_id, saved.user_id) == (None, None)


def test_repeat_changes_nothing() -> None:
    data = example("screen_viewed")
    store_event("screen_viewed", data, now=NOW)

    assert store_event("screen_viewed", data | {"screen": "disk"}, now=NOW) is False

    assert ProductEvent.objects.get().data["screen"] == VALID["screen_viewed"]["screen"]


def test_entity_changed_is_not_a_product_event() -> None:
    with pytest.raises(EventValidationError, match="type"):
        store_event("entity_changed", dict(VALID["entity_changed"]), now=NOW)


@pytest.mark.parametrize(
    ("skew", "stored"), [(timedelta(minutes=5), True), (timedelta(minutes=5, seconds=1), False)]
)
def test_event_from_the_future(skew: timedelta, stored: bool) -> None:
    data = example("user_logout", occurred_at=(NOW + skew).isoformat())

    if stored:
        store_event("user_logout", data, now=NOW)
    else:
        with pytest.raises(EventValidationError, match="occurred_at"):
            store_event("user_logout", data, now=NOW)

    assert ProductEvent.objects.exists() is stored


# --- через приём вебхуков ----------------------------------------------------------------------


def test_webhook_stores_the_event(queued: Any, mocker: MockerFixture) -> None:
    mocker.patch("support.webhooks.handlers.timezone.now", return_value=NOW)
    data = example("scenario_step")

    event = deliver({"type": "scenario_step", "data": data})

    assert event.status == WebhookEventStatus.COMPLETE
    assert ProductEvent.objects.filter(pk=data["event_id"]).exists()


def test_extra_field_is_refused_and_logged_without_its_value(
    queued: Any, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "https://osla.example/disk/Договор-Иванова.pdf"
    data = example("screen_viewed", url=secret)

    with caplog.at_level(logging.WARNING, logger="support.webhooks.handlers"):
        event = deliver({"type": "screen_viewed", "data": data})

    assert event.status == WebhookEventStatus.ERROR
    assert "url" in event.error and secret not in event.error
    assert not ProductEvent.objects.exists()
    assert "screen_viewed" in caplog.text and "url" in caplog.text
    assert secret not in caplog.text


# --- срок хранения -----------------------------------------------------------------------------


def test_cleanup_deletes_only_expired_events_in_batches(mocker: MockerFixture) -> None:
    mocker.patch.object(store, "CLEANUP_BATCH", 2)
    cutoff = NOW - timedelta(days=settings.PRODUCT_EVENT_RETENTION_DAYS)
    for moment in (cutoff - timedelta(seconds=1),) * 5 + (cutoff, cutoff + timedelta(days=1)):
        ProductEvent.objects.create(event_id=uuid4(), type="user_logout", occurred_at=moment)

    assert delete_expired(NOW) == 5
    assert ProductEvent.objects.count() == 2
    assert delete_expired(NOW) == 0


def test_cleanup_task_is_scheduled(mocker: MockerFixture) -> None:
    ProductEvent.objects.create(
        event_id=uuid4(), type="user_logout", occurred_at=timezone.now() - timedelta(days=91)
    )

    assert delete_expired_events_task() == 1
    entry = settings.CELERY_BEAT_SCHEDULE["delete_expired_events_task"]
    assert entry["task"] == "support.tasks.delete_expired_events_task"


def test_retention_default_is_90_days() -> None:
    assert settings.PRODUCT_EVENT_RETENTION_DAYS == 90
