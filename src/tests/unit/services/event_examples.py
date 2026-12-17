"""Примеры событий для тестов разбора и для сверки с приватным контрактом.

``VALID`` — по одному корректному событию каждого типа. ``INVALID`` — события, которые контракт
обязан отклонить: ``(название, тип, data, поле с ошибкой, причина)``. Те же примеры прогоняет
``scripts/check_contract.py`` через приватные JSON Schema.
"""

from __future__ import annotations

from typing import Final

EVENT_ID: Final = "3f2c1a9e-8b7d-4c6e-9f1a-2b3c4d5e6f70"
USER_ID: Final = "0b8e7f6a-1c2d-4e3f-8a9b-0c1d2e3f4a5b"
COMPANY_ID: Final = "7d6c5b4a-3e2f-4a1b-9c8d-7e6f5a4b3c2d"
OBJECT_ID: Final = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
REQUEST_ID: Final = "9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c6b"
OCCURRED_AT: Final = "2026-12-16T10:15:00+03:00"

_COMMON: Final[dict[str, object]] = {
    "schema_version": "1",
    "event_id": EVENT_ID,
    "occurred_at": OCCURRED_AT,
}

VALID: Final[dict[str, dict[str, object]]] = {
    "user_login": {
        **_COMMON,
        "user_id": USER_ID,
        "company_id": COMPANY_ID,
        "method": "oidc",
        "platform": "web",
        "app_version": "1.4.142",
        "browser": "chrome-131",
        "os": "windows-11",
    },
    "user_logout": {**_COMMON, "user_id": USER_ID, "company_id": COMPANY_ID, "platform": "mobile"},
    "screen_viewed": {
        **_COMMON,
        "user_id": USER_ID,
        "company_id": COMPANY_ID,
        "screen": "disk.files",
        "platform": "web",
    },
    "scenario_step": {
        **_COMMON,
        "user_id": USER_ID,
        "company_id": COMPANY_ID,
        "scenario": "disk",
        "step": "upload_file",
        "status": "started",
        "platform": "web",
    },
    "entity_changed": {
        **_COMMON,
        "source": "CORE",
        "model": "UserInvite",
        "action": "updated",
        "object_id": OBJECT_ID,
        "company_id": COMPANY_ID,
        "actor_user_id": None,
        "user_id": None,
    },
    "permission_denied": {
        **_COMMON,
        "user_id": USER_ID,
        "company_id": COMPANY_ID,
        "permission_alias": "approvals.process",
        "operation": "action",
        "action_name": "start",
        "module": "APPROVALS",
        "route": "/api/v1/approvals/process/{id}/start/",
        "request_id": REQUEST_ID,
    },
    "action_failed": {
        **_COMMON,
        "user_id": None,
        "company_id": None,
        "module": "DISK",
        "object_type": "file",
        "object_id": OBJECT_ID,
        "http_status": 500,
        "error_code": "server_error",
        "route": "/api/v1/disk/file/{id}/",
        "request_id": REQUEST_ID,
    },
    "client_error": {
        **_COMMON,
        "user_id": USER_ID,
        "company_id": COMPANY_ID,
        "screen": "disk.upload",
        "action": "upload_file",
        "kind": "upload_failed",
        "request_id": None,
        "platform": "web",
    },
}


def _with(event_type: str, **changes: object) -> dict[str, object]:
    return {**VALID[event_type], **changes}


def _without(event_type: str, field: str) -> dict[str, object]:
    return {key: value for key, value in VALID[event_type].items() if key != field}


INVALID: Final[list[tuple[str, str, dict[str, object], str, str]]] = [
    # Объект и устройство (контракт от 16.12).
    (
        "нет object_id",
        "action_failed",
        _without("action_failed", "object_id"),
        "object_id",
        "обязательное поле отсутствует",
    ),
    (
        "object_id не UUID",
        "action_failed",
        _with("action_failed", object_id="5531"),
        "object_id",
        "недопустимый формат",
    ),
    (
        "browser с пробелом",
        "user_login",
        _with("user_login", browser="Chrome 131"),
        "browser",
        "недопустимый формат",
    ),
    (
        "browser null",
        "user_login",
        _with("user_login", browser=None),
        "browser",
        "ожидается строка",
    ),
    (
        "os с заглавными",
        "user_login",
        _with("user_login", os="Windows-11"),
        "os",
        "недопустимый формат",
    ),
    ("os null", "user_login", _with("user_login", os=None), "os", "ожидается строка"),
    # Общие поля.
    (
        "лишнее поле с содержимым",
        "screen_viewed",
        _with("screen_viewed", url="/disk?q=отчёт"),
        "url",
        "поле не предусмотрено контрактом",
    ),
    (
        "нет обязательного поля",
        "user_login",
        _without("user_login", "method"),
        "method",
        "обязательное поле отсутствует",
    ),
    (
        "нет event_id",
        "user_logout",
        _without("user_logout", "event_id"),
        "event_id",
        "обязательное поле отсутствует",
    ),
    (
        "event_id не UUID",
        "user_logout",
        _with("user_logout", event_id="42"),
        "event_id",
        "недопустимый формат",
    ),
    (
        "UUID в верхнем регистре",
        "user_logout",
        _with("user_logout", user_id=USER_ID.upper()),
        "user_id",
        "недопустимый формат",
    ),
    (
        "версия схемы",
        "user_logout",
        _with("user_logout", schema_version="2"),
        "schema_version",
        "ожидается «1»",
    ),
    (
        "дата без времени",
        "user_logout",
        _with("user_logout", occurred_at="2026-12-16"),
        "occurred_at",
        "недопустимый формат",
    ),
    (
        "время без пояса",
        "user_logout",
        _with("user_logout", occurred_at="2026-12-16T10:00:00"),
        "occurred_at",
        "нет часового пояса",
    ),
    (
        "не дата",
        "user_logout",
        _with("user_logout", occurred_at="not-a-date"),
        "occurred_at",
        "недопустимый формат",
    ),
    (
        "дата через пробел",
        "user_logout",
        _with("user_logout", occurred_at="2026-12-16 10:00:00+03:00"),
        "occurred_at",
        "недопустимый формат",
    ),
    (
        "несуществующая дата",
        "user_logout",
        _with("user_logout", occurred_at="2026-02-30T10:00:00Z"),
        "occurred_at",
        "некорректная дата",
    ),
    (
        "не-ASCII цифры в дате",
        "user_logout",
        _with("user_logout", occurred_at="٢٠٢٦-12-16T10:00:00Z"),
        "occurred_at",
        "недопустимый формат",
    ),
    (
        "7 знаков дробной части секунды",
        "user_logout",
        _with("user_logout", occurred_at="2026-12-16T10:00:00.1234567Z"),
        "occurred_at",
        "недопустимый формат",
    ),
    # Перечисления.
    (
        "неизвестная платформа",
        "user_logout",
        _with("user_logout", platform="desktop"),
        "platform",
        "недопустимое значение",
    ),
    (
        "abandoned не предусмотрен",
        "scenario_step",
        _with("scenario_step", status="abandoned"),
        "status",
        "недопустимое значение",
    ),
    (
        "сценарий вне ТЗ",
        "scenario_step",
        _with("scenario_step", scenario="billing"),
        "scenario",
        "недопустимое значение",
    ),
    (
        "членство без пользователя",
        "entity_changed",
        _with("entity_changed", model="CompanyUser"),
        "user_id",
        "обязателен для CompanyUser",
    ),
    (
        "роль без пользователя",
        "entity_changed",
        _with("entity_changed", model="CompanyUserRole"),
        "user_id",
        "обязателен для CompanyUserRole",
    ),
    (
        "модель вне перечня",
        "entity_changed",
        _with("entity_changed", model="User"),
        "model",
        "недопустимое значение",
    ),
    (
        "kind redirected",
        "client_error",
        _with("client_error", kind="redirected"),
        "kind",
        "недопустимое значение",
    ),
    # Строки без свободного текста.
    (
        "кириллица в screen",
        "screen_viewed",
        _with("screen_viewed", screen="диск"),
        "screen",
        "недопустимый формат",
    ),
    (
        "пробел в step",
        "scenario_step",
        _with("scenario_step", step="upload file"),
        "step",
        "недопустимый формат",
    ),
    (
        "email в action",
        "client_error",
        _with("client_error", action="ivan@example.ru"),
        "action",
        "недопустимый формат",
    ),
    (
        "query в route",
        "action_failed",
        _with("action_failed", route="/api/v1/disk/file/?search=x"),
        "route",
        "недопустимый формат",
    ),
    (
        "значение в route",
        "action_failed",
        _with("action_failed", route="/api/v1/disk/file/Отчёт.pdf/"),
        "route",
        "недопустимый формат",
    ),
    (
        "строчные в module",
        "action_failed",
        _with("action_failed", module="disk"),
        "module",
        "недопустимый формат",
    ),
    (
        "пробел в permission_alias",
        "permission_denied",
        _with("permission_denied", permission_alias="approvals process"),
        "permission_alias",
        "недопустимый формат",
    ),
    (
        "длинный screen",
        "screen_viewed",
        _with("screen_viewed", screen="a" * 65),
        "screen",
        "недопустимый формат",
    ),
    (
        "версия приложения не semver",
        "user_login",
        _with("user_login", app_version="1.4 beta"),
        "app_version",
        "недопустимый формат",
    ),
    (
        "не-ASCII цифры в версии приложения",
        "user_login",
        _with("user_login", app_version="١.٢.٣"),
        "app_version",
        "недопустимый формат",
    ),
    # Числа и null.
    (
        "http_status 200",
        "action_failed",
        _with("action_failed", http_status=200),
        "http_status",
        "ожидается код ошибки 400–599",
    ),
    (
        "http_status строкой",
        "action_failed",
        _with("action_failed", http_status="500"),
        "http_status",
        "ожидается целое число",
    ),
    (
        "http_status булево",
        "action_failed",
        _with("action_failed", http_status=True),
        "http_status",
        "ожидается целое число",
    ),
    (
        "null в обязательном UUID",
        "permission_denied",
        _with("permission_denied", request_id=None),
        "request_id",
        "ожидается строка",
    ),
    (
        "null в company_id входа",
        "user_login",
        _with("user_login", company_id=None),
        "company_id",
        "ожидается строка",
    ),
]
