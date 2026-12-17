"""Шлюз к внутреннему API Core через коннекторы SDK.

Ответ Core разбирается строго: неожиданный тип поля — ``CoreContractError`` с именем поля, а не
молчаливое ``None``. Из ответа берётся только то, что нужно экранам консоли: телефоны, отчества,
организации пользователя и прочие персональные данные в консоль не попадают.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx
from asu_s_sdk.connectors.asu_s.core.company import AsuCoreCompanyConnector
from asu_s_sdk.connectors.asu_s.core.organization import AsuCoreOrganizationConnector
from asu_s_sdk.connectors.asu_s.core.user import AsuCoreUserConnector
from django.conf import settings

# Размер страницы при полном проходе по пользователям (core_sync).
USERS_PAGE_SIZE = 200


class CoreUnavailable(RuntimeError):
    """Core не ответил или ответил ошибкой: копию менять нельзя, повторить позже."""


class CoreContractError(Exception):
    """Ответ Core не совпал с ожидаемой схемой."""


@dataclass(frozen=True, slots=True)
class CoreCompany:
    id: UUID
    name: str
    type: str
    main_organization_id: UUID | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class CoreMembership:
    """Членство пользователя в компании (``CompanyUser`` Core)."""

    id: UUID
    company_id: UUID
    type: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class CoreUser:
    id: UUID
    full_name: str
    email: str
    is_active: bool
    is_blocked: bool
    created_at: datetime
    memberships: tuple[CoreMembership, ...]


class _Fields:
    """Строгое чтение полей объекта ответа; ``where`` — путь для сообщения об ошибке."""

    def __init__(self, raw: object, where: str) -> None:
        if not isinstance(raw, Mapping):
            raise CoreContractError(f"{where}: ожидался объект")
        self.raw, self.where = raw, where

    def _get(self, name: str) -> object:
        if name not in self.raw:
            raise CoreContractError(f"{self.where}.{name}: поле отсутствует")
        return self.raw[name]

    def text(self, name: str) -> str:
        value = self._get(name)
        if not isinstance(value, str):
            raise CoreContractError(f"{self.where}.{name}: ожидалась строка")
        return value

    def optional_text(self, name: str) -> str | None:
        return None if self._get(name) is None else self.text(name)

    def flag(self, name: str) -> bool:
        value = self._get(name)
        if not isinstance(value, bool):
            raise CoreContractError(f"{self.where}.{name}: ожидалось true/false")
        return value

    def uuid(self, name: str) -> UUID:
        try:
            return UUID(self.text(name))
        except ValueError:
            raise CoreContractError(f"{self.where}.{name}: ожидался UUID") from None

    def optional_uuid(self, name: str) -> UUID | None:
        return None if self._get(name) is None else self.uuid(name)

    def moment(self, name: str) -> datetime:
        try:
            value = datetime.fromisoformat(self.text(name))
        except ValueError:
            raise CoreContractError(f"{self.where}.{name}: ожидалась дата ISO 8601") from None
        if value.utcoffset() is None:
            raise CoreContractError(f"{self.where}.{name}: дата без часового пояса")
        return value

    def items(self, name: str) -> list[object]:
        value = self._get(name)
        if not isinstance(value, list):
            raise CoreContractError(f"{self.where}.{name}: ожидался список")
        return value


def _company(raw: object) -> CoreCompany:
    f = _Fields(raw, "company")
    return CoreCompany(
        id=f.uuid("id"),
        name=f.text("name"),
        type=f.text("type"),
        main_organization_id=f.optional_uuid("main_organization_id"),
        created_at=f.moment("created_at"),
        updated_at=f.moment("updated_at"),
    )


def _membership(raw: object, index: int) -> CoreMembership:
    f = _Fields(raw, f"user.company_users[{index}]")
    return CoreMembership(
        id=f.uuid("id"),
        company_id=f.uuid("company_id"),
        type=f.text("type"),
        created_at=f.moment("created_at"),
        updated_at=f.moment("updated_at"),
    )


def _user(raw: object) -> CoreUser:
    f = _Fields(raw, "user")
    return CoreUser(
        id=f.uuid("id"),
        full_name=f.text("full_name"),
        email=f.text("email"),
        is_active=f.flag("is_active"),
        is_blocked=f.flag("is_blocked"),
        created_at=f.moment("created_at"),
        memberships=tuple(_membership(m, i) for i, m in enumerate(f.items("company_users"))),
    )


class CoreGateway:
    """Чтение компаний, ИНН и пользователей из Core.

    ``transport`` подменяет сеть в тестах (``httpx.MockTransport``); заголовки и запрос
    остаются настоящими — из SDK.
    """

    def __init__(self, *, transport: httpx.BaseTransport | None = None, timeout: int = 30) -> None:
        self._transport, self._timeout = transport, timeout

    def _connector(self, kind: Any, **headers: str) -> Any:
        connector = kind(max_retries=0, timeout=self._timeout)
        options = connector.client_options  # тот же словарь использует транспорт SDK
        options["base_url"] = settings.ASU_S_CORE_HOST
        # SDK не умеет передать свой заголовок в get(): headers уходит в запрос дважды.
        options["headers"] = {**options["headers"], **headers}
        if self._transport is not None:
            options["transport"] = self._transport
        return connector

    @staticmethod
    def _call(connector: Any, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        """Код ответа проверяется здесь: транспорт SDK 0.3.19 отдаёт 422 и 5xx как успешный
        ответ, а 4xx повторяет. Повторы SDK отключены (``max_retries=0``) — повтор решает
        вызывающий: задача Celery или команда."""
        try:
            response = connector.get(endpoint=endpoint, params=params)
        except httpx.HTTPStatusError as exc:
            response = exc.response
        except httpx.RequestError as exc:
            raise CoreUnavailable(f"Core недоступен: {endpoint}") from exc
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise CoreUnavailable(f"Core ответил {response.status_code}: {endpoint}")
        try:
            return response.json()
        except ValueError as exc:
            raise CoreUnavailable(f"Core ответил не JSON: {endpoint}") from exc

    def _companies(self) -> Any:
        # Core требует X-User-Id и для сервисных запросов: какой — задаёт ASU (письмо 15).
        return self._connector(
            AsuCoreCompanyConnector, **{"X-User-Id": settings.CORE_SERVICE_USER_ID}
        )

    def company(self, company_id: UUID) -> CoreCompany | None:
        c = self._companies()
        raw = self._call(c, f"{c.v1_company_url}{company_id}/")
        return None if raw is None else _company(raw)

    def companies(self) -> list[CoreCompany]:
        """Все компании: ``company/`` отдаёт массив без пагинации."""
        c = self._companies()
        raw = self._call(c, c.v1_company_url)
        if not isinstance(raw, list):
            raise CoreContractError("company/: ожидался массив")
        return [_company(item) for item in raw]

    def inn(self, organization_id: UUID) -> str | None:
        c = self._connector(AsuCoreOrganizationConnector)
        raw = self._call(c, f"{c.v1_organization_url}{organization_id}/")
        return None if raw is None else _Fields(raw, "organization").optional_text("itn") or None

    def user(self, user_id: UUID) -> CoreUser | None:
        c = self._connector(AsuCoreUserConnector)
        raw = self._call(c, f"{c.v1_user_url}{user_id}/")
        return None if raw is None else _user(raw)

    def users(self, page_size: int | None = None) -> Iterator[CoreUser]:
        """Все пользователи Core постранично.

        Полный проход — пока у ``user/`` нет фильтра по компании (C2, задача WP4b). Когда фильтр
        появится, проход заменяется запросом по компаниям консоли.
        """
        c = self._connector(AsuCoreUserConnector)
        limit = page_size or USERS_PAGE_SIZE
        offset = 0
        while True:
            page = _Fields(
                self._call(
                    c,
                    c.v1_user_url,
                    {"limit": limit, "offset": offset, "ordering": "created_at"},
                ),
                "user/",
            )
            results = page.items("results")
            yield from (_user(item) for item in results)
            offset += len(results)
            if not results or page.raw.get("next") is None:
                return
