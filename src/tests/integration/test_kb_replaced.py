"""Статья-дубль «заменена статьёй N» (#290, ADR-0017). Статьи придуманы для тестов."""

from __future__ import annotations

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from support.kb import KbError, import_pack, parse_article, visible_articles
from support.kb_suggest import suggest
from support.models import AuditAction, AuditEntry, KbArticle, KbSource
from tests.integration.test_kb import article, pack
from tests.integration.test_portfolio import client_for
from tests.integration.test_portfolio_substitution import member

pytestmark = pytest.mark.django_db

NOW = timezone.now()


def dup(number: int, main: int, **over: object) -> str:
    return article(number, replaced_by=f"OSLA-KB-{main:03d}", **over)


def load(files: dict[str, str]) -> None:
    import_pack(pack(files), NOW)


def visible() -> list[str]:
    return list(visible_articles().values_list("id", flat=True))


# --- разбор ---------------------------------------------------------------------------------


def test_field_is_parsed_and_optional() -> None:
    assert parse_article("OSLA-KB-043.md", dup(43, 41))["replaced_by"] == "OSLA-KB-041"
    assert parse_article("OSLA-KB-041.md", article(41))["replaced_by"] == ""
    assert parse_article("OSLA-KB-041.md", article(41, replaced_by=None))["replaced_by"] == ""


@pytest.mark.parametrize(
    ("value", "reason"),
    [("OSLA-KB-043", "сама себя"), ("KB-41", "не по шаблону"), (41, "не по шаблону")],
)
def test_bad_field_is_refused(value: object, reason: str) -> None:
    with pytest.raises(KbError, match=reason):
        parse_article("OSLA-KB-043.md", article(43, replaced_by=value))


def test_constraint_forbids_self_replacement() -> None:
    load({"OSLA-KB-041.md": article(41)})
    with pytest.raises(IntegrityError), transaction.atomic():
        KbArticle.objects.filter(id="OSLA-KB-041").update(replaced_by="OSLA-KB-041")


# --- проверки пакета --------------------------------------------------------------------------


def test_main_must_exist_in_pack_or_database() -> None:
    with pytest.raises(KbError, match="OSLA-KB-043.md: replaced_by: нет статьи OSLA-KB-041"):
        load({"OSLA-KB-043.md": dup(43, 41)})
    assert not KbArticle.objects.exists()
    load({"OSLA-KB-041.md": article(41)})
    load({"OSLA-KB-043.md": dup(43, 41)})  # основная уже в базе
    assert visible() == ["OSLA-KB-041"]


def test_chain_inside_pack_is_refused() -> None:
    files = {
        "OSLA-KB-040.md": article(40),
        "OSLA-KB-041.md": dup(41, 40),
        "OSLA-KB-043.md": dup(43, 41),
    }
    with pytest.raises(KbError, match="сначала переназначьте OSLA-KB-043"):
        load(files)
    assert not KbArticle.objects.exists()


def test_chain_through_database_is_refused() -> None:
    # Пример ревью: 043→041 в базе, частичный пакет делает 041→040.
    load({"OSLA-KB-040.md": article(40), "OSLA-KB-041.md": article(41)})
    load({"OSLA-KB-043.md": dup(43, 41)})
    with pytest.raises(KbError, match="OSLA-KB-041.md: на OSLA-KB-041 ссылается заменённая"):
        load({"OSLA-KB-041.md": dup(41, 40)})
    assert KbArticle.objects.get(id="OSLA-KB-041").replaced_by == ""


def test_main_without_field_in_pack_keeps_database_duplicates() -> None:
    load({"OSLA-KB-041.md": article(41), "OSLA-KB-043.md": dup(43, 41)})
    load({"OSLA-KB-041.md": article(41, title="Новый заголовок")})
    assert visible() == ["OSLA-KB-041"]
    assert KbArticle.objects.get(id="OSLA-KB-043").replaced_by == "OSLA-KB-041"


def test_help_articles_are_not_part_of_the_map() -> None:
    KbArticle.objects.create(
        id="0b5e7c1e-0000-4000-8000-000000000001", source=KbSource.HELP, title="HELP",
        type="Инструкция", module="M", path="P", body="Текст", search_text="help",
        imported_at=NOW, removed_at=NOW,
    )  # fmt: skip
    load({"OSLA-KB-041.md": article(41), "OSLA-KB-043.md": dup(43, 41)})
    help_article = KbArticle.objects.get(source=KbSource.HELP)
    assert help_article.removed_at == NOW and help_article.replaced_by == ""


# --- загрузка ---------------------------------------------------------------------------------


def test_duplicate_is_hidden_everywhere_and_comes_back() -> None:
    load({
        "OSLA-KB-041.md": article(41, title="Контакты", keywords=["Контакты"]),
        "OSLA-KB-043.md": dup(43, 41, title="Контакты дубль", keywords=["Контакты"]),
    })  # fmt: skip
    hidden = KbArticle.objects.get(id="OSLA-KB-043")
    assert hidden.removed_at == NOW and hidden.replaced_by == "OSLA-KB-041"
    assert visible() == ["OSLA-KB-041"]
    assert [a.id for a in suggest("контакты")] == ["OSLA-KB-041"]
    api = client_for(member())
    assert [row["id"] for row in api.get("/api/v1/kb/", {"query": "контакты"}).json()] == [
        "OSLA-KB-041"
    ]
    load({"OSLA-KB-043.md": article(43)})  # поле снято — статья снова видна
    assert visible() == ["OSLA-KB-041", "OSLA-KB-043"]
    assert KbArticle.objects.get(id="OSLA-KB-043").removed_at is None


def test_result_and_journal_count_replaced() -> None:
    result = import_pack(pack({"OSLA-KB-041.md": article(41), "OSLA-KB-043.md": dup(43, 41)}), NOW)
    assert (result.total, result.replaced) == (2, 1)
    entry = AuditEntry.objects.filter(action=AuditAction.KB_IMPORTED).latest("seq")
    assert entry.details["replaced"] == 1 and entry.details["total"] == 2
    # Частичный пакет без дубля: заменённых в базе по-прежнему одна.
    assert import_pack(pack({"OSLA-KB-041.md": article(41)}), NOW).replaced == 1


# --- API --------------------------------------------------------------------------------------


def test_duplicate_address_opens_main_with_replaced_from() -> None:
    load({"OSLA-KB-041.md": article(41), "OSLA-KB-043.md": dup(43, 41)})
    api = client_for(member())
    body = api.get("/api/v1/kb/OSLA-KB-043/").json()
    assert body["id"] == "OSLA-KB-041" and body["replacedFrom"] == "OSLA-KB-043"
    assert api.get("/api/v1/kb/OSLA-KB-041/").json()["replacedFrom"] is None


def test_duplicate_address_404_when_main_hidden() -> None:
    load({"OSLA-KB-041.md": article(41), "OSLA-KB-043.md": dup(43, 41)})
    KbArticle.objects.filter(id="OSLA-KB-041").update(removed_at=NOW)
    api = client_for(member())
    assert api.get("/api/v1/kb/OSLA-KB-043/").status_code == 404
    assert api.get("/api/v1/kb/OSLA-KB-099/").status_code == 404


def test_related_point_to_main_without_repeats() -> None:
    load({
        "OSLA-KB-040.md": article(40, related=["OSLA-KB-043", "OSLA-KB-041", "OSLA-KB-045"]),
        "OSLA-KB-041.md": article(41, title="Основная", related=["OSLA-KB-043"]),
        "OSLA-KB-043.md": dup(43, 41),
        "OSLA-KB-045.md": dup(45, 40),
    })  # fmt: skip
    api = client_for(member())
    assert api.get("/api/v1/kb/OSLA-KB-040/").json()["related"] == [
        {"id": "OSLA-KB-041", "title": "Основная"}
    ]
    # Дубль основной ведёт на неё саму — такой связи нет.
    assert api.get("/api/v1/kb/OSLA-KB-041/").json()["related"] == []


def test_schema_has_nullable_replaced_from() -> None:
    schema = client_for(member()).get("/api/v1/schema/?format=json").json()
    field = schema["components"]["schemas"]["KbArticle"]["properties"]["replacedFrom"]
    assert field["nullable"] is True and field["type"] == "string"
