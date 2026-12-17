"""Разбор входящих событий консоли.

Каждое событие приходит вебхуком SDK ASU: тип и объект ``data``. Функция :func:`parse_event`
превращает ``data`` в неизменяемый объект события или бросает :class:`EventValidationError`.

Разбор строгий: лишние поля, свободный текст в строках, даты без часового пояса и неизвестные
значения отклоняются. Так в консоль не попадает содержимое объектов клиента.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final
from uuid import UUID

SCHEMA_VERSION: Final = "1"

UUID_RE: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
DATETIME_RE: Final = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})?$"
)
SLUG_RE: Final = re.compile(r"^[a-z0-9_.-]{1,64}$")
MODULE_RE: Final = re.compile(r"^[A-Z][A-Z_]{1,31}$")
ROUTE_RE: Final = re.compile(r"^/[a-z0-9_/{}.-]{0,199}$")
PERMISSION_ALIAS_RE: Final = re.compile(r"^[a-z0-9_.:-]{1,128}$")
APP_VERSION_RE: Final = re.compile(r"^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,6}$")
HTTP_ERROR_MIN: Final = 400
HTTP_ERROR_MAX: Final = 599


class EventType(StrEnum):
    USER_LOGIN = "user_login"
    USER_LOGOUT = "user_logout"
    SCREEN_VIEWED = "screen_viewed"
    SCENARIO_STEP = "scenario_step"
    ENTITY_CHANGED = "entity_changed"
    PERMISSION_DENIED = "permission_denied"
    ACTION_FAILED = "action_failed"
    CLIENT_ERROR = "client_error"


class Platform(StrEnum):
    WEB = "web"
    MOBILE = "mobile"


class LoginMethod(StrEnum):
    PASSWORD = "password"
    OIDC = "oidc"


class Scenario(StrEnum):
    EMPLOYEE_ONBOARDING = "employee_onboarding"
    DISK = "disk"
    CDE = "cde"
    TASKS = "tasks"
    MESSENGER = "messenger"


class StepStatus(StrEnum):
    STARTED = "started"
    COMPLETED = "completed"


class EntitySource(StrEnum):
    CORE = "CORE"


class EntityModel(StrEnum):
    COMPANY = "Company"
    COMPANY_USER = "CompanyUser"
    COMPANY_USER_ROLE = "CompanyUserRole"
    ROLE_PERMISSION = "RolePermission"
    USER_INVITE = "UserInvite"


class EntityAction(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"


class Operation(StrEnum):
    READ = "read"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    ACTION = "action"


class ClientErrorKind(StrEnum):
    VALIDATION = "validation"
    OFFLINE = "offline"
    UPLOAD_FAILED = "upload_failed"
    SILENT_REDIRECT = "silent_redirect"


class EventValidationError(ValueError):
    """Событие не соответствует контракту. ``field`` — поле, ``reason`` — что не так."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


@dataclass(frozen=True, slots=True)
class UserLogin:
    event_id: UUID
    occurred_at: datetime
    user_id: UUID
    company_id: UUID
    method: LoginMethod
    platform: Platform
    app_version: str | None
    browser: str | None
    os: str | None


@dataclass(frozen=True, slots=True)
class UserLogout:
    event_id: UUID
    occurred_at: datetime
    user_id: UUID
    company_id: UUID
    platform: Platform


@dataclass(frozen=True, slots=True)
class ScreenViewed:
    event_id: UUID
    occurred_at: datetime
    user_id: UUID
    company_id: UUID
    screen: str
    platform: Platform


@dataclass(frozen=True, slots=True)
class ScenarioStep:
    event_id: UUID
    occurred_at: datetime
    user_id: UUID
    company_id: UUID
    scenario: Scenario
    step: str
    status: StepStatus
    platform: Platform


@dataclass(frozen=True, slots=True)
class EntityChanged:
    event_id: UUID
    occurred_at: datetime
    source: EntitySource
    model: EntityModel
    action: EntityAction
    object_id: UUID
    company_id: UUID
    actor_user_id: UUID | None
    user_id: UUID | None


@dataclass(frozen=True, slots=True)
class PermissionDenied:
    event_id: UUID
    occurred_at: datetime
    user_id: UUID
    company_id: UUID
    permission_alias: str
    operation: Operation
    action_name: str | None
    module: str
    route: str
    request_id: UUID


@dataclass(frozen=True, slots=True)
class ActionFailed:
    event_id: UUID
    occurred_at: datetime
    user_id: UUID | None
    company_id: UUID | None
    module: str
    object_type: str
    object_id: UUID | None
    http_status: int
    error_code: str
    route: str
    request_id: UUID


@dataclass(frozen=True, slots=True)
class ClientError:
    event_id: UUID
    occurred_at: datetime
    user_id: UUID
    company_id: UUID
    screen: str
    action: str
    kind: ClientErrorKind
    request_id: UUID | None
    platform: Platform


type Event = (
    UserLogin
    | UserLogout
    | ScreenViewed
    | ScenarioStep
    | EntityChanged
    | PermissionDenied
    | ActionFailed
    | ClientError
)


class _Reader:
    """Читает поля ``data`` и следит, чтобы не осталось непрочитанных (лишних) полей."""

    def __init__(self, data: Mapping[str, object]) -> None:
        self._data = data
        self._seen: set[str] = set()

    def _raw(self, field: str) -> object:
        self._seen.add(field)
        if field not in self._data:
            raise EventValidationError(field, "обязательное поле отсутствует")
        return self._data[field]

    def _string(self, field: str) -> str:
        value = self._raw(field)
        if not isinstance(value, str):
            raise EventValidationError(field, "ожидается строка")
        return value

    def _match(self, field: str, value: str, pattern: re.Pattern[str]) -> str:
        if not pattern.fullmatch(value):
            raise EventValidationError(field, "недопустимый формат")
        return value

    def constant(self, field: str, expected: str) -> None:
        if self._string(field) != expected:
            raise EventValidationError(field, f"ожидается «{expected}»")

    def uuid(self, field: str) -> UUID:
        return UUID(self._match(field, self._string(field), UUID_RE))

    def nullable_uuid(self, field: str) -> UUID | None:
        if self._raw(field) is None:
            return None
        return self.uuid(field)

    def pattern(self, field: str, pattern: re.Pattern[str]) -> str:
        return self._match(field, self._string(field), pattern)

    def nullable_pattern(self, field: str, pattern: re.Pattern[str]) -> str | None:
        if self._raw(field) is None:
            return None
        return self.pattern(field, pattern)

    def optional_pattern(self, field: str, pattern: re.Pattern[str]) -> str | None:
        if field not in self._data:
            self._seen.add(field)
            return None
        return self.pattern(field, pattern)

    def enum[E: StrEnum](self, field: str, enum_type: type[E]) -> E:
        value = self._string(field)
        try:
            return enum_type(value)
        except ValueError:
            raise EventValidationError(field, "недопустимое значение") from None

    def timestamp(self, field: str) -> datetime:
        value = self._match(field, self._string(field), DATETIME_RE)
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            raise EventValidationError(field, "некорректная дата") from None
        if parsed.tzinfo is None:
            raise EventValidationError(field, "нет часового пояса")
        return parsed

    def http_error_status(self, field: str) -> int:
        value = self._raw(field)
        if isinstance(value, bool) or not isinstance(value, int):
            raise EventValidationError(field, "ожидается целое число")
        if not HTTP_ERROR_MIN <= value <= HTTP_ERROR_MAX:
            raise EventValidationError(field, "ожидается код ошибки 400–599")
        return value

    def finish(self) -> None:
        extra = sorted(set(self._data) - self._seen)
        if extra:
            raise EventValidationError(extra[0], "поле не предусмотрено контрактом")


def _user_login(r: _Reader) -> UserLogin:
    return UserLogin(
        event_id=r.uuid("event_id"),
        occurred_at=r.timestamp("occurred_at"),
        user_id=r.uuid("user_id"),
        company_id=r.uuid("company_id"),
        method=r.enum("method", LoginMethod),
        platform=r.enum("platform", Platform),
        app_version=r.optional_pattern("app_version", APP_VERSION_RE),
        browser=r.optional_pattern("browser", SLUG_RE),
        os=r.optional_pattern("os", SLUG_RE),
    )


def _user_logout(r: _Reader) -> UserLogout:
    return UserLogout(
        event_id=r.uuid("event_id"),
        occurred_at=r.timestamp("occurred_at"),
        user_id=r.uuid("user_id"),
        company_id=r.uuid("company_id"),
        platform=r.enum("platform", Platform),
    )


def _screen_viewed(r: _Reader) -> ScreenViewed:
    return ScreenViewed(
        event_id=r.uuid("event_id"),
        occurred_at=r.timestamp("occurred_at"),
        user_id=r.uuid("user_id"),
        company_id=r.uuid("company_id"),
        screen=r.pattern("screen", SLUG_RE),
        platform=r.enum("platform", Platform),
    )


def _scenario_step(r: _Reader) -> ScenarioStep:
    return ScenarioStep(
        event_id=r.uuid("event_id"),
        occurred_at=r.timestamp("occurred_at"),
        user_id=r.uuid("user_id"),
        company_id=r.uuid("company_id"),
        scenario=r.enum("scenario", Scenario),
        step=r.pattern("step", SLUG_RE),
        status=r.enum("status", StepStatus),
        platform=r.enum("platform", Platform),
    )


# Членство и роль меняются у конкретного пользователя: без его id событие не связать
# с пользователем, а внутреннего company_user/{id}/ у Core нет.
_MODELS_OF_USER = frozenset({EntityModel.COMPANY_USER, EntityModel.COMPANY_USER_ROLE})


def _entity_changed(r: _Reader) -> EntityChanged:
    model = r.enum("model", EntityModel)
    user_id = r.nullable_uuid("user_id")
    if model in _MODELS_OF_USER and user_id is None:
        raise EventValidationError("user_id", f"обязателен для {model}")
    return EntityChanged(
        event_id=r.uuid("event_id"),
        occurred_at=r.timestamp("occurred_at"),
        source=r.enum("source", EntitySource),
        model=model,
        action=r.enum("action", EntityAction),
        object_id=r.uuid("object_id"),
        company_id=r.uuid("company_id"),
        actor_user_id=r.nullable_uuid("actor_user_id"),
        user_id=user_id,
    )


def _permission_denied(r: _Reader) -> PermissionDenied:
    return PermissionDenied(
        event_id=r.uuid("event_id"),
        occurred_at=r.timestamp("occurred_at"),
        user_id=r.uuid("user_id"),
        company_id=r.uuid("company_id"),
        permission_alias=r.pattern("permission_alias", PERMISSION_ALIAS_RE),
        operation=r.enum("operation", Operation),
        action_name=r.nullable_pattern("action_name", SLUG_RE),
        module=r.pattern("module", MODULE_RE),
        route=r.pattern("route", ROUTE_RE),
        request_id=r.uuid("request_id"),
    )


def _action_failed(r: _Reader) -> ActionFailed:
    return ActionFailed(
        event_id=r.uuid("event_id"),
        occurred_at=r.timestamp("occurred_at"),
        user_id=r.nullable_uuid("user_id"),
        company_id=r.nullable_uuid("company_id"),
        module=r.pattern("module", MODULE_RE),
        object_type=r.pattern("object_type", SLUG_RE),
        object_id=r.nullable_uuid("object_id"),
        http_status=r.http_error_status("http_status"),
        error_code=r.pattern("error_code", SLUG_RE),
        route=r.pattern("route", ROUTE_RE),
        request_id=r.uuid("request_id"),
    )


def _client_error(r: _Reader) -> ClientError:
    return ClientError(
        event_id=r.uuid("event_id"),
        occurred_at=r.timestamp("occurred_at"),
        user_id=r.uuid("user_id"),
        company_id=r.uuid("company_id"),
        screen=r.pattern("screen", SLUG_RE),
        action=r.pattern("action", SLUG_RE),
        kind=r.enum("kind", ClientErrorKind),
        request_id=r.nullable_uuid("request_id"),
        platform=r.enum("platform", Platform),
    )


_BUILDERS: Final[Mapping[EventType, Callable[[_Reader], Event]]] = {
    EventType.USER_LOGIN: _user_login,
    EventType.USER_LOGOUT: _user_logout,
    EventType.SCREEN_VIEWED: _screen_viewed,
    EventType.SCENARIO_STEP: _scenario_step,
    EventType.ENTITY_CHANGED: _entity_changed,
    EventType.PERMISSION_DENIED: _permission_denied,
    EventType.ACTION_FAILED: _action_failed,
    EventType.CLIENT_ERROR: _client_error,
}


def parse_event(event_type: str, data: Mapping[str, object]) -> Event:
    """Разобрать ``data`` события типа ``event_type`` по контракту версии ``SCHEMA_VERSION``.

    Бросает :class:`EventValidationError`, если тип неизвестен или данные не соответствуют
    контракту: нет обязательного поля, есть лишнее поле, значение не того формата.
    """
    try:
        builder = _BUILDERS[EventType(event_type)]
    except ValueError:
        raise EventValidationError("type", "неизвестный тип события") from None
    reader = _Reader(data)
    reader.constant("schema_version", SCHEMA_VERSION)
    event = builder(reader)
    reader.finish()
    return event
