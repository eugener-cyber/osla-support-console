"""Снимки экранов в пакете базы знаний (#263). Картинки — сгенерированные заголовки в байты."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from support import kb_images
from support.api.kb import AnyAccept
from support.kb import KbError, import_pack, read_pack
from support.kb_images import IMAGE_LINE, ImageError, image_refs, read_image
from support.models import AuditAction, AuditEntry, KbArticle, KbImage
from tests.integration.test_kb import NOW, article, pack
from tests.integration.test_portfolio import client_for
from tests.integration.test_portfolio_substitution import member

pytestmark = pytest.mark.django_db

# Общий набор с ArticleBody.test.tsx: строки, которые считаются снимком, и которые нет.
IMAGE_LINES_OK = ["![](img/a.png)", "![Окно](img/x_05-b.jpeg)", f"![{'😀' * 300}](img/a.png)"]
IMAGE_LINES_TEXT = [
    "![](https://e/a.png)", "![](img/../a.png)", "![](img/A.png)", "![](img/sub/a.png)",
    " ![](img/a.png)", "![](img/a.png) текст", "![](img/a.gif)", f"![{'😀' * 301}](img/a.png)",
]  # fmt: skip


def png(width: int = 2, height: int = 1, tail: bytes = b"") -> bytes:
    ihdr = (13).to_bytes(4) + b"IHDR" + width.to_bytes(4) + height.to_bytes(4) + b"\x08\x02\0\0\0"
    return kb_images.PNG + ihdr + b"\0\0\0\0" + tail


def jpeg(width: int = 3, height: int = 2) -> bytes:
    app0 = b"\xff\xe0" + (16).to_bytes(2) + b"JFIF\0" + b"\0" * 9
    sof = (
        b"\xff\xc0"
        + (17).to_bytes(2)
        + b"\x08"
        + height.to_bytes(2)
        + width.to_bytes(2)
        + b"\0" * 10
    )
    return kb_images.JPEG[:2] + app0 + sof + b"\xff\xda"


def with_image(body_line: str = "![Окно входа](img/01_auth.png)") -> str:
    return article(1, _body=f"# Вход\n\n1. Откройте страницу\n\n{body_line}\n\n2. Войдите")


# --- шаблон строки ------------------------------------------------------------------


@pytest.mark.parametrize("line", IMAGE_LINES_OK)
def test_image_line_matches(line: str) -> None:
    assert IMAGE_LINE.fullmatch(line)


@pytest.mark.parametrize("line", IMAGE_LINES_TEXT)
def test_other_lines_are_text(line: str) -> None:
    assert IMAGE_LINE.fullmatch(line) is None
    assert image_refs(f"текст\n{line}\n") == []


def test_refs_once_and_crlf() -> None:
    assert image_refs("![](img/a.png)\r\nтекст\r\n![x](img/a.png)\n![](img/b.jpg)") == [
        "img/a.png", "img/b.jpg",
    ]  # fmt: skip


# --- файл снимка --------------------------------------------------------------------


def test_types_and_sizes() -> None:
    assert read_image("img/a.png", png()).content_type == "image/png"
    assert read_image("img/a.jpg", jpeg()).content_type == "image/jpeg"
    # Заполняющие байты и маркер без длины перед кадром.
    padded = jpeg()[:2] + b"\xff\xff\xd0" + jpeg()[2:]
    assert read_image("img/a.jpeg", padded).content_type == "image/jpeg"


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [
        ("img/a.png", b"GIF89a....", "не PNG и не JPEG"),
        ("img/a.jpg", png(), "расширение не совпадает"),
        ("img/a.png", jpeg(), "расширение не совпадает"),
        ("img/a.png", png()[:20], "не читаются размеры"),
        ("img/a.jpg", jpeg()[:26], "не читаются размеры"),
        ("img/a.jpg", kb_images.JPEG[:2] + b"\xff\xda", "не читаются размеры"),
        ("img/a.jpg", kb_images.JPEG[:2] + b"\xff\xc4" + (2).to_bytes(2) + b"\xff\xda", "размеры"),
        (
            "img/a.jpg",
            kb_images.JPEG[:2] + b"\xff\xe0\x00\x02" + b"\x00" * 4,
            "не читаются размеры",
        ),
        ("img/a.jpg", kb_images.JPEG[:2] + b"\xff\xda\x00\x08", "не читаются размеры"),
        ("img/a.jpg", kb_images.JPEG[:2] + b"\xff\xe0\x00\x01", "не читаются размеры"),
        ("img/a.png", png(8001, 1), "сторона до 8000"),
        ("img/a.png", png(8000, 5001), "всего до 40 Мп"),
        ("img/a.png", png(0, 1), "размеры 0×1"),
    ],
)
def test_bad_image(name: str, content: bytes, reason: str) -> None:
    with pytest.raises(ImageError, match=reason):
        read_image(name, content)


# --- пакет --------------------------------------------------------------------------


def test_pack_with_image_and_directory_entry() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("OSLA-KB-001.md", with_image())
        archive.writestr(zipfile.ZipInfo("img/"), b"")
        archive.writestr("img/01_auth.png", png())
    parsed = read_pack(buffer.getvalue())
    assert [image.name for image in parsed.images] == ["img/01_auth.png"]


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        ({"OSLA-KB-001.md": with_image()}, "OSLA-KB-001.md: нет снимка img/01_auth.png"),
        (
            {"OSLA-KB-001.md": article(1), "img/01_auth.png": png()},
            "img/01_auth.png: снимок не упомянут",
        ),
        (
            # Упоминание только целой строкой: ссылка внутри текста не считается.
            {"OSLA-KB-001.md": with_image("см. ![](img/01_auth.png)"), "img/01_auth.png": png()},
            "снимок не упомянут",
        ),
        ({"OSLA-KB-001.md": with_image(), "img/01_auth.png": b"x"}, "не PNG и не JPEG"),
        ({"OSLA-KB-001.md": article(1), "img/A.png": png()}, "лишняя запись"),
        ({"OSLA-KB-001.md": article(1), "img/sub/a.png": png()}, "лишняя запись"),
        ({"OSLA-KB-001.md": article(1), "pic/a.png": png()}, "лишняя запись"),
        ({"img/01_auth.png": png()}, "нет статей"),
    ],
)
def test_bad_pack(files: dict[str, str | bytes], reason: str) -> None:
    with pytest.raises(KbError, match=reason):
        read_pack(pack(files))


def test_other_directory_entry_is_refused() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("OSLA-KB-001.md", article(1))
        archive.writestr(zipfile.ZipInfo("docs/"), b"")
    with pytest.raises(KbError, match="docs/: лишняя запись"):
        read_pack(buffer.getvalue())


def test_image_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("support.kb.IMAGE_MAX", 40)
    with pytest.raises(KbError, match="img/01_auth.png: файл больше 0 КБ"):
        read_pack(pack({"OSLA-KB-001.md": with_image(), "img/01_auth.png": png(tail=b"x" * 40)}))
    monkeypatch.setattr("support.kb.IMAGE_MAX", 2 * 1024 * 1024)
    monkeypatch.setattr("support.kb.IMAGES_MAX", 1)
    files: dict[str, str | bytes] = {
        "OSLA-KB-001.md": with_image("![](img/a.png)\n\n![](img/b.png)"),
        "img/a.png": png(), "img/b.png": png(),
    }  # fmt: skip
    with pytest.raises(KbError, match="больше 1 снимков"):
        read_pack(pack(files))


# --- загрузка -----------------------------------------------------------------------


def test_import_stores_and_updates_images() -> None:
    first = import_pack(pack({"OSLA-KB-001.md": with_image(), "img/01_auth.png": png()}), NOW)
    assert first.images == 1
    image = KbImage.objects.get()
    assert (image.content_type, image.size, bytes(image.content)) == ("image/png", 33, png())
    import_pack(pack({"OSLA-KB-001.md": with_image(), "img/01_auth.png": png(4, 4)}), NOW)
    assert bytes(KbImage.objects.get().content) == png(4, 4)
    entry = AuditEntry.objects.filter(action=AuditAction.KB_IMPORTED).order_by("seq").last()
    assert entry is not None and entry.details["images"] == 1


def test_bad_image_loads_nothing() -> None:
    files: dict[str, str | bytes] = {
        "OSLA-KB-001.md": with_image("![](img/a.png)\n\n![](img/b.png)"),
        "img/a.png": png(), "img/b.png": png(9000, 1),
    }  # fmt: skip
    with pytest.raises(KbError, match="img/b.png"):
        import_pack(pack(files), NOW)
    assert not KbArticle.objects.exists() and not KbImage.objects.exists()
    assert not AuditEntry.objects.filter(action=AuditAction.KB_IMPORTED).exists()


def test_command_reports_images(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from django.core.management import call_command

    archive = tmp_path / "kb.zip"
    archive.write_bytes(pack({"OSLA-KB-001.md": with_image(), "img/01_auth.png": png()}))
    call_command("import_kb", str(archive))
    assert "всего статей 1, из них заменено 0, снимков 1" in capsys.readouterr().out


# --- API ----------------------------------------------------------------------------

URL = "/api/v1/kb/images/01_auth.png"


@pytest.fixture
def loaded() -> None:
    import_pack(pack({"OSLA-KB-001.md": with_image(), "img/01_auth.png": png()}), NOW)


@pytest.mark.usefixtures("loaded")
@pytest.mark.parametrize(
    "accept", ["image/png", "image/avif,image/webp,image/*,*/*;q=0.8", "text/html", ""]
)
def test_image_is_served_with_headers(accept: str) -> None:
    response = client_for(member()).get(URL, HTTP_ACCEPT=accept)
    assert response.status_code == 200
    assert response.content == png()
    assert response["Content-Type"] == "image/png"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Cache-Control"] == "private, no-cache"
    assert response["Content-Disposition"] == "inline"
    assert "sandbox" not in response["Content-Security-Policy"]
    assert response["Content-Security-Policy"].startswith("default-src 'none'; img-src 'self'")


@pytest.mark.usefixtures("loaded")
def test_etag_304_and_change_after_import() -> None:
    api = client_for(member())
    etag = api.get(URL)["ETag"]
    same = api.get(URL, HTTP_IF_NONE_MATCH=etag)
    assert same.status_code == 304 and same.content == b""
    assert same["ETag"] == etag and same["Cache-Control"] == "private, no-cache"
    import_pack(pack({"OSLA-KB-001.md": with_image(), "img/01_auth.png": png(4, 4)}), NOW)
    changed = api.get(URL, HTTP_IF_NONE_MATCH=etag)
    assert changed.status_code == 200 and changed["ETag"] != etag


@pytest.mark.usefixtures("loaded")
def test_star_if_none_match_is_304() -> None:
    assert client_for(member()).get(URL, HTTP_IF_NONE_MATCH="*").status_code == 304


@pytest.mark.usefixtures("loaded")
def test_304_does_not_read_content() -> None:
    api = client_for(member())
    etag = api.get(URL)["ETag"]
    with CaptureQueriesContext(connection) as queries:
        assert api.get(URL, HTTP_IF_NONE_MATCH=etag).status_code == 304
    image_queries = [q["sql"] for q in queries if "support_kbimage" in q["sql"]]
    assert len(image_queries) == 1 and '"content"' not in image_queries[0].split("FROM")[0]


@pytest.mark.usefixtures("loaded")
def test_needs_staff_even_for_304() -> None:
    etag = client_for(member()).get(URL)["ETag"]
    assert APIClient().get(URL).status_code in (401, 403)
    assert APIClient().get(URL, HTTP_IF_NONE_MATCH=etag).status_code in (401, 403)


@pytest.mark.parametrize("name", ["A.png", "a.gif", "..%2Fa.png", "a.png.exe"])
def test_bad_name_is_404_without_query(name: str) -> None:
    api = client_for(member())
    with CaptureQueriesContext(connection) as queries:
        response = api.get(f"/api/v1/kb/images/{name}")
    assert response.status_code == 404
    assert not [q for q in queries if "support_kbimage" in q["sql"]]


def test_missing_image_is_404() -> None:
    assert client_for(member()).get(URL).status_code == 404


def test_any_accept_takes_first_parser_or_none() -> None:
    """Тело запроса снимку не нужно, но разбор, если до него дойдёт, не падает: первый парсер."""
    request = Request(APIRequestFactory().get(URL))
    parsers = [JSONParser(), FormParser()]
    assert AnyAccept().select_parser(request, parsers) is parsers[0]
    assert AnyAccept().select_parser(request, []) is None
