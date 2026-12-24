"""Сверка Helm-чарта с настройками сервиса.

Каждая обязательная переменная из src/project/settings.py (_require, _hosts) должна быть
в values.yaml чарта: в блоке env, в списке secretKeys или среди переменных, которые
собирает сам шаблон (_helpers.tpl). Без зависимостей: values.yaml разбирается построчно.
Код выхода 0 — расхождений нет, 1 — недостающие переменные напечатаны в stdout.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "src" / "project" / "settings.py"
CHART = ROOT / "deploy" / "helm" / "osla-console"

_REQUIRED_RE = re.compile(r'_(?:require|hosts)\("([A-Z0-9_]+)"')
_KEY_RE = re.compile(r"^  ([A-Z][A-Z0-9_]*):")
_LIST_RE = re.compile(r"^  - ([A-Z][A-Z0-9_]*)\s*$")
_TEMPLATE_KEY_RE = re.compile(r"^([A-Z][A-Z0-9_]*): \{\{", re.MULTILINE)


def required(settings: str) -> set[str]:
    return set(_REQUIRED_RE.findall(settings))


def _block(values: str, name: str) -> list[str]:
    """Строки блока верхнего уровня `name:` до следующего ключа верхнего уровня."""
    lines = values.splitlines()
    try:
        start = lines.index(f"{name}:")
    except ValueError:
        return []
    block: list[str] = []
    for line in lines[start + 1 :]:
        if line and not line.startswith((" ", "#")):
            break
        block.append(line)
    return block


def provided(values: str, helpers: str) -> set[str]:
    keys = {m.group(1) for line in _block(values, "env") if (m := _KEY_RE.match(line))}
    keys |= {m.group(1) for line in _block(values, "secretKeys") if (m := _LIST_RE.match(line))}
    keys |= set(_TEMPLATE_KEY_RE.findall(helpers))
    return keys


def main() -> int:
    missing = sorted(
        required(SETTINGS.read_text(encoding="utf-8"))
        - provided(
            (CHART / "values.yaml").read_text(encoding="utf-8"),
            (CHART / "templates" / "_helpers.tpl").read_text(encoding="utf-8"),
        )
    )
    for key in missing:
        print(f"{key}: обязательна в settings.py, но её нет ни в env, ни в secretKeys чарта")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
