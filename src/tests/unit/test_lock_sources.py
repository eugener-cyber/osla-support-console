"""Строки, на которые ссылаются внешние ключи чужих транзакций, берут ``FOR NO KEY UPDATE`` (#312).

``FOR UPDATE`` не пропускает проверку внешнего ключа при фиксации, а та уже держит журнал.
Соединения через ``__`` в отборе проверка не видит: их в запросе с блокировкой тоже надо
закрывать ``of=("self",)``.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import support

REFERENCED = {"StaffMember", "ClientCompany", "Problem"}


def _chains(tree: ast.AST) -> Iterator[tuple[int, str, dict[str, ast.Call]]]:
    """Цепочки вызовов вида ``Модель.objects.a().b()``: строка, начало, вызовы по именам."""
    inner = {
        id(node.func.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or id(node) in inner:
            continue
        calls: dict[str, ast.Call] = {}
        at: ast.expr = node
        while isinstance(at, ast.Call | ast.Attribute):
            if isinstance(at, ast.Call):
                if isinstance(at.func, ast.Attribute):
                    calls[at.func.attr] = at
                at = at.func
            else:
                at = at.value
        if "select_for_update" in calls:
            yield node.lineno, at.id if isinstance(at, ast.Name) else "", calls


def _wrong(source: str) -> list[int]:
    found = []
    for line, root, calls in _chains(ast.parse(source)):
        options = {keyword.arg for keyword in calls["select_for_update"].keywords}
        if (root in REFERENCED and "no_key" not in options) or (
            "select_related" in calls and "of" not in options
        ):
            found.append(line)
    return found


def test_locks_let_foreign_key_checks_through() -> None:
    root = Path(support.__file__).parent
    wrong = {
        str(path.relative_to(root)): lines
        for path in root.rglob("*.py")
        if (lines := _wrong(path.read_text(encoding="utf-8")))
    }
    assert wrong == {}


def test_check_sees_both_mistakes() -> None:
    assert _wrong("StaffMember.objects.select_for_update().get(pk=1)") == [1]
    assert _wrong("Deal.objects.select_for_update().filter(a=1).select_related('b').first()") == [1]
    assert _wrong("StaffMember.objects.select_for_update(no_key=True).get(pk=1)") == []
    assert _wrong("Deal.objects.select_for_update(of=('self',)).select_related('b')") == []
