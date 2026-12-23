"""Заглушка внутреннего API HELP для тестов (#255): статьи по контракту H-1 ``docs/help-sync.md``.

Статьи придуманы для тестов. Сеть подменяется ``httpx.MockTransport``: заголовки и запрос
остаются настоящими — из коннектора SDK.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import httpx

from support.help.gateway import HelpGateway


def guide(**over: Any) -> dict[str, Any]:
    """Статья в форме ответа H-1: ``GuideRetrieve`` клиентского API плюс ``status``."""
    return {
        "id": str(uuid4()),
        "title": "Как подписать запись журнала",
        "content": "# Подпись\n\n1. Откройте запись\n2. Нажмите «Подписать»",
        "status": "ACTIVE",
        "category": {"id": str(uuid4()), "name": "Журналы", "order": 1, "translations": []},
        "tags": [{"id": str(uuid4()), "name": "подпись"}],
        "translations": [],
        "attachments": [],
        "related_guides": [],
        "ui_regex": None,
        "created_at": "2026-12-20T09:00:00+03:00",
    } | over


class FakeHelp:
    """Статьи по id; ``fail`` — код ответа на любой запрос; ``on_request`` — свой ответ."""

    def __init__(self) -> None:
        self.guides: dict[str, dict[str, Any]] = {}
        self.requests: list[httpx.Request] = []
        self.fail: int | None = None
        self.on_request: Callable[[httpx.Request], httpx.Response | None] | None = None

    def add(self, raw: dict[str, Any]) -> str:
        self.guides[raw["id"]] = raw
        return str(raw["id"])

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.on_request is not None:
            answer = self.on_request(request)
            if answer is not None:
                return answer
        if self.fail is not None:
            return httpx.Response(self.fail, json={"detail": "ошибка"})
        prefix = "/api/internal/v1/guides/guide/"
        path = request.url.path
        if path == prefix:
            return self._list(request)
        if path.startswith(prefix) and path.endswith("/"):
            found = self.guides.get(path[len(prefix) : -1])
            if found is not None:
                return httpx.Response(200, json=found)
        return httpx.Response(404, json={"detail": "Не найдено."})

    def _list(self, request: httpx.Request) -> httpx.Response:
        limit = int(request.url.params["limit"])
        offset = int(request.url.params["offset"])
        rows = [{"id": g["id"], "status": g["status"]} for g in self.guides.values()]
        page = rows[offset : offset + limit]
        more = offset + limit < len(rows)
        return httpx.Response(
            200, json={"count": len(rows), "next": "next" if more else None, "results": page}
        )

    def gateway(self, *args: Any, **kwargs: Any) -> HelpGateway:
        return HelpGateway(transport=httpx.MockTransport(self._handle), **kwargs)
