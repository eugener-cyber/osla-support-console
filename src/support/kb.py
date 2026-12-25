"""Пакет статей базы знаний: разбор zip и загрузка (ADR-0017).

Пакет — zip с файлами ``OSLA-KB-NNN.md`` в корне и снимками ``img/<имя>`` (#263). Файл —
заголовок между строками ``---`` из строк ``ключ: значение`` (значение — JSON, ``id`` — как
есть) и тело в узком Markdown.
Сначала разбирается весь пакет, потом одна транзакция: ошибка в любом файле — ничего не
загружается.

Дубль сводится полем ``replaced_by: "OSLA-KB-041"`` (#290): статья скрывается (``removed_at``),
её адрес открывает основную. Статья пакета без поля снова видна — так замену и отменяют.

Порядок разделов задаёт необязательный ``sections.json`` в корне пакета (#298): JSON-массив
названий модулей. Статьи пакета выдаются по месту модуля в нём, внутри модуля — по номеру.
"""

from __future__ import annotations

import io
import json
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from django.conf import settings
from django.db import models, transaction

from support.audit import SYSTEM, acting_as, record
from support.kb_images import (
    IMAGE_MAX,
    IMAGE_NAME,
    IMAGES_MAX,
    ImageError,
    PackImage,
    image_refs,
    read_image,
)
from support.models import AuditAction, KbArticle, KbImage, KbSource
from support.services.audit_chain import JsonValue

ARCHIVE_MAX: Final = 20 * 1024 * 1024
FILES_MAX: Final = 1000
FILE_MAX: Final = 64 * 1024
UNPACKED_MAX: Final = 20 * 1024 * 1024
QUERY_MAX: Final = 200
SECTIONS_NAME: Final = "sections.json"
SECTIONS_MAX: Final = 100

NAME: Final = re.compile(r"OSLA-KB-(\d{3,5})\.md")
ID: Final = re.compile(r"OSLA-KB-(\d{3,5})")
# Разметки-тегов в статьях нет; похожее на тег — признак чужого файла.
TAG: Final = re.compile(r"<[A-Za-z!/?]")

_TEXT: Final = {"title": 300, "type": 100, "module": 100, "path": 500}
_LISTS: Final = ("roles", "keywords", "questions", "related", "review_flags")


HELP_ID: Final = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
"""Номер статьи справочного центра: UUID HELP в нижнем регистре (#255)."""


def visible_articles() -> models.QuerySet[KbArticle]:
    """Статьи, которые видят сотрудники (#255): источник из ``KB_SOURCE``, не снятые с публикации.

    Единственная точка выбора статей для списка, карточки, связей и подсказок: статья другого
    источника или скрытая в консоли не показывается нигде.
    """
    source = KbSource(settings.KB_SOURCE)
    articles = KbArticle.objects.filter(source=source, removed_at__isnull=True)
    if source is KbSource.HELP:
        # У справочного центра нет номеров: порядок его категорий, затем заголовок.
        return articles.order_by("category_order", "category", "title", "id")
    # Место модуля из sections.json (#298), внутри модуля — номер.
    return articles.order_by("module_order", "number")


def article_id_valid(article_id: str) -> bool:
    """Номер по шаблону источника из ``KB_SOURCE``: иначе 404 без запроса к базе."""
    pattern = HELP_ID if settings.KB_SOURCE == KbSource.HELP else ID
    return pattern.fullmatch(article_id) is not None


class PackagesDisabled(Exception):
    """Импорт пакетов выключен: база знаний берётся из справочного центра (#255)."""


class KbError(Exception):
    """Ошибка пакета: файл и причина."""

    def __init__(self, name: str, reason: str) -> None:
        super().__init__(f"{name}: {reason}")


@dataclass(frozen=True)
class ImportResult:
    """Итог загрузки. ``total`` — все статьи в базе, включая скрытые, как и до #290;
    ``replaced`` — сколько из них скрыто заменой после этой загрузки (#290)."""

    added: int
    updated: int
    total: int
    images: int = 0
    replaced: int = 0
    sections: int = 0
    """Сколько разделов в ``sections.json`` пакета; 0 — файла нет (#298)."""
    missing_sections: tuple[str, ...] = ()
    """Разделы из ``sections.json``, у которых в базе нет статей пакета: вероятная опечатка."""


@dataclass(frozen=True)
class Pack:
    """Разобранный пакет: статьи и снимки, на которые они ссылаются."""

    articles: list[dict[str, Any]]
    images: list[PackImage]
    sections: list[str] | None = None
    """Порядок модулей из ``sections.json``; ``None`` — файла в пакете нет (#298)."""


def normalize(text: str) -> str:
    """Для поиска: нижний регистр, «ё» как «е»."""
    return text.lower().replace("ё", "е")


def parse_article(name: str, text: str) -> dict[str, Any]:
    """Поля статьи из файла; неизвестные поля заголовка пропускаются."""
    match = NAME.fullmatch(name)
    if match is None:
        raise KbError(name, "имя файла не по шаблону OSLA-KB-NNN.md")
    head, sep, body = text.removeprefix("---\n").partition("\n---\n")
    if not text.startswith("---\n") or not sep:
        raise KbError(name, "нет заголовка между строками ---")
    raw: dict[str, str] = {}
    for line in head.splitlines():
        key, colon, value = line.partition(": ")
        if not colon:
            raise KbError(name, f"строка заголовка без «: »: {line[:40]}")
        if key in raw:
            raise KbError(name, f"поле {key} повторяется")
        raw[key] = value
    article = _fields(name, raw)
    if article["id"] != name.removesuffix(".md"):
        raise KbError(name, "id не совпадает с именем файла")
    body = body.strip()
    if not body:
        raise KbError(name, "пустой текст")
    if TAG.search(body):
        raise KbError(name, "в тексте разметка HTML")
    article |= {"number": int(match.group(1)), "body": body}
    article["search_text"] = normalize(
        " ".join([article["title"], article["path"], *article["keywords"], *article["questions"]])
    )
    return article


def _fields(name: str, raw: dict[str, str]) -> dict[str, Any]:
    article: dict[str, Any] = {}
    if "id" not in raw:
        raise KbError(name, "нет поля id")
    article["id"] = raw["id"].strip().strip('"')
    for key, limit in _TEXT.items():
        value = _json(name, raw, key)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise KbError(name, f"{key}: нужна непустая строка до {limit} символов")
        article[key] = value.strip()
    for key in _LISTS:
        value = _json(name, raw, key)
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise KbError(name, f"{key}: нужен список строк")
        article[key] = value
    if not all(ID.fullmatch(item) for item in article["related"]):
        raise KbError(name, "related: номера не по шаблону OSLA-KB-NNN")
    article["replaced_by"] = ""
    if "replaced_by" in raw:
        value = _json(name, raw, "replaced_by") or ""
        if value == "":
            return article
        if not isinstance(value, str) or ID.fullmatch(value) is None:
            raise KbError(name, "replaced_by: номер не по шаблону OSLA-KB-NNN")
        if value == article["id"]:
            raise KbError(name, "replaced_by: статья не может заменять сама себя")
        article["replaced_by"] = value
    return article


def _json(name: str, raw: dict[str, str], key: str) -> Any:
    if key not in raw:
        raise KbError(name, f"нет поля {key}")
    try:
        return json.loads(raw[key])
    except ValueError:
        raise KbError(name, f"{key}: значение не JSON") from None


def read_pack(data: bytes) -> Pack:
    """Статьи и снимки пакета или ``KbError``. Объёмы считаются по прочитанным байтам."""
    if len(data) > ARCHIVE_MAX:
        raise KbError("архив", f"больше {ARCHIVE_MAX // (1024 * 1024)} МБ")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise KbError("архив", "не zip") from None
    infos = archive.infolist()
    if len(infos) > FILES_MAX:
        raise KbError("архив", f"больше {FILES_MAX} файлов")
    seen: set[str] = set()
    numbers: dict[int, str] = {}
    total = 0
    articles = []
    images: dict[str, PackImage] = {}
    sections: list[str] | None = None
    for info in infos:
        name = info.filename
        if name == "img/" and info.file_size == 0:
            continue  # запись-каталог, которую добавляют архиваторы
        is_image = IMAGE_NAME.fullmatch(name) is not None
        is_sections = name == SECTIONS_NAME  # только в корне: dir/sections.json — лишняя запись
        if not is_image and not is_sections and NAME.fullmatch(name) is None:
            raise KbError(
                name,
                "лишняя запись: только файлы OSLA-KB-NNN.md и sections.json в корне "
                "и снимки img/<имя>",
            )
        if name in seen:
            raise KbError(name, "повтор имени в архиве")
        seen.add(name)
        if stat.S_ISLNK(info.external_attr >> 16):
            raise KbError(name, "ссылка вместо файла")
        if info.flag_bits & 0x1:
            raise KbError(name, "зашифрованная запись")
        limit = IMAGE_MAX if is_image else FILE_MAX
        try:
            with archive.open(info) as stream:
                content = stream.read(limit + 1)
        except (zipfile.BadZipFile, zlib.error, EOFError):
            raise KbError(name, "запись повреждена") from None
        if len(content) > limit:
            raise KbError(name, f"файл больше {limit // 1024} КБ")
        total += len(content)
        if total > UNPACKED_MAX:
            raise KbError("архив", f"распакованный больше {UNPACKED_MAX // (1024 * 1024)} МБ")
        if is_image:
            if len(images) >= IMAGES_MAX:
                raise KbError("архив", f"больше {IMAGES_MAX} снимков")
            try:
                images[name] = read_image(name, content)
            except ImageError as error:
                raise KbError(name, str(error)) from None
            continue
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            raise KbError(name, "не UTF-8") from None
        if is_sections:
            sections = parse_sections(text)
            continue
        article = parse_article(name, text)
        if article["number"] in numbers:
            raise KbError(
                name, f"номер {article['number']} уже есть у {numbers[article['number']]}"
            )
        numbers[article["number"]] = article["id"]
        articles.append(article)
    if not articles:
        raise KbError("архив", "нет статей")
    _check_refs(articles, images)
    return Pack(articles=articles, images=list(images.values()), sections=sections)


def parse_sections(text: str) -> list[str]:
    """Порядок разделов из ``sections.json`` (#298): непустые названия модулей без повторов.

    Пробелы по краям срезаются, как у поля ``module`` статьи, — сверка с ним точная.
    """
    try:
        value = json.loads(text)
    except ValueError:
        raise KbError(SECTIONS_NAME, "не JSON") from None
    if not isinstance(value, list) or not value:
        raise KbError(SECTIONS_NAME, "нужен непустой массив названий разделов")
    if len(value) > SECTIONS_MAX:
        raise KbError(SECTIONS_NAME, f"больше {SECTIONS_MAX} разделов")
    limit = _TEXT["module"]
    names: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item.strip()) > limit:
            raise KbError(SECTIONS_NAME, f"раздел: нужна непустая строка до {limit} символов")
        if item.strip() in names:
            raise KbError(SECTIONS_NAME, f"раздел «{item.strip()}» повторяется")
        names.append(item.strip())
    return names


def _check_refs(articles: list[dict[str, Any]], images: dict[str, PackImage]) -> None:
    """Пакет полный: каждый упомянутый снимок в нём есть, и каждый снимок упомянут."""
    used: set[str] = set()
    for article in articles:
        for ref in image_refs(article["body"]):
            if ref not in images:
                raise KbError(f"{article['id']}.md", f"нет снимка {ref} в пакете")
            used.add(ref)
    for name in images:
        if name not in used:
            raise KbError(name, "снимок не упомянут ни в одной статье")


def _check_replacements(articles: list[dict[str, Any]]) -> None:
    """Замены по итоговому состоянию «база + пакет» (#290): основная есть и сама не заменена.

    Пакет бывает частичным, поэтому статьи базы, которых в нём нет, сохраняют своё поле.
    Статья пакета без поля поле снимает: основная, у которой оно снято, дубли не ломает.
    """
    final = dict(KbArticle.objects.filter(source=KbSource.PACKAGE).values_list("id", "replaced_by"))
    final |= {article["id"]: article["replaced_by"] for article in articles}
    in_pack = {article["id"] for article in articles}
    for article_id, main in sorted(final.items()):
        if not main:
            continue
        name = f"{article_id}.md" if article_id in in_pack else f"{main}.md"
        if main not in final:
            raise KbError(name, f"replaced_by: нет статьи {main}")
        if final[main]:
            raise KbError(
                name,
                f"на {main} ссылается заменённая {article_id}, а {main} сама заменена "
                f"на {final[main]}: сначала переназначьте {article_id}",
            )


def _apply_module_order(sections: list[str] | None, before: dict[str, int]) -> tuple[str, ...]:
    """Место модуля у всех статей пакета в базе (#298); вернуть разделы списка без статей.

    С ``sections.json`` — порядок списка. Без него — прежний порядок модулей (``before``,
    до записи пакета), чтобы частичный пакет его не сбивал; если порядок ни разу не задавали,
    ничего не меняется. Модули вне списка и новые идут следом, каждый со своим местом,
    по первому появлению (наименьшему номеру статьи).
    """
    articles = KbArticle.objects.filter(source=KbSource.PACKAGE)
    first = articles.values("module").annotate(first=models.Min("number")).order_by("first")
    modules = [row["module"] for row in first]
    if sections is not None:
        ranking = list(sections)
    else:
        ordered = sorted((order, module) for module, order in before.items() if order)
        if not ordered:
            return ()
        ranking = [module for _, module in ordered]
    ranking += [module for module in modules if module not in ranking]
    place = {module: index for index, module in enumerate(ranking, start=1)}
    articles.update(
        module_order=models.Case(
            *(models.When(module=module, then=models.Value(place[module])) for module in modules),
            default=models.Value(0),
        )
    )
    return tuple(name for name in sections or () if name not in modules)


def import_pack(data: bytes, now: datetime) -> ImportResult:
    """Разобрать пакет целиком, затем записать одной транзакцией вместе с записью журнала.

    При ``KB_SOURCE=help`` отказывает до разбора: ничего не пишется ни в статьи, ни в журнал.
    """
    if settings.KB_SOURCE == KbSource.HELP:
        raise PackagesDisabled
    pack = read_pack(data)
    articles = pack.articles
    added = updated = 0
    with transaction.atomic(), acting_as(SYSTEM):
        # Номер уже занят статьёй с другим id (OSLA-KB-001 против OSLA-KB-0001) — ошибка пакета
        # до первой записи; уникальность в базе остаётся последней защитой (#191).
        by_number = {article["number"]: article["id"] for article in articles}
        taken = KbArticle.objects.filter(number__in=by_number).exclude(id__in=by_number.values())
        other = taken.order_by("number").first()
        if other is not None:
            raise KbError(
                f"{by_number[other.number]}.md", f"номер {other.number} уже есть у {other.id}"
            )
        _check_replacements(articles)
        before = dict(
            KbArticle.objects.filter(source=KbSource.PACKAGE)
            .values("module")
            .annotate(order=models.Min("module_order"))
            .values_list("module", "order")
        )
        for article in articles:
            # У статьи пакета ``removed_at`` задаёт только замена (#290); у HELP — его синхронизация.
            hidden = now if article["replaced_by"] else None
            _, created = KbArticle.objects.update_or_create(
                id=article["id"],
                defaults={k: v for k, v in article.items() if k != "id"}
                | {"imported_at": now, "removed_at": hidden},
            )
            added += created
            updated += not created
        for image in pack.images:
            KbImage.objects.update_or_create(
                name=image.name,
                defaults={
                    "content": image.content,
                    "content_type": image.content_type,
                    "size": len(image.content),
                    "sha256": image.sha256,
                    "imported_at": now,
                },
            )
        missing = _apply_module_order(pack.sections, before)
        total = KbArticle.objects.count()
        images = len(pack.images)
        replaced = KbArticle.objects.exclude(replaced_by="").count()
        sections = len(pack.sections or ())
        details: dict[str, JsonValue] = {
            "added": added,
            "updated": updated,
            "total": total,
            "images": images,
            "replaced": replaced,
        }
        if pack.sections is not None:
            details |= {"sections": sections, "missing_sections": list(missing)}
        record(AuditAction.KB_IMPORTED, details=details)
    return ImportResult(
        added=added,
        updated=updated,
        total=total,
        images=images,
        replaced=replaced,
        sections=sections,
        missing_sections=missing,
    )
