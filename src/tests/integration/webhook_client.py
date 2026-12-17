"""Доставка вебхука ASU в тестах: через настоящий приём, обработку вызывает сам тест."""

from __future__ import annotations

from typing import Any

import pytest
from asu_s_sdk.django.webhooks.models import WebhookEvent
from asu_s_sdk.django.webhooks.tasks import handle_asu_webhook_task
from asu_s_sdk.utils.django.crypto import encrypt
from django.conf import settings
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

URL = "/api/internal/v1/webhooks/events/"


def token() -> str:
    return f"Token {encrypt(settings.SECRET_KEY)}"


@pytest.fixture
def queued(mocker: MockerFixture) -> Any:
    """Celery в тестах не нужен: задачу обработки вызывает сам тест."""
    return mocker.patch("asu_s_sdk.django.webhooks.api.v1.views.event.handle_asu_webhook_task")


def deliver(body: dict[str, Any]) -> WebhookEvent:
    """Принять вебхук через API и обработать его, как это сделал бы Celery."""
    response = APIClient().post(URL, body, format="json", headers={"Authorization": token()})
    assert response.status_code == 200
    event = WebhookEvent.objects.latest("created_at")
    handle_asu_webhook_task(str(event.id))
    event.refresh_from_db()
    return event
