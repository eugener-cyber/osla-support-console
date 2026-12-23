"""Шлюз HELP (#255): заголовки, коды ответа и строгий разбор статьи по контракту H-1."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from support.help.gateway import BODY_MAX, HelpContractError, HelpUnavailable, parse_guide
from tests.integration.fake_help import FakeHelp, guide


@pytest.fixture
def help_() -> FakeHelp:
    return FakeHelp()


def test_reads_guide_with_service_token(help_: FakeHelp) -> None:
    guide_id = help_.add(guide(related_guides=[{"id": str(uuid4()), "title": "Связь"}]))
    found = help_.gateway().guide(UUID(guide_id))
    assert found is not None and found.published
    assert (found.title, found.category, found.category_order) == (
        "Как подписать запись журнала",
        "Журналы",
        1,
    )
    assert found.tags == ("подпись",) and len(found.related) == 1
    sent = help_.requests[0]
    assert sent.url.host == "help.test"
    assert sent.url.path == f"/api/internal/v1/guides/guide/{guide_id}/"
    assert sent.headers["Authorization"].startswith("Token ")


def test_404_is_none_and_errors_are_unavailable(help_: FakeHelp) -> None:
    assert help_.gateway().guide(uuid4()) is None
    help_.fail = 503
    with pytest.raises(HelpUnavailable, match="503"):
        help_.gateway().guide(uuid4())
    assert len(help_.requests) == 2  # повторов SDK нет


def test_network_failure_is_unavailable(help_: FakeHelp) -> None:
    def down(request: httpx.Request) -> None:
        raise httpx.ConnectError("нет связи", request=request)

    help_.on_request = down
    with pytest.raises(HelpUnavailable, match="недоступен"):
        help_.gateway().guide(uuid4())


def parse(**over: Any) -> Any:
    raw = guide(**over)
    return parse_guide(raw, UUID(raw["id"]))


def test_guide_without_category_and_tags() -> None:
    found = parse(category=None, tags=[])
    assert (found.category, found.category_order, found.tags) == ("", 0, ())
    raw = guide()
    del raw["category"]
    assert parse_guide(raw, UUID(raw["id"])).category == ""


def test_tags_are_trimmed_and_deduplicated_ignoring_case() -> None:
    names = [" Подпись ", "подпись", "", "ПОДПИСЬ", "Журнал", "  "]
    found = parse(tags=[{"id": str(uuid4()), "name": name} for name in names])
    assert found.tags == ("Подпись", "Журнал")


def test_related_keep_source_ids_in_lower_case_without_repeats() -> None:
    other = str(uuid4())
    found = parse(related_guides=[{"id": other.upper()}, {"id": other}])
    assert found.related == (other,)


def test_draft_is_not_published() -> None:
    assert parse(status="DRAFT").published is False


def test_foreign_id_in_answer_is_contract_error() -> None:
    raw = guide()
    with pytest.raises(HelpContractError, match="вместо"):
        parse_guide(raw, uuid4())


def test_upper_case_id_matches_request() -> None:
    raw = guide()
    raw["id"] = raw["id"].upper()
    assert str(parse_guide(raw, UUID(raw["id"])).id) == raw["id"].lower()


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"status": None}, "status"),
        ({"status": "PUBLISHED"}, "status"),
        ({"title": "  "}, "title"),
        ({"title": "x" * 301}, "title"),
        ({"content": 5}, "content"),
        ({"content": "я" * (BODY_MAX // 2 + 1)}, "КиБ"),
        ({"category": "Журналы"}, "category"),
        ({"category": {"name": "Журналы", "order": "1"}}, "order"),
        ({"category": {"name": "Журналы", "order": True}}, "order"),
        ({"category": {"order": 1}}, "category.name"),
        ({"tags": None}, "tags"),
        ({"tags": [{"id": "x"}]}, r"tags\[0\].name"),
        ({"related_guides": [{"id": "не uuid"}]}, r"related_guides\[0\].id"),
        ({"id": "не uuid"}, "guide.id"),
    ],
)
def test_contract_errors_name_the_field(override: dict[str, Any], message: str) -> None:
    raw = guide()
    requested = UUID(raw["id"])
    with pytest.raises(HelpContractError, match=message):
        parse_guide(raw | override, requested)


def test_missing_status_is_contract_error_not_active() -> None:
    raw = guide()
    del raw["status"]
    with pytest.raises(HelpContractError, match="status"):
        parse_guide(raw, UUID(raw["id"]))


def test_body_limit_counts_utf8_bytes() -> None:
    assert parse(content="я" * (BODY_MAX // 2)).content  # ровно 64 КиБ в байтах


def test_empty_content_is_allowed() -> None:
    # В отличие от пакета, пустой текст статьи HELP не ошибка: HELP ведёт тексты сам,
    # а отказ оставил бы в консоли прежнюю версию (docs/help-sync.md, часть 4).
    assert parse(content="").content == ""
