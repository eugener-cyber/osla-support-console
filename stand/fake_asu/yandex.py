"""Заглушка Яндекс ID и каталога Яндекс 360 для входа сотрудников на стенде (#76).

Маршруты под ``/ya`` в той же WSGI-заглушке; служебный токен ASU им не нужен, а токен
Яндекса не открывает пути ASU. Контракт — ADR-0002 «Реализация»: authorize с PKCE S256,
``/token`` (form), ``/info`` с ``OAuth <token>``, каталог ``offset``/``limit``.
"""

from __future__ import annotations

import base64
import hashlib
import html
import re
import secrets
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import parse_qs, urlencode

PREFIX: Final = "/ya"
STAND_CLIENT_ID: Final = "stand-client"
STAND_360_TOKEN: Final = "stand-360-token"
ORG_ID: Final = "1"
DOMAIN: Final = "osla-stand.example"


@dataclass(frozen=True, slots=True)
class Account:
    """Аккаунт Яндекса на стенде; ``staff_role`` — кого из него заводит ``seed_staff``."""

    uid: str
    login: str
    name: str
    note: str
    staff_role: str | None = None
    in_org: bool = True
    enabled: bool = True
    has_2fa: bool = True
    blocked_in_console: bool = False

    @property
    def email(self) -> str:
        return f"{self.login}@{DOMAIN}"


ACCOUNTS: Final = (
    Account("1130000000000001", "lead", "Руководитель Лидия", "руководитель", "lead"),
    Account("1130000000000002", "operator1", "Оператор Ольга", "оператор", "operator"),
    Account("1130000000000003", "operator2", "Оператор Олег", "оператор", "operator"),
    Account("1130000000000004", "engineer", "Инженер Игорь", "инженер L3", "engineer"),
    Account("1130000000000005", "auditor", "Аудитор Алла", "аудитор ИБ", "auditor"),
    Account("1130000000000006", "admin", "Администратор Артём", "администратор", "admin"),
    Account("1130000000000011", "sales", "Менеджер продаж Мария", "менеджер продаж", "sales"),
    Account("1130000000000012", "commercial", "Коммерческий специалист Кира",
            "коммерческий специалист", "commercial"),
    Account("1130000000000007", "no2fa", "Без Второго Фактора", "отказ: нет 2FA", "operator",
            has_2fa=False),
    Account("1130000000000008", "fired", "Уволенный Фёдор", "отказ: заблокирован в 360",
            "operator", enabled=False),
    Account("1130000000000009", "blocked", "Заблокированный Борис",
            "отказ: заблокирован в SupDesk", "operator", blocked_in_console=True),
    # Личный аккаунт с логином сотрудника: в каталоге организации его uid нет.
    Account("2000000000000002", "operator1", "Личный Аккаунт", "отказ: личный аккаунт",
            in_org=False),
    Account("1130000000000010", "stranger", "Посторонний Павел", "отказ: не сотрудник SupDesk"),
)  # fmt: skip


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class FakeYandex:
    """Состояние заглушки: выданные коды и токены живут в памяти процесса."""

    def __init__(self, client_secret: str, redirect_uri: str) -> None:
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.codes: dict[str, tuple[Account, str]] = {}
        self.tokens: dict[str, Account] = {}

    def handle(
        self, method: str, path: str, query: dict[str, str], environ: dict[str, Any]
    ) -> tuple[int, Any, str]:
        """Ответ ``(статус, тело, тип)``; тип ``html``, ``json`` или ``redirect``."""
        route = path.removeprefix(PREFIX)
        if route == "/authorize" and method == "GET":
            return self._authorize(query)
        if route == "/token" and method == "POST":
            return self._token(environ)
        if route == "/info" and method == "GET":
            return self._info(environ)
        if re.fullmatch(r"/v1/directory/organizations/[^/]+/users", route) and method == "GET":
            return self._directory(route, query, environ)
        return 404, {"error": "not_found"}, "json"

    # --- OAuth -------------------------------------------------------------------------

    def _authorize(self, query: dict[str, str]) -> tuple[int, Any, str]:
        required = ("client_id", "redirect_uri", "state", "code_challenge")
        if query.get("client_id") != STAND_CLIENT_ID or not all(query.get(k) for k in required):
            return 400, {"error": "invalid_request"}, "json"
        if query["redirect_uri"] != self.redirect_uri:  # как настоящий Яндекс (ревью #77)
            return 400, {"error": "invalid_request", "error_description": "redirect_uri"}, "json"
        if query.get("code_challenge_method") != "S256":
            return 400, {"error": "invalid_request", "error_description": "нужен S256"}, "json"
        uid = query.get("as")
        account = next((a for a in ACCOUNTS if a.uid == uid), None)
        if account is None:
            return 200, self._chooser(query), "html"
        code = secrets.token_urlsafe(16)
        self.codes[code] = (account, query["code_challenge"])
        target = f"{query['redirect_uri']}?{urlencode({'code': code, 'state': query['state']})}"
        return 302, target, "redirect"

    @staticmethod
    def _chooser(query: dict[str, str]) -> str:
        rows = "".join(
            f'<li><a href="?{html.escape(urlencode({**query, "as": a.uid}))}">'
            f"{html.escape(a.name)}</a> — {html.escape(a.email)}, {html.escape(a.note)}</li>"
            for a in ACCOUNTS
        )
        return (
            '<!doctype html><meta charset="utf-8"><title>Стенд: вход через Яндекс</title>'
            "<h1>Заглушка Яндекс ID — войти как…</h1>"
            f"<p>Только для внутреннего стенда OSLA. Аккаунты выдуманные.</p><ul>{rows}</ul>"
        )

    def _token(self, environ: dict[str, Any]) -> tuple[int, Any, str]:
        length = int(environ.get("CONTENT_LENGTH") or 0)
        form = {k: v[-1] for k, v in parse_qs(environ["wsgi.input"].read(length).decode()).items()}
        issued = self.codes.pop(form.get("code", ""), None)  # код одноразовый
        valid = (
            issued is not None
            and form.get("grant_type") == "authorization_code"
            and form.get("client_id") == STAND_CLIENT_ID
            and form.get("client_secret") == self.client_secret
            and _challenge(form.get("code_verifier", "")) == issued[1]
        )
        if not valid or issued is None:
            return 400, {"error": "invalid_grant"}, "json"
        token = secrets.token_urlsafe(24)
        self.tokens[token] = issued[0]
        return 200, {"access_token": token, "token_type": "bearer", "expires_in": 3600}, "json"

    def _info(self, environ: dict[str, Any]) -> tuple[int, Any, str]:
        token = environ.get("HTTP_AUTHORIZATION", "").removeprefix("OAuth ").strip()
        account = self.tokens.get(token)
        if account is None:
            return 401, {"error": "unauthorized"}, "json"
        return 200, {"id": account.uid, "login": account.login, "default_email": account.email,
                     "real_name": account.name}, "json"  # fmt: skip

    # --- каталог 360 ---------------------------------------------------------------------

    def _directory(
        self, route: str, query: dict[str, str], environ: dict[str, Any]
    ) -> tuple[int, Any, str]:
        if environ.get("HTTP_AUTHORIZATION") != f"OAuth {STAND_360_TOKEN}":
            return 403, {"code": "forbidden"}, "json"
        if route.split("/")[4] != ORG_ID:
            return 404, {"code": "not_found"}, "json"
        try:
            limit, offset = int(query.get("limit", 100)), int(query.get("offset", 0))
        except ValueError:
            return 422, {"code": "invalid"}, "json"
        members = [a for a in ACCOUNTS if a.in_org]
        items = [
            {"id": a.uid, "nickname": a.login, "email": a.email, "is_enabled": a.enabled,
             "is_2fa_enabled": a.has_2fa}
            for a in members[offset : offset + limit]
        ]  # fmt: skip
        return (
            200,
            {"limit": limit, "offset": offset, "total": len(members), "items": items},
            "json",
        )
