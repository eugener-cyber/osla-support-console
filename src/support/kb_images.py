"""Снимки экранов в пакете базы знаний (#263, ADR-0017).

Снимок — запись ``img/<имя>`` в архиве; в теле статьи на него ссылается отдельная строка
``![подпись](img/<имя>)``. Тип берётся по сигнатуре, размеры — из заголовка файла, без
декодирования картинки.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Final

IMAGE_NAME: Final = re.compile(r"img/[a-z0-9][a-z0-9_-]{0,79}\.(?:png|jpe?g)")
IMAGE_LINE: Final = re.compile(
    r"!\[([^\]\n]{0,300})\]\((img/[a-z0-9][a-z0-9_-]{0,79}\.(?:png|jpe?g))\)"
)
"""Строка снимка в теле статьи; сверяется ``fullmatch``. Тот же шаблон в ``ArticleBody.tsx``."""

IMAGE_MAX: Final = 2 * 1024 * 1024
IMAGES_MAX: Final = 500
SIDE_MAX: Final = 8000
PIXELS_MAX: Final = 40_000_000

PNG: Final = b"\x89PNG\r\n\x1a\n"
JPEG: Final = b"\xff\xd8\xff"
# Маркеры SOFn с размерами кадра; C4 (DHT), C8 (JPG), CC (DAC) — не кадры.
_SOF: Final = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


class ImageError(ValueError):
    """Снимок не принят; текст — причина."""


@dataclass(frozen=True)
class PackImage:
    name: str
    content: bytes
    content_type: str
    sha256: str


def image_refs(body: str) -> list[str]:
    """Имена снимков из строк тела, целиком совпавших с ``IMAGE_LINE``, без повторов."""
    names = (
        match.group(2)
        for line in body.replace("\r\n", "\n").split("\n")
        if (match := IMAGE_LINE.fullmatch(line)) is not None
    )
    return list(dict.fromkeys(names))


def read_image(name: str, content: bytes) -> PackImage:
    """Проверенный снимок или ``ImageError``: сигнатура, расширение, размеры."""
    if content.startswith(PNG):
        content_type, size = "image/png", _png_size(content)
    elif content.startswith(JPEG):
        content_type, size = "image/jpeg", _jpeg_size(content)
    else:
        raise ImageError("не PNG и не JPEG")
    if name.endswith(".png") != (content_type == "image/png"):
        raise ImageError("расширение не совпадает с содержимым")
    if size is None:
        raise ImageError("не читаются размеры")
    width, height = size
    if not (0 < width <= SIDE_MAX and 0 < height <= SIDE_MAX) or width * height > PIXELS_MAX:
        raise ImageError(f"размеры {width}×{height}: сторона до {SIDE_MAX}, всего до 40 Мп")
    return PackImage(name, content, content_type, hashlib.sha256(content).hexdigest())


def _png_size(content: bytes) -> tuple[int, int] | None:
    # Первый фрагмент PNG — IHDR: длина (4), тип (4), ширина (4), высота (4).
    if len(content) < 24 or content[12:16] != b"IHDR":
        return None
    return int.from_bytes(content[16:20]), int.from_bytes(content[20:24])


def _jpeg_size(content: bytes) -> tuple[int, int] | None:
    """Размеры из первого SOFn; до начала данных (SOS) и не дальше конца файла."""
    at = 2
    while at + 4 <= len(content):
        if content[at] != 0xFF:
            return None
        marker = content[at + 1]
        if marker == 0xFF:  # заполняющий байт перед маркером
            at += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:  # маркеры без длины
            at += 2
            continue
        if marker in (0xD9, 0xDA):
            return None
        length = int.from_bytes(content[at + 2 : at + 4])
        if length < 2:
            return None
        if marker in _SOF:
            if length < 7 or at + 9 > len(content):
                return None
            height = int.from_bytes(content[at + 5 : at + 7])
            width = int.from_bytes(content[at + 7 : at + 9])
            return width, height
        at += 2 + length
    return None
