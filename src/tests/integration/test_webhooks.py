"""Приём событий ASU: точка приёма, обработчики, повторы (WP4a, #56, ADR-0008)."""

from __future__ import annotations

import io
from typing import Any
from uuid import UUID, uuid4

import pytest
from asu_s_sdk.django.webhooks.enums import WebhookEventStatus
from asu_s_sdk.django.webhooks.models import WebhookEvent
from asu_s_sdk.django.webhooks.tasks import handle_asu_webhook_task
from asu_s_sdk.utils.django.crypto import encrypt
from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import RequestFactory
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from support.models import AuditAction, AuditEntry, ClientCompany, ClientUser, ProcessedEvent
from support.webhooks.handlers import CORE_TIMEOUT_SECONDS, _gateway
from support.webhooks.views import SafeWebhookEventView
from tests.integration.fake_core import FakeCore, company, user

pytestmark = pytest.mark.django_db

URL = "/api/internal/v1/webhooks/events/"


def token() -> str:
    return f"Token {encrypt(settings.SECRET_KEY)}"


@pytest.fixture
def core(mocker: MockerFixture) -> FakeCore:
    fake = FakeCore()
    mocker.patch("support.webhooks.handlers._gateway", side_effect=fake.gateway)
    return fake


@pytest.fixture
def queued(mocker: MockerFixture) -> Any:
    """Celery в тестах не нужен: задачу обработки вызывает сам тест."""
    return mocker.patch("asu_s_sdk.django.webhooks.api.v1.views.event.handle_asu_webhook_task")


def changed(model: str, object_id: str, **over: Any) -> dict[str, Any]:
    data = {
        "schema_version": "1",
        "event_id": str(uuid4()),
        "occurred_at": "2026-12-17T09:00:00+03:00",
        "source": "CORE",
        "model": model,
        "action": "updated",
        "object_id": object_id,
        "company_id": str(uuid4()),
        "actor_user_id": None,
        "user_id": None,
    } | over
    return {"type": "entity_changed", "data": data}


def deliver(body: dict[str, Any]) -> WebhookEvent:
    """Принять вебхук через API и обработать его, как это сделал бы Celery."""
    response = APIClient().post(URL, body, format="json", headers={"Authorization": token()})
    assert response.status_code == 200
    event = WebhookEvent.objects.latest("created_at")
    handle_asu_webhook_task(str(event.id))
    event.refresh_from_db()
    return event


# --- точка приёма ----------------------------------------------------------------------------


def test_event_is_stored_without_credentials_and_queued(queued: Any) -> None:
    response = APIClient().post(
        URL,
        {"type": "entity_changed", "data": {}},
        format="json",
        headers={"Authorization": token(), "Cookie": "sessionid=x", "X-Trace": "t-1"},
    )

    assert response.status_code == 200
    event = WebhookEvent.objects.get()
    stored = {k.lower() for k in event.headers}
    assert {"authorization", "cookie"}.isdisjoint(stored)
    assert "x-trace" in stored
    assert "Token" not in event.content and "Token" not in str(event.headers)
    queued.delay.assert_called_once_with(str(event.id))


def test_cached_request_headers_do_not_leak_the_token(queued: Any) -> None:
    request = RequestFactory().post(
        URL,
        data={"type": "x", "data": {}},
        content_type="application/json",
        headers={"Authorization": token(), "Proxy-Authorization": "Basic eA=="},
    )
    assert "Authorization" in request.headers  # кеш заполнен до представления

    response = SafeWebhookEventView.as_view()(request)

    assert response.status_code == 200
    stored = {k.lower() for k in WebhookEvent.objects.get().headers}
    assert {"authorization", "proxy-authorization"}.isdisjoint(stored)


@pytest.mark.parametrize(
    ("authorization", "status"),
    [
        (None, 401),
        ("Token not-a-fernet-token", 401),
        (f"Token {encrypt('чужой ключ')}", 401),
        ("Bearer x", 401),
    ],
    ids=["none", "garbage", "foreign-key", "jwt-scheme"],
)
def test_only_the_internal_token_is_accepted(
    queued: Any, authorization: str | None, status: int
) -> None:
    headers = {"Authorization": authorization} if authorization else {}
    response = APIClient().post(URL, {"type": "x", "data": {}}, format="json", headers=headers)

    assert response.status_code == status
    assert not WebhookEvent.objects.exists()


# --- entity_changed --------------------------------------------------------------------------


def test_company_change_refreshes_the_copy_once(core: FakeCore) -> None:
    c = core.add("companies", company())
    body = changed("Company", c["id"])

    first = deliver(body)
    c["name"] = "Изменено в Core"
    again = deliver(body)  # повтор доставки с тем же event_id

    assert (first.status, again.status) == (
        WebhookEventStatus.COMPLETE,
        WebhookEventStatus.COMPLETE,
    )
    assert ClientCompany.objects.get(id=c["id"]).name == "СК Монолит"
    assert ProcessedEvent.objects.count() == 1
    assert len([r for r in core.requests if "/company/" in r.url.path]) == 1


def test_membership_change_refreshes_the_user(core: FakeCore) -> None:
    c = core.add("companies", company())
    u = core.add("users", user(c["id"]))

    deliver(changed("CompanyUser", u["company_users"][0]["id"], user_id=u["id"]))

    assert ClientUser.objects.filter(id=u["id"]).exists()


def test_failure_rolls_back_so_a_retry_processes_the_event(core: FakeCore) -> None:
    c = core.add("companies", company())
    core.fail = 503

    failed = deliver(changed("Company", c["id"]))

    assert failed.status == WebhookEventStatus.ERROR
    assert "503" in (failed.error or "")
    assert not ProcessedEvent.objects.exists()

    core.fail = None
    out = io.StringIO()
    call_command("webhook_retry", "--errors", stdout=out)

    assert "успешно 1, снова с ошибкой 0" in out.getvalue()
    assert ClientCompany.objects.filter(id=c["id"]).exists()
    entry = AuditEntry.objects.filter(action=AuditAction.EVENT_RETRIED).get()
    assert (entry.actor_role, entry.object_id) == ("system", str(failed.id))
    assert entry.details == {"type": "entity_changed"}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            {"type": "entity_changed", "data": {"schema_version": "1"}},
            "обязательное поле отсутствует",
        ),
        (changed("CompanyUser", str(uuid4())), "user_id: обязателен"),
        ({"type": "user_login", "data": {}}, "not found"),
        (
            {"type": "WEBHOOK_SUBSCRIPTION", "data": {"source": "TASK", "model": "task"}},
            "TASK.task",
        ),
        (
            {"type": "WEBHOOK_SUBSCRIPTION", "data": {"source": "CORE", "model": "company"}},
            "data.id",
        ),
        (
            {
                "type": "WEBHOOK_SUBSCRIPTION",
                "data": {"source": "CORE", "model": "company", "data": {"id": "1"}},
            },
            "UUID",
        ),
    ],
    ids=["incomplete", "membership-without-user", "no-handler", "foreign-model", "no-id", "bad-id"],
)
def test_bad_events_end_in_error_with_a_reason(
    core: FakeCore, body: dict[str, Any], message: str
) -> None:
    event = deliver(body)

    assert event.status == WebhookEventStatus.ERROR
    assert message in (event.error or "")


# --- штатная подписка SDK --------------------------------------------------------------------


def test_subscription_webhook_for_a_company(core: FakeCore) -> None:
    c = core.add("companies", company())
    body = {
        "type": "WEBHOOK_SUBSCRIPTION",
        "data": {
            "source": "CORE",
            "version": "1.4.143",
            "app": "core",
            "model": "company",
            "data": c,
        },
    }

    assert deliver(body).status == WebhookEventStatus.COMPLETE
    assert ClientCompany.objects.filter(id=c["id"]).exists()


# --- повтор и окружение ----------------------------------------------------------------------


def test_retry_of_one_event_and_unknown_id(core: FakeCore) -> None:
    c = core.add("companies", company())
    core.fail = 500
    event = deliver(changed("Company", c["id"]))
    core.fail = None

    call_command("webhook_retry", "--id", str(event.id), stdout=io.StringIO())
    event.refresh_from_db()

    assert event.status == WebhookEventStatus.COMPLETE
    with pytest.raises(CommandError, match="не найдено или не в статусе ERROR"):
        call_command("webhook_retry", "--id", str(event.id))


def test_handlers_use_a_short_core_timeout() -> None:
    from asu_s_sdk.connectors.asu_s.core.user import AsuCoreUserConnector

    connector = _gateway()._connector(AsuCoreUserConnector)

    assert connector.client_options["timeout"] == CORE_TIMEOUT_SECONDS < 30


def test_webhook_cleanup_is_scheduled() -> None:
    task = settings.CELERY_BEAT_SCHEDULE["clear_asu_webhook_task"]["task"]
    assert task == "asu_s_sdk.django.webhooks.tasks.clear_asu_webhook_task"


def test_app_role_can_work_with_the_new_tables() -> None:
    role = f"support_app_{uuid4().hex[:8]}"
    with connection.cursor() as cursor:
        cursor.execute(f'CREATE ROLE "{role}" NOLOGIN')
    call_command("grant_app_role", role, stdout=io.StringIO())

    with connection.cursor() as cursor:
        cursor.execute(f'SET LOCAL ROLE "{role}"')
        ProcessedEvent.objects.create(event_id=uuid4(), type="entity_changed")
        WebhookEvent.objects.create(body={}, headers={})
        cursor.execute("RESET ROLE")

    assert ProcessedEvent.objects.count() == 1
