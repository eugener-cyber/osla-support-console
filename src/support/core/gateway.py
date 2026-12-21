"""Шлюз к внутреннему API Core через коннекторы SDK.

Ответ Core разбирается строго: неожиданный тип поля — ``CoreContractError`` с именем поля, а не
молчаливое ``None``. Из ответа берётся только то, что нужно экранам консоли: телефоны, отчества,
организации пользователя и прочие персональные данные в консоль не попадают.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from time import monotonic
from typing import Any
from uuid import UUID

from asu_s_sdk.connectors.asu_s.core.company import AsuCoreCompanyConnector
from asu_s_sdk.connectors.asu_s.core.organization import AsuCoreOrganizationConnector
from asu_s_sdk.connectors.asu_s.core.user import AsuCoreUserConnector
from django.conf import settings

from support.asu_gateway import AsuGateway, ContractError, Fields, ServiceUnavailable

# Размер страницы при полном проходе по пользователям (core_sync).
USERS_PAGE_SIZE = 200
# Размер страницы при чтении прав пользователя.
PERMISSIONS_PAGE_SIZE = 100
_CRUD = ("read", "create", "update", "delete")


class CoreUnavailable(ServiceUnavailable):
    """Core не ответил или ответил ошибкой: копию менять нельзя, повторить позже."""


class CoreContractError(ContractError):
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


@dataclass(frozen=True, slots=True)
class CorePermission:
    """Право пользователя в компании (``RolePermission`` Core): включённые действия."""

    module: str
    name: str
    alias: str
    scope: str | None
    actions: tuple[str, ...]


def _permission(raw: object, index: int) -> CorePermission:
    """Разбор права; необязательные поля схемы: флаги — ``false``, ``scope`` — ``null``."""
    where = f"permissions[{index}]"
    row = Fields(CoreContractError, raw, where)
    row.uuid("id")
    perm = Fields(CoreContractError, row.raw.get("permission"), f"{where}.permission")
    enabled = [name for name in _CRUD if _optional_flag(row, name)]
    extra = row.raw.get("actions")
    if extra is not None:
        if not isinstance(extra, Mapping):
            raise CoreContractError(f"{where}.actions: ожидался объект")
        enabled += [str(name) for name, value in extra.items() if value is True]
    scope = row.raw.get("scope")
    if scope is not None and not isinstance(scope, str):
        raise CoreContractError(f"{where}.scope: ожидалась строка")
    return CorePermission(
        module=perm.text("module"),
        name=perm.text("name"),
        alias=perm.text("alias"),
        scope=scope,
        actions=tuple(enabled),
    )


def _optional_flag(row: Fields, name: str) -> bool:
    return False if row.raw.get(name) is None else row.flag(name)


def _company(raw: object) -> CoreCompany:
    f = Fields(CoreContractError, raw, "company")
    return CoreCompany(
        id=f.uuid("id"),
        name=f.text("name"),
        type=f.text("type"),
        main_organization_id=f.optional_uuid("main_organization_id"),
        created_at=f.moment("created_at"),
        updated_at=f.moment("updated_at"),
    )


def _membership(raw: object, index: int) -> CoreMembership:
    f = Fields(CoreContractError, raw, f"user.company_users[{index}]")
    return CoreMembership(
        id=f.uuid("id"),
        company_id=f.uuid("company_id"),
        type=f.text("type"),
        created_at=f.moment("created_at"),
        updated_at=f.moment("updated_at"),
    )


def _user(raw: object) -> CoreUser:
    f = Fields(CoreContractError, raw, "user")
    return CoreUser(
        id=f.uuid("id"),
        full_name=f.text("full_name"),
        email=f.text("email"),
        is_active=f.flag("is_active"),
        is_blocked=f.flag("is_blocked"),
        created_at=f.moment("created_at"),
        memberships=tuple(_membership(m, i) for i, m in enumerate(f.items("company_users"))),
    )


class CoreGateway(AsuGateway):
    """Чтение компаний, ИНН и пользователей из Core."""

    service = "Core"
    host_setting = "ASU_S_CORE_HOST"
    unavailable = CoreUnavailable

    def _companies(self) -> Any:
        # Core требует X-User-Id и для сервисных запросов: какой — задаёт ASU (письмо 15).
        return self._connector(
            AsuCoreCompanyConnector, headers={"X-User-Id": settings.CORE_SERVICE_USER_ID}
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
        return (
            None
            if raw is None
            else Fields(CoreContractError, raw, "organization").optional_text("itn") or None
        )

    def permissions(
        self, user_id: UUID, company_id: UUID, *, deadline: float
    ) -> list[CorePermission]:
        """Права пользователя в компании, все страницы.

        ``deadline`` — момент ``monotonic()``, после которого Core больше не вызываем:
        бюджет запроса консоли. Каждый вызов ограничен остатком бюджета; бюджет вышел —
        ``CoreUnavailable``. Пользователь не найден — пустой список.
        """
        found: list[CorePermission] = []
        offset = 0
        while True:
            left = deadline - monotonic()
            if left <= 0:
                raise CoreUnavailable("Core отвечает слишком долго: права не прочитаны")
            c = self._connector(AsuCoreUserConnector, timeout=min(self._timeout, left))
            raw = self._call(
                c,
                f"{c.v1_user_url}{user_id}/permissions/",
                {"company_id": str(company_id), "limit": PERMISSIONS_PAGE_SIZE, "offset": offset},
            )
            if raw is None:
                return found
            page = Fields(CoreContractError, raw, "permissions/")
            results = page.items("results")
            found += [_permission(item, offset + i) for i, item in enumerate(results)]
            offset += len(results)
            if not results or page.raw.get("next") is None:
                return found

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
            page = Fields(
                CoreContractError,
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
