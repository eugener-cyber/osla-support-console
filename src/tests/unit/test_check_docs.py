"""Тесты scripts/check_docs.py."""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_check_docs() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_docs", REPO_ROOT / "scripts" / "check_docs.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_docs = _load_check_docs()


def _copy_docs(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for rel in [*check_docs.REQUIRED_HEADINGS, "README.md"]:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / rel, target)
    # Все документы из docs/: на них ссылается README.
    for doc in (REPO_ROOT / "docs").rglob("*.md"):
        target = root / doc.relative_to(REPO_ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(doc, target)
    return root


def test_repository_has_no_violations() -> None:
    assert check_docs.check(REPO_ROOT) == []
    assert check_docs.main([str(REPO_ROOT)]) == 0


def test_missing_heading_is_reported(tmp_path: Path) -> None:
    root = _copy_docs(tmp_path)
    contributing = root / "CONTRIBUTING.md"
    text = contributing.read_text(encoding="utf-8").replace("## Коммиты\n", "", 1)
    contributing.write_text(text, encoding="utf-8")

    assert check_docs.check(root) == ["CONTRIBUTING.md: нет заголовка «## Коммиты»"]
    assert check_docs.main([str(root)]) == 1


def test_broken_relative_link_is_reported(tmp_path: Path) -> None:
    root = _copy_docs(tmp_path)
    with (root / "README.md").open("a", encoding="utf-8") as readme:
        readme.write("\n[нет файла](docs/missing.md#anchor)\n[внешняя](https://example.com)\n")

    assert check_docs.check(root) == ["README.md: битая ссылка «docs/missing.md#anchor»"]


def test_missing_required_file_is_reported(tmp_path: Path) -> None:
    root = _copy_docs(tmp_path)
    (root / ".github" / "pull_request_template.md").unlink()

    assert check_docs.check(root) == [".github/pull_request_template.md: файл отсутствует"]
