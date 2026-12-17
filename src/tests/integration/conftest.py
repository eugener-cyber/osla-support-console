"""Общие фикстуры интеграционных тестов."""

from collections.abc import Iterator

import pytest

from support.audit import SYSTEM, acting_as


@pytest.fixture(autouse=True)
def system_actor() -> Iterator[None]:
    """Журналируемые изменения в тестах выполняет «система», если тест не задал автора сам."""
    with acting_as(SYSTEM):
        yield
