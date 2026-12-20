"""Общие фикстуры интеграционных тестов."""

from collections.abc import Iterator
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection

from support.audit import SYSTEM, acting_as


@pytest.fixture(autouse=True)
def fresh_cache(settings: Any) -> Iterator[None]:
    """Свой кэш в памяти на тест: счётчики лимитов частоты (#148) не переходят между тестами."""
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def system_actor() -> Iterator[None]:
    """Журналируемые изменения в тестах выполняет «система», если тест не задал автора сам."""
    with acting_as(SYSTEM):
        yield


def _sql(statement: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(statement)


# Для тестов с потоками (transactional_db): см. test_audit и test_core_sync.
@pytest.fixture
def restore_truncate_guard(django_db_blocker: pytest.FixtureRequest) -> Iterator[None]:
    """Возвращает запрет TRUNCATE после очистки базы pytest-django (см. allow_test_flush)."""
    yield
    with django_db_blocker.unblock():  # type: ignore[attr-defined]
        _sql("ALTER TABLE support_auditentry ENABLE TRIGGER support_auditentry_no_truncate")


@pytest.fixture
def allow_test_flush(transactional_db: None) -> Iterator[None]:
    """pytest-django чистит базу после теста через TRUNCATE, который триггер запрещает.

    Триггер снимается только на время этой очистки и сразу возвращается фикстурой
    ``restore_truncate_guard``. Обхода в самом триггере нет (ADR-0003).
    """
    yield
    _sql("ALTER TABLE support_auditentry DISABLE TRIGGER support_auditentry_no_truncate")
