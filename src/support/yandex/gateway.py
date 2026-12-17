"""Шлюзы к Яндекс ID (OAuth с PKCE, профиль) и к каталогу сотрудников Яндекс 360.

Факты API (документация Яндекса, 17.12.2026), подробнее — ADR-0002:
- ``oauth.yandex.ru/authorize`` и ``/token`` — code flow с ``code_challenge`` S256;
- ``login.yandex.ru/info?format=json`` с ``Authorization: OAuth <token>``;
- ``cloud-api.yandex.net/v1/directory/organizations/{org_id}/users`` — ``offset``/``limit``,
  ответ ``{limit, offset, total, items}``, у сотрудника ``id``, ``is_enabled``,
  ``is_2fa_enabled``. Метода «один сотрудник» на этом хосте нет.

Хосты — из настроек: на стенде их подменяет заглушка. Токены нигде не сохраняются и не
пишутся в журнал.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Final, Self
from urllib.parse import urlencode

import httpx
from django.conf import settings

from support.asu_gateway import ContractError, Fields

PAGE_SIZE: Final = 100


class YandexUnavailable(RuntimeError):
    """Яндекс не ответил или ответил ошибкой (сеть, 401, 403, 5xx)."""


class YandexRefused(RuntimeError):
    """Яндекс отказал в обмене кода: код просрочен, подменён или уже использован."""


class YandexContractError(ContractError):
    """Ответ Яндекса не совпал с ожидаемой формой."""


@dataclass(frozen=True, slots=True)
class Pkce:
    """Пара PKCE: ``verifier`` остаётся в сессии, ``challenge`` уходит в Яндекс."""

    verifier: str
    challenge: str

    @classmethod
    def new(cls) -> Pkce:
        verifier = secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        return cls(verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii"))


@dataclass(frozen=True, slots=True)
class Profile:
    uid: str
    login: str
    email: str | None


@dataclass(frozen=True, slots=True)
class OrgUser:
    uid: str
    is_enabled: bool
    has_2fa: bool


def _uid(raw: object, where: str) -> str:
    # Яндекс отдаёт id то строкой, то числом (uint64); храним строкой.
    if isinstance(raw, bool) or not isinstance(raw, (str, int)) or not str(raw).strip():
        raise YandexContractError(f"{where}.id: ожидался идентификатор")
    return str(raw).strip()


class _Http:
    def __init__(self, *, transport: httpx.BaseTransport | None = None, timeout: int = 15) -> None:
        self._client = httpx.Client(transport=transport, timeout=timeout)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _send(self, request: httpx.Request) -> httpx.Response:
        try:
            response = self._client.send(request)
        except httpx.HTTPError as exc:
            raise YandexUnavailable(f"Яндекс недоступен: {request.url.path}") from exc
        if response.status_code >= 400:
            raise YandexUnavailable(f"Яндекс ответил {response.status_code}: {request.url.path}")
        return response

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise YandexContractError(f"Яндекс ответил не JSON: {response.url.path}") from exc


class YandexIdGateway(_Http):
    """Вход через Яндекс ID: адрес авторизации, обмен кода, профиль."""

    def authorize_url(self, state: str, pkce: Pkce) -> str:
        query = {
            "response_type": "code",
            "client_id": settings.YANDEX_CLIENT_ID,
            "redirect_uri": settings.YANDEX_REDIRECT_URI,
            "state": state,
            "code_challenge": pkce.challenge,
            "code_challenge_method": "S256",
            "force_confirm": "no",
        }
        return f"{settings.YANDEX_OAUTH_HOST}/authorize?{urlencode(query)}"

    def exchange(self, code: str, verifier: str) -> str:
        """Код авторизации → access token (только в памяти запроса)."""
        request = self._client.build_request(
            "POST",
            f"{settings.YANDEX_OAUTH_HOST}/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "client_id": settings.YANDEX_CLIENT_ID,
                "client_secret": settings.YANDEX_CLIENT_SECRET,
            },
        )
        try:
            response = self._client.send(request)
        except httpx.HTTPError as exc:
            raise YandexUnavailable("Яндекс недоступен: /token") from exc
        if response.status_code == 400:
            raise YandexRefused("Яндекс отклонил код авторизации")
        if response.status_code >= 400:
            raise YandexUnavailable(f"Яндекс ответил {response.status_code}: /token")
        return Fields(YandexContractError, self._json(response), "token").text("access_token")

    def profile(self, token: str) -> Profile:
        request = self._client.build_request(
            "GET",
            f"{settings.YANDEX_LOGIN_HOST}/info",
            params={"format": "json"},
            headers={"Authorization": f"OAuth {token}"},
        )
        raw = self._json(self._send(request))
        f = Fields(YandexContractError, raw, "info")
        # default_email приходит только с доступом «адрес почты»: его может не быть.
        email = f.raw.get("default_email")
        return Profile(
            _uid(f.raw.get("id"), "info"),
            f.text("login"),
            email if isinstance(email, str) and email else None,
        )


class Yandex360Gateway(_Http):
    """Каталог сотрудников организации OSLA в Яндекс 360 (право ``directory:read_users``)."""

    def users(self, page_size: int = PAGE_SIZE) -> Iterator[OrgUser]:
        """Все сотрудники организации, постранично. Оборванный список — ``YandexContractError``."""
        url = (
            f"{settings.YANDEX_360_HOST}/v1/directory/organizations/"
            f"{settings.YANDEX_360_ORG_ID}/users"
        )
        offset = seen = 0
        while True:
            request = self._client.build_request(
                "GET",
                url,
                params={"limit": page_size, "offset": offset},
                headers={"Authorization": f"OAuth {settings.YANDEX_360_TOKEN}"},
            )
            page = Fields(YandexContractError, self._json(self._send(request)), "users")
            total = page.raw.get("total")
            if isinstance(total, bool) or not isinstance(total, int) or total < 0:
                raise YandexContractError("users.total: ожидалось целое ≥ 0")
            items = page.items("items")
            for index, item in enumerate(items):
                f = Fields(YandexContractError, item, f"users.items[{index}]")
                yield OrgUser(
                    _uid(f.raw.get("id"), f.where), f.flag("is_enabled"), f.flag("is_2fa_enabled")
                )
            seen += len(items)
            offset += len(items)
            if seen >= total:
                return
            if not items:
                raise YandexContractError(f"users: получено {seen} из {total}")

    def find(self, uid: str) -> OrgUser | None:
        """Сотрудник организации с этим id или ``None`` (личный или чужой аккаунт)."""
        return next((user for user in self.users() if user.uid == uid), None)
