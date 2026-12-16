"""Общие помощники тестов сервисов."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, tzinfo


def exactly(message: str) -> str:
    """Шаблон для ``pytest.raises(match=...)``: текст ошибки целиком, а не его часть."""
    return f"^{re.escape(message)}$"


class NoOffset(tzinfo):
    """Пояс, который не знает своего смещения: ``tzinfo`` есть, ``utcoffset()`` — None."""

    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return None

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None

    def tzname(self, dt: datetime | None) -> str | None:
        return None
