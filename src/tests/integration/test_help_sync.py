"""Сверка копии HELP командой ``help_sync`` (#255, ADR-0007). Статьи придуманы для тестов."""

from __future__ import annotations

import io
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.utils import timezone
from pytest_mock import MockerFixture

from support.help import gateway as help_gateway
from support.help.gateway import HelpContractError
from support.help.sync import refresh_guide
from support.models import AuditAction, AuditEntry, KbArticle, KbSource
from tests.integration.fake_help import FakeHelp, guide

pytestmark = pytest.mark.django_db


@pytest.fixture
def help_(mocker: MockerFixture) -> FakeHelp:
    fake = FakeHelp()
    mocker.patch("support.management.commands.help_sync.HelpGateway", side_effect=fake.gateway)
    return fake


def sync() -> str:
    out = io.StringIO()
    call_command("help_sync", stdout=out)
    return out.getvalue()


def stored(help_: FakeHelp, **over: Any) -> str:
    guide_id = help_.add(guide(**over))
    refresh_guide(UUID(guide_id), gateway=help_.gateway())
    return guide_id


def test_sync_saves_listed_and_writes_journal(help_: FakeHelp) -> None:
    first, second = help_.add(guide()), help_.add(guide(title="Вторая"))
    help_.add(guide(status="DRAFT"))
    assert "сохранено 2, скрыто 0, черновиков вне копии 1" in sync()
    assert set(KbArticle.objects.values_list("id", flat=True)) == {first, second}
    entry = AuditEntry.objects.get(action=AuditAction.KB_SYNCED)
    assert entry.details == {"saved": 2, "removed": 0, "absent": 1, "visible": 2}


def test_sync_reads_every_page(help_: FakeHelp, mocker: MockerFixture) -> None:
    mocker.patch.object(help_gateway, "PAGE_SIZE", 2)
    for _ in range(5):
        help_.add(guide())
    sync()
    assert KbArticle.objects.count() == 5


def test_missing_guide_is_reread_and_hidden_only_on_404(help_: FakeHelp) -> None:
    gone, kept = stored(help_), stored(help_)
    del help_.guides[gone]
    # Строка выпала из списка, но H-1 её отдаёт (стык страниц): статья остаётся видимой.
    hidden_row = help_.guides.pop(kept)
    help_.on_request = lambda r: (
        httpx.Response(200, json=hidden_row) if r.url.path.endswith(f"{kept}/") else None
    )
    assert "скрыто 1" in sync()
    assert KbArticle.objects.get(id=gone).removed_at is not None
    assert KbArticle.objects.get(id=kept).removed_at is None


def test_listed_draft_hides_visible_article(help_: FakeHelp) -> None:
    guide_id = stored(help_)
    help_.guides[guide_id]["status"] = "DRAFT"
    assert "скрыто 1" in sync()
    assert KbArticle.objects.get(id=guide_id).removed_at is not None


def test_hidden_article_returns_when_published_again(help_: FakeHelp) -> None:
    guide_id = stored(help_)
    KbArticle.objects.filter(id=guide_id).update(removed_at=timezone.now())
    sync()
    assert KbArticle.objects.get(id=guide_id).removed_at is None


def test_failed_page_hides_nothing_and_writes_no_journal(
    help_: FakeHelp, mocker: MockerFixture
) -> None:
    mocker.patch.object(help_gateway, "PAGE_SIZE", 1)
    orphan = stored(help_)
    del help_.guides[orphan]
    help_.add(guide())
    help_.add(guide())
    help_.on_request = lambda r: (
        httpx.Response(503) if r.url.params.get("offset") == "1" else None
    )
    with pytest.raises(
        CommandError, match="^Сверка прервана, журнал не записан; часть статей могла обновиться: "
    ):
        sync()
    assert KbArticle.objects.get(id=orphan).removed_at is None
    assert KbArticle.objects.filter(removed_at__isnull=True).count() == 2  # первая успела
    assert not AuditEntry.objects.filter(action=AuditAction.KB_SYNCED).exists()


@pytest.mark.parametrize(
    "page",
    [
        {"results": [{"id": str(uuid4())}], "next": None},
        {"results": [{"id": str(uuid4()), "status": "PUBLISHED"}], "next": None},
        {"results": [{"id": "x", "status": "ACTIVE"}], "next": None},
        {"next": None},
    ],
)
def test_malformed_list_is_contract_error(help_: FakeHelp, page: dict[str, Any]) -> None:
    orphan = stored(help_)
    del help_.guides[orphan]
    help_.on_request = lambda r: (
        httpx.Response(200, json=page) if r.url.path.endswith("/guide/") else None
    )
    with pytest.raises(CommandError, match="прервана"):
        sync()
    assert KbArticle.objects.get(id=orphan).removed_at is None


def test_list_404_is_contract_error(help_: FakeHelp) -> None:
    help_.on_request = lambda r: httpx.Response(404) if r.url.path.endswith("/guide/") else None
    with pytest.raises(HelpContractError, match="404"):
        list(help_.gateway().guides())


def test_sync_touches_only_help_articles(help_: FakeHelp) -> None:
    KbArticle.objects.create(
        id="OSLA-KB-0001",
        number=1,
        title="Пакет",
        body="текст",
        source=KbSource.PACKAGE,
        imported_at=timezone.now(),
    )
    sync()
    assert KbArticle.objects.get(id="OSLA-KB-0001").removed_at is None


def test_repeated_row_is_read_once(help_: FakeHelp) -> None:
    raw = guide()
    help_.on_request = lambda r: (
        httpx.Response(200, json={"results": [raw, raw], "next": None})
        if r.url.path.endswith("/guide/")
        else httpx.Response(200, json=raw)
    )
    assert "сохранено 1" in sync()
    assert len(help_.requests) == 2


def test_without_help_host_sync_refuses(help_: FakeHelp) -> None:
    with override_settings(ASU_S_HELP_HOST=""), pytest.raises(CommandError, match="не задан"):
        sync()
    assert help_.requests == []


def test_failed_guide_is_named_in_the_error(help_: FakeHelp) -> None:
    guide_id = help_.add(guide(title=""))
    with pytest.raises(CommandError, match=f"статья {guide_id}: guide.title"):
        sync()
    help_.guides[guide_id]["title"] = "Есть"
    help_.fail = 503
    with pytest.raises(CommandError, match="503"):
        sync()


def test_failed_guide_during_missing_step_is_named(help_: FakeHelp) -> None:
    orphan = stored(help_)
    del help_.guides[orphan]
    help_.on_request = lambda r: None if r.url.path.endswith("/guide/") else httpx.Response(503)
    with pytest.raises(CommandError, match=f"статья {orphan}"):
        sync()
