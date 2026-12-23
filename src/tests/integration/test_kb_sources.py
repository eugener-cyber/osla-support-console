"""Источник базы знаний (#255): сотрудники видят статьи одного источника и не скрытые.

Статьи придуманы для тестов. Статьи справочного центра здесь создаются напрямую: их
загрузку по вебхуку проверяют тесты синхронизации.
"""

from __future__ import annotations

from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.utils import timezone

from support.kb import PackagesDisabled, import_pack, visible_articles
from support.kb_suggest import suggest
from support.models import AuditEntry, KbArticle, KbSource
from tests.integration.test_kb import article as package_file
from tests.integration.test_kb import pack
from tests.integration.test_portfolio import client_for
from tests.integration.test_portfolio_substitution import member

pytestmark = pytest.mark.django_db

NOW = timezone.now()
GUIDE_A = "0b9e2c51-6f8a-4d43-9a57-1d2f0c3e4a01"
GUIDE_B = "0b9e2c51-6f8a-4d43-9a57-1d2f0c3e4a02"
GUIDE_C = "0b9e2c51-6f8a-4d43-9a57-1d2f0c3e4a03"


def stored(article_id: str, title: str, **over: Any) -> KbArticle:
    fields: dict[str, Any] = {
        "id": article_id, "title": title, "type": "", "module": "", "path": "",
        "body": "Текст", "search_text": title.lower(), "imported_at": NOW,
    } | over  # fmt: skip
    return KbArticle.objects.create(**fields)


def guide(article_id: str, title: str, **over: Any) -> KbArticle:
    return stored(article_id, title, source=KbSource.HELP, number=None, **over)


@pytest.fixture
def both() -> None:
    stored("OSLA-KB-001", "Журнал работ", number=1, keywords=["журнал"])
    stored("OSLA-KB-002", "Скрытая из пакета", number=2, removed_at=NOW)
    guide(GUIDE_B, "Смета: экспорт", category="Сметы", category_order=2, tags=["экспорт"])
    guide(
        GUIDE_A,
        "Журнал: подпись",
        category="Журналы",
        category_order=1,
        tags=["подпись"],
        related=[GUIDE_B, GUIDE_C, "OSLA-KB-001", GUIDE_A],
    )
    guide(GUIDE_C, "Черновик в HELP", category="Журналы", category_order=1, removed_at=NOW)


def ids(response: Any) -> list[str]:
    assert response.status_code == 200, response.content
    return [row["id"] for row in response.json()]


@pytest.mark.usefixtures("both")
def test_packages_by_default_hide_help_and_removed() -> None:
    api = client_for(member())
    assert ids(api.get("/api/v1/kb/")) == ["OSLA-KB-001"]
    assert api.get(f"/api/v1/kb/{GUIDE_A}/").status_code == 404
    assert api.get("/api/v1/kb/OSLA-KB-002/").status_code == 404
    assert [a.id for a in suggest("Как вести журнал работ")] == ["OSLA-KB-001"]


@pytest.mark.usefixtures("both")
@override_settings(KB_SOURCE="help")
def test_help_source_shows_only_help_in_category_order() -> None:
    api = client_for(member())
    assert ids(api.get("/api/v1/kb/")) == [GUIDE_A, GUIDE_B]
    row = api.get("/api/v1/kb/").json()[0]
    assert row["category"] == "Журналы" and row["tags"] == ["подпись"]
    assert ids(api.get("/api/v1/kb/", {"query": "смета"})) == [GUIDE_B]
    assert api.get("/api/v1/kb/OSLA-KB-001/").status_code == 404
    assert api.get(f"/api/v1/kb/{GUIDE_C}/").status_code == 404


@pytest.mark.usefixtures("both")
@override_settings(KB_SOURCE="help")
def test_related_keep_stored_ids_and_show_only_visible() -> None:
    body = client_for(member()).get(f"/api/v1/kb/{GUIDE_A}/").json()
    # Скрытая, другой источник и сама статья не показываются, но в копии остаются.
    assert body["related"] == [{"id": GUIDE_B, "title": "Смета: экспорт"}]
    assert KbArticle.objects.get(id=GUIDE_A).related == [GUIDE_B, GUIDE_C, "OSLA-KB-001", GUIDE_A]
    KbArticle.objects.filter(id=GUIDE_C).update(removed_at=None)
    related = client_for(member()).get(f"/api/v1/kb/{GUIDE_A}/").json()["related"]
    assert [item["id"] for item in related] == [GUIDE_B, GUIDE_C]


@pytest.mark.usefixtures("both")
@override_settings(KB_SOURCE="help")
@pytest.mark.parametrize(
    "path",
    [GUIDE_A.upper(), GUIDE_A.replace("-", ""), f"{GUIDE_A}x", "OSLA-KB-001", "..%2Fsecret"],
)
def test_help_id_must_be_lowercase_uuid(path: str) -> None:
    assert client_for(member()).get(f"/api/v1/kb/{path}/").status_code == 404


@pytest.mark.usefixtures("both")
@override_settings(KB_SOURCE="help")
def test_suggestions_use_help_tags_and_category() -> None:
    # Теги ×2 важнее категории ×1; скрытые и статьи пакета не предлагаются.
    assert [a.id for a in suggest("Нужна подпись в журналах")] == [GUIDE_A]
    assert [a.id for a in suggest("Сметы")] == [GUIDE_B]
    assert [a.id for a in suggest("Черновик")] == []


@override_settings(KB_SOURCE="help")
def test_help_source_refuses_packages_without_journal(tmp_path: Any) -> None:
    data = pack({"OSLA-KB-001.md": package_file(1)})
    before = AuditEntry.objects.count()
    with pytest.raises(PackagesDisabled):
        import_pack(data, NOW)
    archive = tmp_path / "pack.zip"
    archive.write_bytes(data)
    with pytest.raises(CommandError, match="KB_SOURCE=help"):
        call_command("import_kb", str(archive))
    assert not KbArticle.objects.exists() and AuditEntry.objects.count() == before


def test_existing_articles_are_packages_and_numbers_stay_unique() -> None:
    import_pack(pack({"OSLA-KB-001.md": package_file(1)}), NOW)
    assert KbArticle.objects.get().source == KbSource.PACKAGE
    guide(GUIDE_A, "Первая")
    guide(GUIDE_B, "Вторая")  # у статей HELP номера нет: пустые номера не конфликтуют
    assert list(visible_articles().values_list("id", flat=True)) == ["OSLA-KB-001"]


@override_settings(KB_SOURCE="help")
def test_equal_suggestion_weight_goes_in_help_order() -> None:
    # У статей HELP номера нет: при равном весе — порядок категорий, затем заголовок.
    guide(GUIDE_C, "Подпись: шаг два", category="Б", category_order=2)
    guide(GUIDE_B, "Подпись: шаг один", category="Б", category_order=2)
    guide(GUIDE_A, "Подпись: начало", category="А", category_order=1)
    assert [a.id for a in suggest("подпись")] == [GUIDE_A, GUIDE_C, GUIDE_B]
