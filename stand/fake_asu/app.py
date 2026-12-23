"""WSGI-заглушка служебных API ASU по снимку OpenAPI dev01 от 17.12.2026.

Сверено с операциями (docs/stand.md, раздел «Контракты»):
- ASU-S-CORE internal-v1 1.4.143: ``core/company/`` (массив, обязателен ``X-User-Id``),
  ``core/company/{id}/``, ``core/organization/{id}/``, ``core/user/`` (limit/offset, ``ids``),
  ``core/user/{id}/``, ``core/user/{id}/permissions/`` (``company_id``);
- ASU-S-CATALOG internal-v1 1.6.6: ``planning/production_calendar/``,
  ``planning/calendar_exception/`` (limit/offset, ``ids``, ``calendar_ids``, ``year_min``,
  ``year_max``, ``is_active``, ``country_code``);
- ASU-S-NOTIFICATION 2.3.15: ``notifications/`` и ``emails/`` — 201 или 422;
- ASU-S-HELP: внутреннего API в снимке нет. ``guides/guide/`` и ``guides/guide/{id}/`` —
  контракт H-1 и H-2, который консоль просит у ASU (docs/help-sync.md).

Как и в ASU, служебный токен ``Authorization: Token <fernet(ключ)>`` расшифровывается общим
ключом и сравнивается с ним; иначе 401. Отправленное копится в памяти (``/_stand/outbox/``) и
теряется при перезапуске заглушки.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any, Final
from urllib.parse import parse_qs, urlencode
from uuid import uuid4

from asu_s_sdk.utils.crypto import decrypt
from cryptography.fernet import InvalidToken

from stand.fake_asu import data
from stand.fake_asu.yandex import PREFIX as YANDEX
from stand.fake_asu.yandex import FakeYandex

Json = Any
StartResponse = Callable[[str, list[tuple[str, str]]], Any]

CORE: Final = "/api/internal/v1/core/"
CATALOG: Final = "/api/internal/v1/planning/"
NOTIFY: Final = "/api/internal/v1/"
HELP: Final = "/api/internal/v1/guides/"
DEFAULT_LIMIT: Final = 100
STATUS: Final = {200: "200 OK", 201: "201 Created", 302: "302 Found", 400: "400 Bad Request",
                 403: "403 Forbidden",
                 401: "401 Unauthorized", 404: "404 Not Found",
                 405: "405 Method Not Allowed", 422: "422 Unprocessable Entity"}  # fmt: skip


class Reply(Exception):
    def __init__(self, status: int, body: Json) -> None:
        self.status, self.body = status, body


class FakeAsu:
    """Заглушка с общим ключом стенда; ``outbox`` — что консоль «отправила» пользователям."""

    def __init__(
        self, secret_key: str, yandex_secret: str = "stand-secret", yandex_redirect: str = ""
    ) -> None:
        self.secret_key = secret_key
        self.outbox: list[dict[str, Any]] = []
        self.yandex = FakeYandex(yandex_secret, yandex_redirect)

    def __call__(self, environ: dict[str, Any], start_response: StartResponse) -> Iterable[bytes]:
        path = environ.get("PATH_INFO", "")
        if path == YANDEX or path.startswith(YANDEX + "/"):
            return self._yandex(environ, start_response)
        try:
            status, body = 200, self._route(environ)
        except Reply as reply:
            status, body = reply.status, reply.body
        if isinstance(body, tuple):
            status, body = body
        payload = json.dumps(body, ensure_ascii=False).encode()
        start_response(
            STATUS[status],
            [("Content-Type", "application/json"), ("Content-Length", str(len(payload)))],
        )
        return [payload]

    def _yandex(self, environ: dict[str, Any], start_response: StartResponse) -> Iterable[bytes]:
        # Яндекс-маршрутам служебный токен ASU не нужен (у них свои токены).
        query = {k: v[-1] for k, v in parse_qs(environ.get("QUERY_STRING", "")).items()}
        status, body, kind = self.yandex.handle(
            environ["REQUEST_METHOD"], environ["PATH_INFO"], query, environ
        )
        if kind == "redirect":
            start_response(STATUS[status], [("Location", body), ("Content-Length", "0")])
            return [b""]
        payload = (body if kind == "html" else json.dumps(body, ensure_ascii=False)).encode()
        content = "text/html; charset=utf-8" if kind == "html" else "application/json"
        start_response(
            STATUS[status], [("Content-Type", content), ("Content-Length", str(len(payload)))]
        )
        return [payload]

    # --- маршруты -----------------------------------------------------------------------

    def _route(self, environ: dict[str, Any]) -> Json:
        method, path = environ["REQUEST_METHOD"], environ.get("PATH_INFO", "")
        query = {k: v[-1] for k, v in parse_qs(environ.get("QUERY_STRING", "")).items()}
        if path == "/_stand/outbox/":
            return self.outbox
        self._authorize(environ)
        routes: list[tuple[str, str, Callable[..., Json]]] = [
            ("GET", CORE + r"company/", lambda: self._companies(environ)),
            ("GET", CORE + r"company/(?P<id>[^/]+)/", lambda id: self._company(environ, id)),
            ("GET", CORE + r"organization/(?P<id>[^/]+)/",
             lambda id: self._one(data.ORGANIZATIONS.get(id))),
            ("GET", CORE + r"user/", lambda: self._page(environ, query, data.USERS)),
            ("GET", CORE + r"user/(?P<id>[^/]+)/permissions/",
             lambda id: self._page(environ, query,
                                   data.permissions(id, query.get("company_id", "")))),
            ("GET", CORE + r"user/(?P<id>[^/]+)/",
             lambda id: self._one(next((u for u in data.USERS if u["id"] == id), None))),
            ("GET", CATALOG + r"production_calendar/",
             lambda: self._page(environ, query, self._calendars(query))),
            ("GET", CATALOG + r"calendar_exception/",
             lambda: self._page(environ, query, self._exceptions(query))),
            ("GET", HELP + r"guide/",
             lambda: self._page(environ, query, [
                 {"id": g["id"], "title": g["title"], "status": g["status"],
                  "created_at": g["created_at"]} for g in data.GUIDES])),
            ("GET", HELP + r"guide/(?P<id>[^/]+)/",
             lambda id: self._one(next((g for g in data.GUIDES if g["id"] == id), None))),
            ("POST", NOTIFY + r"notifications/", lambda: self._notify(environ, "in_app")),
            ("POST", NOTIFY + r"emails/", lambda: self._notify(environ, "email")),
        ]  # fmt: skip
        matched = False
        for verb, pattern, handler in routes:
            found = re.fullmatch(pattern, path)
            if found:
                matched = True
                if verb == method:
                    return handler(**found.groupdict())
        raise Reply(405, {"detail": "Метод не разрешён"}) if matched else _not_found()

    def _authorize(self, environ: dict[str, Any]) -> None:
        header = environ.get("HTTP_AUTHORIZATION", "")
        if not header.startswith("Token "):
            raise Reply(401, {"detail": "Учетные данные не были предоставлены."})
        try:
            valid = (
                decrypt(header.removeprefix("Token ").strip(), self.secret_key) == self.secret_key
            )
        except InvalidToken, ValueError:
            valid = False
        if not valid:
            raise Reply(401, {"detail": "Invalid token"})

    # --- Core ---------------------------------------------------------------------------

    @staticmethod
    def _service_user(environ: dict[str, Any]) -> None:
        if not environ.get("HTTP_X_USER_ID"):
            raise Reply(400, {"detail": "Не передан заголовок X-User-Id"})

    def _companies(self, environ: dict[str, Any]) -> Json:
        self._service_user(environ)
        return list(data.COMPANIES.values())

    def _company(self, environ: dict[str, Any], company_id: str) -> Json:
        self._service_user(environ)
        return self._one(data.COMPANIES.get(company_id))

    @staticmethod
    def _one(item: dict[str, Any] | None) -> Json:
        if item is None:
            raise _not_found()
        return item

    # --- CATALOG ------------------------------------------------------------------------

    @staticmethod
    def _calendars(query: dict[str, str]) -> list[dict[str, Any]]:
        rows = data.CALENDARS
        if "year_min" in query:
            rows = [r for r in rows if r["year"] >= int(query["year_min"])]
        if "year_max" in query:
            rows = [r for r in rows if r["year"] <= int(query["year_max"])]
        if "is_active" in query:
            rows = [r for r in rows if r["is_active"] == (query["is_active"] == "true")]
        if "country_code" in query:
            rows = [r for r in rows if r["country_code"] == query["country_code"]]
        return rows

    @staticmethod
    def _exceptions(query: dict[str, str]) -> list[dict[str, Any]]:
        rows = data.EXCEPTIONS
        if "calendar_ids" in query:
            wanted = set(query["calendar_ids"].split(","))
            rows = [r for r in rows if r["calendar_id"] in wanted]
        return rows

    # --- общее ----------------------------------------------------------------------------

    @staticmethod
    def _page(environ: dict[str, Any], query: dict[str, str], rows: list[Any]) -> Json:
        if "ids" in query:
            wanted = set(query["ids"].split(","))
            rows = [r for r in rows if r["id"] in wanted]
        try:
            limit = int(query.get("limit", DEFAULT_LIMIT))
            offset = int(query.get("offset", 0))
        except ValueError:
            raise Reply(400, {"detail": "limit и offset — целые числа"}) from None
        url = f"http://{environ.get('HTTP_HOST', 'fake-asu')}{environ['PATH_INFO']}"

        def link(at: int) -> str:
            return f"{url}?{urlencode({**query, 'limit': limit, 'offset': at})}"

        return {
            "count": len(rows),
            "next": link(offset + limit) if offset + limit < len(rows) else None,
            "previous": link(max(offset - limit, 0)) if offset > 0 else None,
            "results": rows[offset : offset + limit],
        }

    # --- NOTIFICATIONS ----------------------------------------------------------------------

    def _notify(self, environ: dict[str, Any], channel: str) -> Json:
        length = int(environ.get("CONTENT_LENGTH") or 0)
        try:
            body = json.loads(environ["wsgi.input"].read(length) or b"null")
        except ValueError:
            body = None
        required = ("recipient_id", "title") if channel == "in_app" else ("email", "title")
        missing = [f for f in required if not isinstance(body, dict) or not body.get(f)]
        if missing:
            raise Reply(422, {"detail": [
                {"loc": ["body", f], "msg": "Field required", "type": "missing"} for f in missing
            ]})  # fmt: skip
        now = datetime.now(UTC).isoformat()
        sent = {"id": str(uuid4()), "channel": channel, "created_at": now, **body}
        self.outbox.append(sent)
        common = {"id": sent["id"], "title": body["title"], "message": body.get("message") or "",
                  "data": body.get("data") or {}, "company_plugin": "base",
                  "created_at": now, "updated_at": now}  # fmt: skip
        if channel == "in_app":
            return 201, {**common, "user_id": body["recipient_id"],
                         "severity": body.get("severity", "LOW"),
                         "channels": body.get("channels") or ["IN_APP"], "status": "SENT",
                         "read_at": None, "deleted_at": None}  # fmt: skip
        return 201, {**common, "email": body["email"], "status": "SENT", "error": "",
                     "sent_at": now}  # fmt: skip


def _not_found() -> Reply:
    return Reply(404, {"detail": "Страница не найдена."})
