"""База знаний (#188, ADR-0017): разбор пакета, загрузка и API. Статьи придуманы для тестов."""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone
from rest_framework.test import APIClient

from support import kb
from support.audit import acting_as
from support.kb import KbError, import_pack, parse_article, read_pack
from support.models import AuditAction, AuditEntry, KbArticle
from support.services.visibility import StaffRole
from tests.integration.test_portfolio import client_for
from tests.integration.test_portfolio_substitution import member

pytestmark = pytest.mark.django_db

NOW = timezone.now()


def article(number: int, **over: Any) -> str:
    meta: dict[str, Any] = {
        "id": f"OSLA-KB-{number:03d}", "title": f"Как вести журнал работ {number}",
        "source_title": "лишнее поле", "alias": "journal", "type": "Инструкция",
        "module": "Производство", "section": None, "tab": None,
        "path": "Производство › Журнал", "roles": ["Прораб"], "processes": [],
        "tags": [], "keywords": ["Журнал работ"], "questions": ["Где мой журнал?"],
        "related": [], "review_flags": [],
    } | over  # fmt: skip
    body = over.pop("_body", "# Журнал\n\n1. Откройте раздел\n2. Нажмите «Создать»")
    head = "\n".join(
        f"{key}: {value if key == 'id' else json.dumps(value, ensure_ascii=False)}"
        for key, value in meta.items()
        if key != "_body"
    )
    return f"---\n{head}\n---\n\n{body}\n"


def pack(files: Mapping[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def two() -> dict[str, str | bytes]:
    return {
        "OSLA-KB-001.md": article(1, related=["OSLA-KB-002", "OSLA-KB-001", "OSLA-KB-099"]),
        "OSLA-KB-002.md": article(
            2, title="Ёлочная смета", module="Управление", review_flags=["Дубль"]
        ),
    }


# --- разбор файла -------------------------------------------------------------------


def test_unknown_fields_and_nulls_are_ignored() -> None:
    parsed = parse_article("OSLA-KB-001.md", article(1))
    assert parsed["id"] == "OSLA-KB-001" and parsed["number"] == 1
    assert "alias" not in parsed and "section" not in parsed
    assert (
        parsed["search_text"]
        == "как вести журнал работ 1 производство › журнал журнал работ где мой журнал?"
    )


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("нет заголовка", "нет заголовка"),
        ("---\nid: OSLA-KB-001\n---\n", "нет поля title"),
        (article(1).replace('"Инструкция"', "Инструкция"), "type: значение не JSON"),
        (article(1, title=""), "title: нужна непустая строка"),
        (article(1, roles="Прораб"), "roles: нужен список строк"),
        (article(1, related=["что-то"]), "related: номера не по шаблону"),
        (article(2), "id не совпадает"),
        (article(1, _body=""), "пустой текст"),
        (article(1, _body="текст <script>alert(1)</script>"), "разметка HTML"),
        ("---\nid: OSLA-KB-001\nстрока\n---\nтекст", "строка заголовка без"),
        ('---\ntitle: "x"\n---\nтекст', "нет поля id"),
    ],
)
def test_bad_article_is_named(text: str, reason: str) -> None:
    with pytest.raises(KbError, match=reason):
        parse_article("OSLA-KB-001.md", text)


def test_file_name_must_match_pattern() -> None:
    with pytest.raises(KbError, match="имя файла не по шаблону"):
        parse_article("статья.md", article(1))
    with pytest.raises(KbError, match="имя файла не по шаблону"):
        parse_article("OSLA-KB-001.md\n", article(1))


def test_repeated_header_key_is_refused() -> None:
    text = article(1).replace("\ntype: ", '\ntype: "Обзор"\ntype: ', 1)
    with pytest.raises(KbError, match="поле type повторяется"):
        parse_article("OSLA-KB-001.md", text)


def test_same_number_in_two_files_is_a_pack_error() -> None:
    files = {"OSLA-KB-001.md": article(1), "OSLA-KB-0001.md": article(1, id="OSLA-KB-0001")}
    with pytest.raises(KbError, match="номер 1 уже есть у OSLA-KB-001"):
        read_pack(pack(files))


# --- архив --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("folder/OSLA-KB-001.md", "лишняя запись"),
        ("../OSLA-KB-001.md", "лишняя запись"),
        ("OSLA-KB-1.md", "лишняя запись"),
        ("readme.txt", "лишняя запись"),
        ("OSLA-KB-001.md/", "лишняя запись"),
    ],
)
def test_only_article_files_in_root(name: str, reason: str) -> None:
    with pytest.raises(KbError, match=reason):
        read_pack(pack({name: article(1)}))


def test_symlink_encrypted_duplicate_and_encoding() -> None:
    link = zipfile.ZipInfo("OSLA-KB-001.md")
    link.external_attr = (0o120777) << 16
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(link, "/etc/passwd")
    with pytest.raises(KbError, match="ссылка"):
        read_pack(buffer.getvalue())

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive, pytest.warns(UserWarning):
        archive.writestr("OSLA-KB-001.md", article(1))
        archive.writestr("OSLA-KB-001.md", article(1))
    with pytest.raises(KbError, match="повтор имени"):
        read_pack(buffer.getvalue())

    with pytest.raises(KbError, match="не UTF-8"):
        read_pack(pack({"OSLA-KB-001.md": article(1).encode("cp1251")}))


def test_encrypted_entry_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    infolist = zipfile.ZipFile.infolist

    def encrypted(self: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
        infos = infolist(self)
        for info in infos:
            info.flag_bits |= 0x1
        return infos

    monkeypatch.setattr(zipfile.ZipFile, "infolist", encrypted)
    with pytest.raises(KbError, match="зашифрованная"):
        read_pack(pack(two()))


def test_limits_by_bytes_actually_read(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(KbError, match="не zip"):
        read_pack(b"not a zip")
    with pytest.raises(KbError, match="нет статей"):
        read_pack(pack({}))
    monkeypatch.setattr(kb, "ARCHIVE_MAX", 10)
    with pytest.raises(KbError, match="больше"):
        read_pack(pack(two()))
    monkeypatch.undo()

    # Объём файла — по прочитанным байтам, заголовок zip не используется.
    monkeypatch.setattr(kb, "FILE_MAX", 100)
    with pytest.raises(KbError, match="файл больше"):
        read_pack(pack({"OSLA-KB-001.md": article(1)}))
    monkeypatch.undo()
    # Заголовок врёт о размере — zip не сходится с контрольной суммой: ошибка пакета.
    data = bytearray(pack({"OSLA-KB-001.md": article(1)}))
    # Размер распакованного в центральном каталоге: смещение 24 от начала записи, имя — с 46.
    position = data.rindex(b"OSLA-KB-001.md") - 46 + 24
    data[position : position + 4] = (10).to_bytes(4, "little")
    with pytest.raises(KbError, match="запись повреждена"):
        read_pack(bytes(data))

    monkeypatch.setattr(kb, "UNPACKED_MAX", len(article(1).encode()) + 10)
    with pytest.raises(KbError, match="распакованный больше"):
        read_pack(pack(two()))
    monkeypatch.setattr(kb, "FILES_MAX", 1)
    with pytest.raises(KbError, match="больше 1 файлов"):
        read_pack(pack(two()))


# --- загрузка -----------------------------------------------------------------------


def test_import_adds_then_updates_and_journals() -> None:
    first = import_pack(pack(two()), NOW)
    assert (first.added, first.updated, first.total) == (2, 0, 2)
    changed = two() | {"OSLA-KB-003.md": article(3)}
    changed["OSLA-KB-001.md"] = article(1, title="Новый заголовок")
    second = import_pack(pack(changed), NOW)
    assert (second.added, second.updated, second.total) == (1, 2, 3)
    assert KbArticle.objects.get(id="OSLA-KB-001").title == "Новый заголовок"
    entries = AuditEntry.objects.filter(action=AuditAction.KB_IMPORTED).order_by("seq")
    assert [e.details for e in entries] == [
        {"added": 2, "updated": 0, "total": 2, "images": 0, "replaced": 0},
        {"added": 1, "updated": 2, "total": 3, "images": 0, "replaced": 0},
    ]
    assert entries[0].actor_id is None


def test_error_in_last_file_loads_nothing() -> None:
    files = two() | {"OSLA-KB-003.md": article(3, roles="не список")}
    with pytest.raises(KbError, match="OSLA-KB-003.md"):
        import_pack(pack(files), NOW)
    assert not KbArticle.objects.exists()
    assert not AuditEntry.objects.filter(action=AuditAction.KB_IMPORTED).exists()


def test_number_taken_in_database_loads_nothing() -> None:
    import_pack(pack({"OSLA-KB-001.md": article(1)}), NOW)
    with pytest.raises(KbError, match="OSLA-KB-0001.md: номер 1 уже есть у OSLA-KB-001"):
        import_pack(
            pack({"OSLA-KB-002.md": article(2), "OSLA-KB-0001.md": article(1, id="OSLA-KB-0001")}),
            NOW,
        )
    assert list(KbArticle.objects.values_list("id", flat=True)) == ["OSLA-KB-001"]
    assert AuditEntry.objects.filter(action=AuditAction.KB_IMPORTED).count() == 1


def test_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    archive = tmp_path / "kb.zip"
    archive.write_bytes(pack(two()))
    call_command("import_kb", str(archive))
    assert "Добавлено 2, обновлено 0, всего статей 2" in capsys.readouterr().out
    with pytest.raises(CommandError, match="Нет файла"):
        call_command("import_kb", str(tmp_path / "нет.zip"))
    archive.write_bytes(b"x")
    with pytest.raises(CommandError, match="Пакет не загружен: архив: не zip"):
        call_command("import_kb", str(archive))


def test_command_refuses_big_archive_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from support.management.commands import import_kb

    monkeypatch.setattr(import_kb, "ARCHIVE_MAX", 1)
    archive = tmp_path / "kb.zip"
    archive.write_bytes(pack(two()))
    with pytest.raises(CommandError, match="Архив больше"):
        call_command("import_kb", str(archive))


# --- API ----------------------------------------------------------------------------


@pytest.fixture
def loaded() -> None:
    files = two() | {"OSLA-KB-1000.md": article(1000, title="Пятизначный номер")}
    import_pack(pack(files), NOW)


def ids(response: Any) -> list[str]:
    assert response.status_code == 200, response.content
    return [row["id"] for row in response.json()]


@pytest.mark.usefixtures("loaded")
def test_list_sorted_by_number_search_and_module() -> None:
    api = client_for(member())
    assert ids(api.get("/api/v1/kb/")) == ["OSLA-KB-001", "OSLA-KB-002", "OSLA-KB-1000"]
    row = api.get("/api/v1/kb/").json()[1]
    assert row == {
        "id": "OSLA-KB-002", "title": "Ёлочная смета", "type": "Инструкция",
        "module": "Управление", "path": "Производство › Журнал", "category": "", "tags": [],
        "flagged": True,
    }  # fmt: skip
    assert ids(api.get("/api/v1/kb/", {"query": "  ЕЛОЧНАЯ "})) == ["OSLA-KB-002"]
    assert ids(api.get("/api/v1/kb/", {"query": "где МОЙ"})) == [
        "OSLA-KB-001", "OSLA-KB-002", "OSLA-KB-1000",
    ]  # fmt: skip
    assert ids(api.get("/api/v1/kb/", {"query": "x" * 201})) == []
    assert ids(api.get("/api/v1/kb/", {"module": "Управление"})) == ["OSLA-KB-002"]


@pytest.mark.usefixtures("loaded")
def test_article_with_related_without_self_and_missing() -> None:
    body = client_for(member(StaffRole.AUDITOR)).get("/api/v1/kb/OSLA-KB-001/").json()
    assert body["related"] == [{"id": "OSLA-KB-002", "title": "Ёлочная смета"}]
    assert body["reviewFlags"] == [] and body["flagged"] is False
    assert body["body"].startswith("# Журнал")
    assert body["questions"] == ["Где мой журнал?"] and body["roles"] == ["Прораб"]


@pytest.mark.usefixtures("loaded")
@pytest.mark.parametrize(
    "path", ["OSLA-KB-777", "OSLA-KB-1", "osla-kb-001", "..%2Fsecret", "OSLA-KB-001%0A"]
)
def test_unknown_or_malformed_id_is_404(path: str) -> None:
    assert client_for(member()).get(f"/api/v1/kb/{path}/").status_code == 404


@pytest.mark.usefixtures("loaded")
def test_reading_is_not_journaled_and_needs_active_staff() -> None:
    reader = member()
    before = AuditEntry.objects.count()
    client_for(reader).get("/api/v1/kb/")
    client_for(reader).get("/api/v1/kb/OSLA-KB-001/")
    assert AuditEntry.objects.count() == before
    reader.is_blocked, reader.blocked_at = True, NOW
    with acting_as(reader):
        reader.save()
    assert client_for(reader).get("/api/v1/kb/").status_code == 403
    assert APIClient().get("/api/v1/kb/OSLA-KB-001/").status_code in (401, 403)
