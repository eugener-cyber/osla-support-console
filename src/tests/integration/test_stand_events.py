"""Генератор событий стенда (#80): события по контракту доходят до ленты через приём."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from asu_s_sdk.django.webhooks.enums import WebhookEventStatus
from asu_s_sdk.django.webhooks.models import WebhookEvent
from asu_s_sdk.django.webhooks.tasks import handle_asu_webhook_task
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from stand import send_events
from stand.client_token import NotStand
from stand.fake_asu.data import uid
from support.models import ProductEvent
from support.services.events import parse_event
from tests.integration.webhook_client import token

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)


def test_every_stand_event_is_valid_by_the_contract() -> None:
    bodies = send_events.events(NOW)

    assert {b["type"] for b in bodies} == {
        "user_login", "user_logout", "screen_viewed", "scenario_step", "permission_denied",
        "action_failed", "client_error"}  # fmt: skip
    for body in bodies:
        parse_event(body["type"], body["data"])
    assert len({b["data"]["event_id"] for b in bodies}) == len(bodies)


def test_ids_do_not_change_between_runs() -> None:
    first = [b["data"]["event_id"] for b in send_events.events(NOW)]

    assert [b["data"]["event_id"] for b in send_events.events(timezone.now())] == first


class Intake:
    """httpx-транспорт в настоящий приём консоли: тот же путь, что у ASU."""

    def __init__(self) -> None:
        self.api = APIClient()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        response = self.api.post(
            request.url.path, data=request.content, content_type="application/json",
            headers={"Authorization": request.headers["Authorization"]},
        )  # fmt: skip
        return httpx.Response(response.status_code)


def test_sent_events_reach_the_store_once(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    mocker.patch("asu_s_sdk.django.webhooks.api.v1.views.event.handle_asu_webhook_task")
    mocker.patch("support.webhooks.handlers.timezone.now", return_value=NOW)
    monkeypatch.setenv("ENVIRONMENT", "stand")
    bodies = send_events.events(NOW)
    client = httpx.Client(transport=httpx.MockTransport(Intake()), base_url="http://console")

    for _ in range(2):
        assert send_events.send(bodies, client, token()) == len(bodies)
    for event in WebhookEvent.objects.all():
        handle_asu_webhook_task(str(event.id))

    assert not WebhookEvent.objects.exclude(status=WebhookEventStatus.COMPLETE).exists()
    assert ProductEvent.objects.count() == len(bodies)
    petrov = ProductEvent.objects.filter(user_id=uid("user:petrov"))
    assert petrov.filter(type="action_failed").exists()


@pytest.mark.parametrize("environment", ["", "test", "prod"])
def test_sending_refuses_outside_the_stand(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)

    with pytest.raises(NotStand):
        send_events.send(send_events.events(NOW), httpx_client(), "Token x")


def httpx_client() -> httpx.Client:
    def refuse(
        request: httpx.Request,
    ) -> httpx.Response:  # pragma: no cover - до отправки не доходит
        raise AssertionError("событие ушло вне стенда")

    return httpx.Client(transport=httpx.MockTransport(refuse), base_url="http://console")
