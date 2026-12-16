"""Сверка разбора событий с приватным контрактом (JSON Schema).

Прогоняет примеры из ``src/tests/unit/services/event_examples.py`` через схемы
``<каталог>/<тип>.schema.json``: корректные примеры должны проходить схему, некорректные — нет.
Код выхода 0 — расхождений нет, 1 — расхождения напечатаны, 2 — ошибка запуска.

Схемы хранятся приватно и в репозиторий не входят. ``jsonschema`` не входит в зависимости
проекта, запуск::

    uv run --with "jsonschema[format-nongpl]" scripts/check_contract.py <каталог_схем>
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

EXAMPLES_PATH = (
    Path(__file__).resolve().parent.parent
    / "src"
    / "tests"
    / "unit"
    / "services"
    / "event_examples.py"
)


def _load_examples() -> ModuleType:
    spec = importlib.util.spec_from_file_location("event_examples", EXAMPLES_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"не удалось загрузить {EXAMPLES_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _validator(schema_dir: Path, event_type: str) -> Any:
    # jsonschema не входит в зависимости проекта: импорт динамический, тип — Any.
    validator_cls: Any = importlib.import_module("jsonschema").Draft202012Validator
    schema = json.loads((schema_dir / f"{event_type}.schema.json").read_text(encoding="utf-8"))
    return validator_cls(schema, format_checker=validator_cls.FORMAT_CHECKER)


def check(schema_dir: Path) -> list[str]:
    """Вернуть расхождения между примерами событий и схемами из ``schema_dir``."""
    examples = _load_examples()
    problems: list[str] = []
    schema_types = {
        path.name.removesuffix(".schema.json") for path in schema_dir.glob("*.schema.json")
    }
    schema_types.discard("envelope")
    for missing in sorted(schema_types.symmetric_difference(examples.VALID)):
        problems.append(f"{missing}: тип есть только в схемах или только в коде")
    for event_type, data in examples.VALID.items():
        if event_type not in schema_types:
            continue
        for error in _validator(schema_dir, event_type).iter_errors(data):
            problems.append(f"{event_type}: корректный пример не прошёл схему: {error.message}")
    for name, event_type, data, _field, _reason in examples.INVALID:
        if event_type in schema_types and _validator(schema_dir, event_type).is_valid(data):
            problems.append(f"{event_type}: схема пропускает некорректный пример «{name}»")
    return problems


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or not Path(args[0]).is_dir():
        print("использование: check_contract.py <каталог_схем>", file=sys.stderr)
        return 2
    problems = check(Path(args[0]))
    for problem in problems:
        print(problem)
    if not problems:
        print("расхождений нет")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
