"""Подменный Core для тестов: отвечает по схемам OpenAPI Core 1.4.143 (internal v1), без сети.

Ответы содержат и поля, которые консоль не копирует (телефон, отчество, организации), — чтобы
тесты проверяли, что лишнее не попадает в копию.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import httpx

from support.core.gateway import CoreGateway

T0 = "2026-12-01T09:00:00.123456+03:00"


def company(**over: Any) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "api_client_id": None,
        "author_id": None,
        "name": "СК Монолит",
        "description": "",
        "type": "CUSTOMER",
        "email": "office@example.test",
        "phone": "+7 900 000-00-00",
        "address": "",
        "representative": "",
        "main_organization_id": None,
        "plugin": "base",
        "created_at": T0,
        "updated_at": T0,
        "partners": [],
    } | over


def organization(**over: Any) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "name": "ООО Монолит",
        "itn": "7701234567",
        "bank_details": [],
    } | over


def membership(company_id: str, **over: Any) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "company_id": company_id,
        "company_plugin": "base",
        "api_client_id": None,
        "organization_id": None,
        "department_id": None,
        "type": "USER",
        "post_id": None,
        "position": "Инженер ПТО",
        "is_contact_user": False,
        "is_approver": False,
        "has_full_access": True,
        "created_at": T0,
        "updated_at": T0,
        "company": {"id": company_id, "name": "СК Монолит", "plugin": "base"},
    } | over


def grant(module: str = "DISK", name: str = "Диск", **over: Any) -> dict[str, Any]:
    """Право пользователя по схеме ``RolePermissionSmallInternal``."""
    return {
        "id": str(uuid4()),
        "permission": {
            "id": str(uuid4()),
            "name": name,
            "alias": module.lower(),
            "module": module,
            "defaults": {},
            "created_at": T0,
            "updated_at": T0,
        },
        "read": True,
        "create": False,
        "update": False,
        "delete": False,
        "actions": None,
        "scope": "COMPANY",
    } | over


def user(*companies: str, **over: Any) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "full_name": "Петров Пётр Петрович",
        "first_name": "Пётр",
        "last_name": "Петров",
        "middle_name": "Петрович",
        "email": "petrov@example.test",
        "phone": "+7 900 111-11-11",
        "is_active": True,
        "is_staff": False,
        "is_superuser": False,
        "is_blocked": False,
        "created_at": T0,
        "company_users": [membership(c) for c in companies],
        "organization_users": [],
    } | over


@dataclass
class FakeCore:
    """Состояние Core и журнал запросов; ``fail`` — код ответа для всех запросов."""

    companies: dict[str, dict[str, Any]] = field(default_factory=dict)
    organizations: dict[str, dict[str, Any]] = field(default_factory=dict)
    users: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Права: (id пользователя, id компании) → строки ответа ``user/{id}/permissions/``.
    permissions: dict[tuple[str, str], list[Any]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    fail: int | None = None
    on_request: Callable[[httpx.Request], None] | None = None

    def add(self, kind: str, obj: dict[str, Any]) -> dict[str, Any]:
        getattr(self, kind)[obj["id"]] = obj
        return obj

    def gateway(self, deadline: float | None = None) -> CoreGateway:
        return CoreGateway(transport=httpx.MockTransport(self._handle), deadline=deadline)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.on_request:
            self.on_request(request)
        if self.fail:
            return httpx.Response(self.fail, json={"detail": "сбой"})
        parts = request.url.path.strip("/").split("/")  # api internal v1 core <kind> [id]
        kind, rest = parts[4], parts[5:]
        store = {"company": self.companies, "organization": self.organizations, "user": self.users}[
            kind
        ]
        if rest[1:] == ["permissions"]:
            rows = self.permissions.get((rest[0], request.url.params["company_id"]), [])
            return self._page(request, rows)
        if rest:
            found = store.get(rest[0])
            return httpx.Response(200, json=found) if found else httpx.Response(404, json={})
        if kind == "company":
            return httpx.Response(200, json=list(store.values()))
        return self._page(request, list(store.values()))

    def _page(self, request: httpx.Request, items: list[Any]) -> httpx.Response:
        limit = int(request.url.params["limit"])
        offset = int(request.url.params["offset"])
        page = items[offset : offset + limit]
        more = offset + limit < len(items)
        return httpx.Response(
            200,
            content=json.dumps(
                {
                    "count": len(items),
                    "next": "next" if more else None,
                    "previous": None,
                    "results": page,
                }
            ),
        )


def as_uuid(obj: dict[str, Any]) -> UUID:
    return UUID(obj["id"])
