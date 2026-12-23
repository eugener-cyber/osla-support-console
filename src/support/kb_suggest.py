"""Подбор статей базы знаний к обращению (#196, ADR-0017).

Без морфологической библиотеки: слово сводится к короткой основе (``stem``), и формы одного
слова совпадают — «файл», «файла», «файлы» → «файл»; «загрузка», «загрузить» → «загруз».
Текст обращения в логи и в ответ не попадает: наружу уходят только поля статей.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Final

from support.kb import normalize, visible_articles
from support.models import KbArticle

TEXT_MAX: Final = 2000
"""Сколько символов текста обращения учитывается: расчёт не зависит от длины письма."""
STEMS_MAX: Final = 50
LIMIT: Final = 5
WORD: Final = re.compile(r"[а-яa-z0-9]+")
# Частые слова обращений, которые не говорят о теме.
STOP: Final = frozenset(
    {
        "добрый", "здравствуйте", "пожалуйста", "спасибо", "подскажите", "почему",
        "когда", "который", "которые", "можно", "нужно", "через", "после", "сейчас",
        "этот", "этой", "этом", "есть", "было", "были", "будет", "очень", "тоже",
        "также", "если", "чтобы", "только", "ошибка", "проблема", "вопрос",
    }
)  # fmt: skip
# Теги и категория — поля справочного центра (#255); у пакета они пустые.
_WEIGHTS: Final = (
    ("title", 3),
    ("keywords", 2),
    ("questions", 2),
    ("tags", 2),
    ("path", 1),
    ("category", 1),
)


def stem(word: str) -> str:
    """Основа: от 4 до 6 первых букв, но короче слова на одну — окончание отбрасывается."""
    return word[: max(4, min(6, len(word) - 1))]


def stems(text: str) -> set[str]:
    """Основы слов от 4 букв, кроме служебных; не больше ``STEMS_MAX`` в порядке появления."""
    found: dict[str, None] = {}
    for word in WORD.findall(normalize(text[:TEXT_MAX])):
        if len(word) >= 4 and word not in STOP:
            found.setdefault(stem(word), None)
            if len(found) == STEMS_MAX:
                break
    return set(found)


def _field_stems(article: KbArticle, field: str) -> set[str]:
    value: str | Iterable[str] = getattr(article, field)
    return stems(value if isinstance(value, str) else " ".join(value))


def score(article: KbArticle, wanted: set[str]) -> int:
    """Вес статьи: каждая основа считается один раз, по самому весомому полю."""
    total = 0
    left = set(wanted)
    for field, weight in _WEIGHTS:
        hit = left & _field_stems(article, field)
        total += weight * len(hit)
        left -= hit
    return total


def suggest(text: str, limit: int = LIMIT) -> list[KbArticle]:
    """До ``limit`` видимых статей с весом больше 0: по весу, при равном — в порядке источника."""
    wanted = stems(text)
    if not wanted:
        return []
    scored = [(score(a, wanted), a) for a in visible_articles()]
    ranked = sorted((pair for pair in scored if pair[0] > 0), key=lambda pair: -pair[0])
    return [article for _, article in ranked[:limit]]
