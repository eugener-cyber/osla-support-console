"""Бизнес-правила в support/services не зависят от Django, DRF, SDK ASU, Celery и Constance.

Так правила проверяются без инфраструктуры, а слой фреймворка остаётся тонким (ADR-0001).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SERVICES_DIR = Path(__file__).resolve().parents[2] / "support" / "services"
FORBIDDEN_ROOTS = frozenset({"django", "rest_framework", "asu_s_sdk", "celery", "constance"})
_DYNAMIC_IMPORTERS = frozenset({"import_module", "__import__"})


def _root(module: str) -> str:
    return module.split(".", 1)[0]


def _dynamic_import_target(node: ast.Call) -> str | None:
    """Вернуть литеральное имя модуля из importlib.import_module("x") или __import__("x")."""
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    if name not in _DYNAMIC_IMPORTERS or not node.args:
        return None
    first = node.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


def forbidden_imports(path: Path) -> list[str]:
    """Вернуть запрещённые импорты файла в виде «строка: модуль»."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules = [node.module]
        elif isinstance(node, ast.Call):
            target = _dynamic_import_target(node)
            modules = [target] if target else []
        line = getattr(node, "lineno", 0)
        found.extend(f"{line}: {module}" for module in modules if _root(module) in FORBIDDEN_ROOTS)
    return found


def test_services_have_no_framework_imports() -> None:
    violations = {
        str(path.relative_to(SERVICES_DIR)): forbidden_imports(path)
        for path in SERVICES_DIR.rglob("*.py")
    }
    assert {name: found for name, found in violations.items() if found} == {}


@pytest.mark.parametrize(
    "source",
    [
        "import django\n",
        "import django.db\n",
        "from rest_framework import serializers\n",
        "from asu_s_sdk.django.webhooks import enums\n",
        "import importlib\nimportlib.import_module('celery.app')\n",
        "from importlib import import_module\nimport_module('constance')\n",
        "__import__('django.conf')\n",
        "def f() -> None:\n    import django\n",
    ],
)
def test_forbidden_import_forms_are_detected(tmp_path: Path, source: str) -> None:
    module = tmp_path / "module.py"
    module.write_text(source, encoding="utf-8")
    assert forbidden_imports(module) != []


@pytest.mark.parametrize(
    "source",
    [
        "import datetime\nfrom zoneinfo import ZoneInfo\n",
        "import djangoish\n",
        "from . import sibling\n",
        "import importlib\nname = 'django'\nimportlib.import_module(name)\n",
    ],
)
def test_allowed_imports_are_not_reported(tmp_path: Path, source: str) -> None:
    module = tmp_path / "module.py"
    module.write_text(source, encoding="utf-8")
    assert forbidden_imports(module) == []
