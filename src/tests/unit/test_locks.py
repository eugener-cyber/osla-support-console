"""Ключи и вызовы общих замков — только в ``support/locks.py``, ключи не повторяются (#293)."""

from __future__ import annotations

import ast
from pathlib import Path

import support
from support import locks

KEYS = {name: value for name, value in vars(locks).items() if name.endswith("_LOCK")}


def _wrong(source: str) -> list[int]:
    """Строки, где замок берут в обход модуля: своим SQL или не ключом из ``support.locks``."""
    tree = ast.parse(source)
    imported = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "support.locks"
        for alias in node.names
        if alias.name in KEYS
    }
    # Docstring и пояснения под константами — отдельные строковые выражения, а не код.
    notes = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in notes and "advisory" in node.value and "pg_" in node.value:
                found.append(node.lineno)
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if name in {"take_lock", "try_lock"}:
                key = node.args[0] if node.args else None
                if not (isinstance(key, ast.Name) and key.id in imported):
                    found.append(node.lineno)
    return found


def test_keys_are_unique() -> None:
    assert len(KEYS) == 7
    assert len(set(KEYS.values())) == len(KEYS)


def test_locks_are_taken_only_through_the_module() -> None:
    root = Path(support.__file__).parent
    wrong = {
        str(path.relative_to(root)): lines
        for path in root.rglob("*.py")
        if path != Path(locks.__file__) and (lines := _wrong(path.read_text(encoding="utf-8")))
    }
    assert wrong == {}


def test_check_sees_every_bypass() -> None:
    known = "from support.locks import STAFF_LOCK, take_lock\n"
    assert _wrong(known + "take_lock(STAFF_LOCK)") == []
    assert _wrong('"""Пояснение: pg_advisory_xact_lock."""') == []
    assert _wrong('db.execute("SELECT pg_advisory_xact_lock(%s)", [1])') == [1]
    assert _wrong('db.execute("SELECT pg_try_advisory_xact_lock(1)")') == [1]
    assert _wrong(known + "take_lock(0x05A11C47)") == [2]
    assert _wrong("MY_LOCK = 1\ntake_lock(MY_LOCK)") == [2]
    assert _wrong("STAFF_LOCK = 1\nlocks.try_lock(STAFF_LOCK)") == [2]
