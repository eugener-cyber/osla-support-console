"""Проверка документации репозитория.

Проверяет, что в обязательных файлах есть обязательные заголовки, а относительные
ссылки в Markdown-файлах ведут на существующие файлы. Код выхода 0 — нарушений нет,
1 — нарушения напечатаны в stdout.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# Обязательные заголовки по файлам (строка заголовка целиком, как в файле).
REQUIRED_HEADINGS: dict[str, tuple[str, ...]] = {
    "CONTRIBUTING.md": (
        "## Роли",
        "## Жизненный цикл задачи",
        "## План разработчика",
        "## Ветки",
        "## Коммиты",
        "## Pull request",
        "## Ревью и merge",
        "## Запрещено",
        "## Исключения, согласованные Архитектором",
        "## Публичность репозитория",
    ),
    ".github/pull_request_template.md": (
        "## Задача",
        "## Требования",
        "## Что сделано",
        "## Как проверить",
        "## Тесты",
        "## Отклонения от плана",
        "## Чек-лист автора",
    ),
    ".github/ISSUE_TEMPLATE/work-package.md": (
        "## Требования",
        "## Готово, если",
    ),
    "docs/adr/0000-template.md": (
        "## Статус",
        "## Контекст",
        "## Решение",
        "## Альтернативы",
        "## Последствия",
    ),
}

# Каталоги, которые не проверяются на ссылки.
SKIPPED_DIRS = frozenset({".git", ".venv", "node_modules", "tmp"})

_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_EXTERNAL_PREFIXES = ("http://", "https://", "mailto:", "#")


def _missing_headings(root: Path) -> list[str]:
    problems: list[str] = []
    for rel_path, headings in REQUIRED_HEADINGS.items():
        path = root / rel_path
        if not path.is_file():
            problems.append(f"{rel_path}: файл отсутствует")
            continue
        lines = set(path.read_text(encoding="utf-8").splitlines())
        problems.extend(
            f"{rel_path}: нет заголовка «{heading}»"
            for heading in headings
            if heading not in lines
        )
    return problems


def _markdown_files(root: Path) -> list[Path]:
    return sorted(
        path
        for path in root.rglob("*.md")
        if not SKIPPED_DIRS.intersection(path.relative_to(root).parts)
    )


def _broken_links(root: Path) -> list[str]:
    problems: list[str] = []
    for path in _markdown_files(root):
        text = path.read_text(encoding="utf-8")
        for target in _LINK_RE.findall(text):
            if target.startswith(_EXTERNAL_PREFIXES):
                continue
            target_path = target.split("#", 1)[0]
            if not (path.parent / target_path).exists():
                rel = path.relative_to(root)
                problems.append(f"{rel}: битая ссылка «{target}»")
    return problems


def check(root: Path) -> list[str]:
    """Вернуть список нарушений документации в репозитории ``root``."""
    return _missing_headings(root) + _broken_links(root)


def main(argv: list[str] | None = None) -> int:
    """Проверить репозиторий (по умолчанию — родительский каталог scripts/)."""
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]) if args else Path(__file__).resolve().parent.parent
    problems = check(root)
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
