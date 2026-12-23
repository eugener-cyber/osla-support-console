"""Генератор событий стенда (#80): события по контракту доходят до ленты через приём."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from asu_s_sdk.django.webhooks.enums import WebhookEventStatus
from asu_s_sdk.django.webhooks.models import WebhookEvent
from asu_s_sdk.django.webhooks.tasks import handle_asu_webhook_task
from django.conf import settings
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from stand import recount_stages, send_events
from stand.client_token import NotStand
from stand.fake_asu import data
from stand.fake_asu.app import FakeAsu
from stand.fake_asu.data import uid
from support.help.gateway import HelpGateway
from support.models import CompanyStage, KbArticle, ProductEvent
from support.services.events import parse_event
from support.services.funnel import Stage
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
    # Этапы воронки стенда (#84): разные этапы, «Север» застрял на «Администратор вошёл».
    recount_stages.recount()
    reached = {
        key: max(CompanyStage.objects.filter(company_id=uid(f"company:{key}")).values_list(
            "stage", flat=True), default=None)
        for key in ("monolit", "sever", "podryad", "new")
    }  # fmt: skip
    assert reached == {
        "monolit": Stage.ACTIVATED, "sever": Stage.ADMIN_LOGGED_IN,
        "podryad": Stage.FIRST_VALUE, "new": None,
    }  # fmt: skip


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


def test_recount_refuses_outside_the_stand(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "prod")

    with pytest.raises(NotStand):
        recount_stages.recount()


def test_recount_waits_for_pending_webhooks_but_not_forever(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "stand")
    WebhookEvent.objects.create(body={"type": "user_login", "data": {}})
    pauses: list[float] = []

    assert recount_stages.wait_for_webhooks(timeout=2, sleep=pauses.append) is False
    assert pauses == [recount_stages.PAUSE] * 4
    assert recount_stages.recount(wait=lambda: False) == 0
    assert "задача через 10 минут" in capsys.readouterr().err


def test_help_events_refresh_stand_guides(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    # События HELP идут через настоящий приём, статьи читаются из заглушки (#255).
    mocker.patch("asu_s_sdk.django.webhooks.api.v1.views.event.handle_asu_webhook_task")
    fake = FakeAsu(settings.SECRET_KEY)
    mocker.patch(
        "support.webhooks.handlers._help_gateway",
        side_effect=lambda: HelpGateway(transport=httpx.WSGITransport(app=fake)),
    )
    monkeypatch.setenv("ENVIRONMENT", "stand")
    bodies = send_events.help_events()
    client = httpx.Client(transport=httpx.MockTransport(Intake()), base_url="http://console")
    for _ in range(2):
        send_events.send(bodies, client, token())
    for event in WebhookEvent.objects.all():
        handle_asu_webhook_task(str(event.id))

    assert not WebhookEvent.objects.exclude(status=WebhookEventStatus.COMPLETE).exists()
    published = {g["id"] for g in data.GUIDES if g["status"] == "ACTIVE"}
    assert set(KbArticle.objects.values_list("id", flat=True)) == published
    assert [b["data"]["event_id"] for b in send_events.help_events()] == [
        b["data"]["event_id"] for b in bodies
    ]
