"""Порядок разделов из ``sections.json`` пакета (#298, ADR-0017). Статьи придуманы для тестов."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from django.core.management import call_command
from django.utils import timezone

from support.kb import KbError, import_pack, read_pack, visible_articles
from support.kb_suggest import suggest
from support.models import AuditAction, AuditEntry, KbArticle, KbSource
from tests.integration.test_kb import article, pack
from tests.integration.test_portfolio import client_for
from tests.integration.test_portfolio_substitution import member

pytestmark = pytest.mark.django_db

NOW = timezone.now()
START = "Начало работы"


def art(number: int, module: str, **over: object) -> str:
    return article(number, module=module, **over)


def files(*items: tuple[int, str], sections: object = None) -> dict[str, str | bytes]:
    result: dict[str, str | bytes] = {
        f"OSLA-KB-{number:03d}.md": art(number, module) for number, module in items
    }
    if sections is not None:
        result["sections.json"] = json.dumps(sections, ensure_ascii=False)
    return result


def load(content: dict[str, str | bytes]) -> None:
    import_pack(pack(content), NOW)


def order() -> list[int]:
    return [a.number for a in visible_articles() if a.number is not None]


def places() -> dict[str, int]:
    return dict(KbArticle.objects.values_list("module", "module_order").distinct())


BASE = ((1, "Управление"), (2, "Управление"), (5, "Производство"), (230, START))


# --- разбор -----------------------------------------------------------------------------------


def test_sections_file_is_read_and_not_an_article() -> None:
    parsed = read_pack(pack(files(*BASE, sections=[f"  {START} ", "Управление"])))
    assert parsed.sections == [START, "Управление"]
    assert len(parsed.articles) == 4


def test_pack_without_sections_file() -> None:
    assert read_pack(pack(files(*BASE))).sections is None


def test_sections_only_in_root() -> None:
    content = files(*BASE)
    content["dir/sections.json"] = json.dumps([START])
    with pytest.raises(KbError, match="dir/sections.json: лишняя запись"):
        read_pack(pack(content))


def test_sections_alone_is_not_a_pack() -> None:
    with pytest.raises(KbError, match="нет статей"):
        read_pack(pack({"sections.json": json.dumps([START])}))


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("[", "не JSON"),
        (json.dumps({"a": 1}), "непустой массив"),
        ("[]", "непустой массив"),
        (json.dumps([START, 1]), "непустая строка"),
        (json.dumps([" "]), "непустая строка"),
        (json.dumps(["я" * 101]), "до 100 символов"),
        (json.dumps([START, f"{START} "], ensure_ascii=False), "повторяется"),
        (json.dumps([f"Раздел {i}" for i in range(101)]), "больше 100 разделов"),
    ],
)
def test_bad_sections_are_refused(raw: str, reason: str) -> None:
    content = files(*BASE)
    content["sections.json"] = raw
    with pytest.raises(KbError, match=f"sections.json: .*{reason}"):
        read_pack(pack(content))
    with pytest.raises(KbError):
        load(content)
    assert not KbArticle.objects.exists()


# --- загрузка ---------------------------------------------------------------------------------


def test_without_any_sections_order_is_by_number() -> None:
    load(files(*BASE))
    assert order() == [1, 2, 5, 230]
    assert set(places().values()) == {0}


def test_sections_put_start_first() -> None:
    load(files(*BASE, sections=[START, "Управление", "Производство"]))
    assert order() == [230, 1, 2, 5]
    assert places() == {START: 1, "Управление": 2, "Производство": 3}


def test_order_applies_to_articles_outside_the_pack() -> None:
    load(files(*BASE))
    load(files((231, START), sections=[START, "Производство", "Управление"]))
    assert order() == [230, 231, 5, 1, 2]


def test_unlisted_modules_follow_each_with_own_place() -> None:
    # Закупки (номер 3) появились раньше Задач (номер 4): у каждого своё место, статьи не смешаны.
    load(files(*BASE, (4, "Задачи"), (3, "Закупки"), (6, "Задачи"), sections=[START]))
    assert order() == [230, 1, 2, 3, 4, 6, 5]
    assert places() == {START: 1, "Управление": 2, "Закупки": 3, "Задачи": 4, "Производство": 5}


def test_partial_pack_keeps_order() -> None:
    load(files(*BASE, sections=[START, "Производство", "Управление"]))
    load(files((3, "Управление")))
    assert order() == [230, 5, 1, 2, 3]


def test_new_modules_without_file_go_last_each_own_place() -> None:
    load(files(*BASE, sections=[START, "Управление", "Производство"]))
    load(files((9, "Задачи"), (7, "Закупки"), (8, "Задачи")))
    assert order() == [230, 1, 2, 5, 7, 8, 9]
    assert places()["Закупки"] == 4 and places()["Задачи"] == 5


def test_module_change_in_partial_pack_takes_the_new_place() -> None:
    load(files(*BASE, sections=[START, "Управление", "Производство"]))
    load(files((5, START)))
    assert order() == [5, 230, 1, 2]


def test_typo_in_sections_is_reported_not_refused() -> None:
    load(files(*BASE, sections=["Начало Работы", START]))
    entry = AuditEntry.objects.filter(action=AuditAction.KB_IMPORTED).latest("seq")
    assert entry.details["sections"] == 2
    assert entry.details["missing_sections"] == ["Начало Работы"]
    assert order() == [230, 1, 2, 5]


def test_audit_without_file_has_no_sections_keys() -> None:
    load(files(*BASE))
    entry = AuditEntry.objects.filter(action=AuditAction.KB_IMPORTED).latest("seq")
    assert "sections" not in entry.details


def test_help_articles_are_not_touched() -> None:
    KbArticle.objects.create(
        id="00000000-0000-4000-8000-000000000001",
        source=KbSource.HELP,
        title="Справка",
        type="Статья",
        module="",
        path="",
        body="Текст",
        search_text="справка",
        imported_at=NOW,
    )
    load(files(*BASE, sections=[START]))
    assert KbArticle.objects.get(source=KbSource.HELP).module_order == 0


def test_command_prints_sections_and_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    archive = tmp_path / "kb.zip"
    archive.write_bytes(pack(files(*BASE, sections=[START, "Склад"])))
    call_command("import_kb", str(archive))
    out = capsys.readouterr()
    assert "порядок разделов: 2" in out.out
    assert "в sections.json есть разделы без статей: Склад" in out.err
    archive.write_bytes(pack(files(*BASE)))
    call_command("import_kb", str(archive))
    out = capsys.readouterr()
    assert "порядок разделов" not in out.out and not out.err


# --- выдача -----------------------------------------------------------------------------------


def test_api_list_goes_by_section_then_number() -> None:
    load(files(*BASE, sections=[START, "Управление"]))
    rows = client_for(member()).get("/api/v1/kb/").json()
    assert [row["id"] for row in rows] == [
        "OSLA-KB-230",
        "OSLA-KB-001",
        "OSLA-KB-002",
        "OSLA-KB-005",
    ]


def test_suggest_equal_weight_goes_by_section_then_number() -> None:
    # Влияние на подсказки (S4): при равном весе раньше та, чей раздел раньше в списке.
    load(
        {
            "OSLA-KB-003.md": art(3, "Управление", title="Отправка файла"),
            "OSLA-KB-230.md": art(230, START, title="Печать файла"),
            "sections.json": json.dumps([START], ensure_ascii=False),
        }
    )
    assert [a.number for a in suggest("файл")] == [230, 3]
