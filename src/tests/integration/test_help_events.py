"""Копия статей HELP по событию ``HELP_GUIDE_CHANGED`` (#255, ADR-0007, ADR-0017).

Статьи придуманы для тестов. События проходят настоящий приём вебхуков SDK.
"""

from __future__ import annotations

import io
from typing import Any
from uuid import UUID, uuid4

import pytest
from asu_s_sdk.django.webhooks.enums import WebhookEventStatus
from django.core.management import call_command
from django.test import override_settings
from pytest_mock import MockerFixture

from support.help.sync import HelpNotConfigured, Result, refresh_guide, require_configured
from support.kb import visible_articles
from support.models import KbArticle, KbSource, ProcessedEvent
from support.webhooks.handlers import CORE_TIMEOUT_SECONDS, _help_gateway
from tests.integration.fake_help import FakeHelp, guide
from tests.integration.webhook_client import deliver, queued  # noqa: F401  # фикстура queued

pytestmark = pytest.mark.django_db


@pytest.fixture
def help_(mocker: MockerFixture) -> FakeHelp:
    fake = FakeHelp()
    mocker.patch("support.webhooks.handlers._help_gateway", side_effect=fake.gateway)
    return fake


def changed(guide_id: str, **over: Any) -> dict[str, Any]:
    return {
        "type": "HELP_GUIDE_CHANGED",
        "data": {"event_id": str(uuid4()), "guide_id": guide_id} | over,
    }


@pytest.mark.usefixtures("queued")
def test_event_creates_then_updates_article(help_: FakeHelp) -> None:
    guide_id = help_.add(guide(tags=[{"id": "t", "name": "Подпись"}]))
    event = deliver(changed(guide_id))
    assert event.status == WebhookEventStatus.COMPLETE
    stored = KbArticle.objects.get(id=guide_id)
    assert (stored.source, stored.number, stored.removed_at) == (KbSource.HELP, None, None)
    assert stored.category == "Журналы" and stored.tags == ["Подпись"]
    assert stored.search_text == "как подписать запись журнала журналы подпись"
    assert stored.body.startswith("# Подпись")
    help_.guides[guide_id]["title"] = "Подпись записи"
    deliver(changed(guide_id))
    assert KbArticle.objects.get(id=guide_id).title == "Подпись записи"


@pytest.mark.usefixtures("queued")
def test_repeated_event_id_is_skipped(help_: FakeHelp) -> None:
    guide_id = help_.add(guide())
    body = changed(guide_id)
    deliver(body)
    help_.guides[guide_id]["title"] = "Новое"
    assert deliver(body).status == WebhookEventStatus.COMPLETE
    assert KbArticle.objects.get(id=guide_id).title == "Как подписать запись журнала"
    assert len(help_.requests) == 1


@pytest.mark.usefixtures("queued")
@pytest.mark.parametrize("hide", ["draft", "deleted"])
def test_draft_or_deleted_hides_and_return_shows_again(help_: FakeHelp, hide: str) -> None:
    guide_id = help_.add(guide())
    deliver(changed(guide_id))
    raw = help_.guides.pop(guide_id)
    if hide == "draft":
        help_.add(raw | {"status": "DRAFT", "title": "Черновик"})
    deliver(changed(guide_id))
    stored = KbArticle.objects.get(id=guide_id)
    assert stored.removed_at is not None
    assert stored.title == "Как подписать запись журнала"  # черновик в копию не попадает
    help_.add(raw)
    deliver(changed(guide_id))
    assert KbArticle.objects.get(id=guide_id).removed_at is None


def test_unknown_unpublished_guide_leaves_nothing(help_: FakeHelp) -> None:
    gateway = help_.gateway()
    assert refresh_guide(uuid4(), gateway=gateway) is Result.ABSENT
    draft = help_.add(guide(status="DRAFT"))
    assert refresh_guide(UUID(draft), gateway=gateway) is Result.ABSENT
    assert not KbArticle.objects.exists()


@pytest.mark.usefixtures("queued")
@pytest.mark.parametrize(
    "data",
    [
        {"event_id": str(uuid4())},
        {"event_id": str(uuid4()), "guide_id": "../../core/user"},
        {"event_id": str(uuid4()), "guide_id": 5},
        {"event_id": "нет", "guide_id": str(uuid4())},
        {"event_id": str(uuid4()), "guide_id": str(uuid4()), "extra": "x"},
    ],
)
def test_malformed_event_fails_before_any_request(help_: FakeHelp, data: dict[str, Any]) -> None:
    event = deliver({"type": "HELP_GUIDE_CHANGED", "data": data})
    assert event.status == WebhookEventStatus.ERROR
    assert help_.requests == [] and not ProcessedEvent.objects.exists()


@pytest.mark.usefixtures("queued")
def test_help_failure_keeps_copy_and_retry_succeeds(help_: FakeHelp) -> None:
    guide_id = help_.add(guide())
    deliver(changed(guide_id))
    help_.guides[guide_id]["title"] = "После сбоя"
    help_.fail = 503
    event = deliver(changed(guide_id))
    assert event.status == WebhookEventStatus.ERROR
    assert KbArticle.objects.get(id=guide_id).title == "Как подписать запись журнала"
    help_.fail = None
    call_command("webhook_retry", "--id", str(event.id), stdout=io.StringIO())
    assert KbArticle.objects.get(id=guide_id).title == "После сбоя"


@pytest.mark.usefixtures("queued")
def test_foreign_id_in_answer_changes_nothing(help_: FakeHelp) -> None:
    guide_id = help_.add(guide())
    help_.guides[guide_id] = guide()  # HELP вернул чужую статью
    assert deliver(changed(guide_id)).status == WebhookEventStatus.ERROR
    assert not KbArticle.objects.exists() and not ProcessedEvent.objects.exists()


@pytest.mark.usefixtures("queued")
def test_without_help_host_event_waits_for_retry(help_: FakeHelp) -> None:
    guide_id = help_.add(guide())
    with override_settings(ASU_S_HELP_HOST=""):
        event = deliver(changed(guide_id))
        assert event.status == WebhookEventStatus.ERROR
        assert help_.requests == [] and not ProcessedEvent.objects.exists()
        with pytest.raises(HelpNotConfigured):
            require_configured()
    call_command("webhook_retry", "--id", str(event.id), stdout=io.StringIO())
    assert KbArticle.objects.filter(id=guide_id).exists()


@pytest.mark.usefixtures("queued")
def test_html_and_unknown_markup_are_stored_as_is(help_: FakeHelp) -> None:
    # Проверка тегов пакета к HELP не применяется: показ выводит разметку текстом (план R3).
    body = "<script>alert(1)</script>\n\n[x](javascript:alert(1))\n\n| a | b |\n\n```\ncode\n```"
    guide_id = help_.add(guide(content=body))
    assert deliver(changed(guide_id)).status == WebhookEventStatus.COMPLETE
    assert KbArticle.objects.get(id=guide_id).body == body


@pytest.mark.usefixtures("queued")
def test_events_fill_the_copy_but_packages_stay_visible(help_: FakeHelp) -> None:
    guide_id = help_.add(guide())
    deliver(changed(guide_id))
    assert not visible_articles().filter(id=guide_id).exists()
    with override_settings(KB_SOURCE="help"):
        assert visible_articles().filter(id=guide_id).exists()


def test_handler_gateway_has_short_timeout() -> None:
    # Обработчик держит транзакцию на время запроса в HELP: таймаут короче штатных 30 с SDK.
    assert _help_gateway()._timeout == CORE_TIMEOUT_SECONDS
