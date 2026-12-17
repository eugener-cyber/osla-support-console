"""Тесты разбора входящих событий (support.services.events)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest

from support.services.events import (
    ActionFailed,
    ClientError,
    ClientErrorKind,
    EntityAction,
    EntityChanged,
    EntityModel,
    EntitySource,
    EventType,
    EventValidationError,
    LoginMethod,
    Operation,
    PermissionDenied,
    Platform,
    Scenario,
    ScenarioStep,
    ScreenViewed,
    StepStatus,
    UserLogin,
    UserLogout,
    parse_event,
)
from tests.unit.services import event_examples as ex

MSK = timezone(timedelta(hours=3))
OCCURRED = datetime(2026, 12, 16, 10, 15, tzinfo=MSK)


def test_examples_cover_every_event_type() -> None:
    assert set(ex.VALID) == {event_type.value for event_type in EventType}


@pytest.mark.parametrize("event_type", sorted(ex.VALID))
def test_valid_examples_are_parsed(event_type: str) -> None:
    event = parse_event(event_type, ex.VALID[event_type])
    assert event.event_id == UUID(ex.EVENT_ID)
    assert event.occurred_at == OCCURRED


def _case_id(case: tuple[str, str, dict[str, object], str, str]) -> str:
    """Латинский id для pytest -k и инструментов; русское описание — в самом случае."""
    _, event_type, _, field, _ = case
    same = [c for c in ex.INVALID if c[1] == event_type and c[3] == field]
    return f"{event_type}.{field}.{same.index(case)}"


@pytest.mark.parametrize(
    ("name", "event_type", "data", "field", "reason"),
    ex.INVALID,
    ids=[_case_id(case) for case in ex.INVALID],
)
def test_invalid_examples_are_rejected(
    name: str, event_type: str, data: dict[str, object], field: str, reason: str
) -> None:
    with pytest.raises(EventValidationError) as error:
        parse_event(event_type, data)
    assert (error.value.field, error.value.reason) == (field, reason), name
    assert str(error.value) == f"{field}: {reason}"


def test_user_login_fields() -> None:
    assert parse_event("user_login", ex.VALID["user_login"]) == UserLogin(
        event_id=UUID(ex.EVENT_ID),
        occurred_at=OCCURRED,
        user_id=UUID(ex.USER_ID),
        company_id=UUID(ex.COMPANY_ID),
        method=LoginMethod.OIDC,
        platform=Platform.WEB,
        app_version="1.4.142",
        browser="chrome-131",
        os="windows-11",
    )


def test_user_login_without_optional_fields() -> None:
    optional = {"app_version", "browser", "os"}
    data = {k: v for k, v in ex.VALID["user_login"].items() if k not in optional}
    event = parse_event("user_login", data)
    assert isinstance(event, UserLogin)
    assert (event.app_version, event.browser, event.os) == (None, None, None)


def test_user_logout_fields() -> None:
    assert parse_event("user_logout", ex.VALID["user_logout"]) == UserLogout(
        event_id=UUID(ex.EVENT_ID),
        occurred_at=OCCURRED,
        user_id=UUID(ex.USER_ID),
        company_id=UUID(ex.COMPANY_ID),
        platform=Platform.MOBILE,
    )


def test_screen_viewed_fields() -> None:
    event = parse_event("screen_viewed", ex.VALID["screen_viewed"])
    assert isinstance(event, ScreenViewed)
    assert (event.screen, event.platform) == ("disk.files", Platform.WEB)


def test_scenario_step_fields() -> None:
    event = parse_event("scenario_step", ex.VALID["scenario_step"])
    assert isinstance(event, ScenarioStep)
    assert (event.scenario, event.step, event.status) == (
        Scenario.DISK,
        "upload_file",
        StepStatus.STARTED,
    )


def test_entity_changed_fields() -> None:
    assert parse_event("entity_changed", ex.VALID["entity_changed"]) == EntityChanged(
        event_id=UUID(ex.EVENT_ID),
        occurred_at=OCCURRED,
        source=EntitySource.CORE,
        model=EntityModel.USER_INVITE,
        action=EntityAction.UPDATED,
        object_id=UUID(ex.OBJECT_ID),
        company_id=UUID(ex.COMPANY_ID),
        actor_user_id=None,
        user_id=None,
    )


def test_membership_change_carries_the_user() -> None:
    data = {**ex.VALID["entity_changed"], "model": "CompanyUser", "user_id": ex.USER_ID}
    event = parse_event("entity_changed", data)
    assert isinstance(event, EntityChanged)
    assert event.user_id == UUID(ex.USER_ID)


def test_entity_changed_with_actor() -> None:
    data = {**ex.VALID["entity_changed"], "actor_user_id": ex.USER_ID}
    event = parse_event("entity_changed", data)
    assert isinstance(event, EntityChanged)
    assert event.actor_user_id == UUID(ex.USER_ID)


def test_permission_denied_fields() -> None:
    event = parse_event("permission_denied", ex.VALID["permission_denied"])
    assert isinstance(event, PermissionDenied)
    assert (event.operation, event.action_name, event.route, event.request_id) == (
        Operation.ACTION,
        "start",
        "/api/v1/approvals/process/{id}/start/",
        UUID(ex.REQUEST_ID),
    )


def test_permission_denied_without_action_name() -> None:
    data = {**ex.VALID["permission_denied"], "operation": "read", "action_name": None}
    event = parse_event("permission_denied", data)
    assert isinstance(event, PermissionDenied)
    assert event.action_name is None


def test_action_failed_fields() -> None:
    event = parse_event("action_failed", ex.VALID["action_failed"])
    assert isinstance(event, ActionFailed)
    assert (event.user_id, event.http_status, event.module) == (None, 500, "DISK")
    assert event.object_id == UUID(ex.OBJECT_ID)


def test_action_failed_without_object() -> None:
    event = parse_event("action_failed", {**ex.VALID["action_failed"], "object_id": None})
    assert isinstance(event, ActionFailed)
    assert event.object_id is None


@pytest.mark.parametrize("status", [400, 599])
def test_action_failed_status_bounds(status: int) -> None:
    event = parse_event("action_failed", {**ex.VALID["action_failed"], "http_status": status})
    assert isinstance(event, ActionFailed)
    assert event.http_status == status


def test_client_error_fields() -> None:
    event = parse_event("client_error", ex.VALID["client_error"])
    assert isinstance(event, ClientError)
    assert (event.kind, event.request_id) == (ClientErrorKind.UPLOAD_FAILED, None)


def test_utc_suffix_is_accepted() -> None:
    event = parse_event(
        "user_logout", {**ex.VALID["user_logout"], "occurred_at": "2026-12-16T07:15:00Z"}
    )
    assert event.occurred_at == OCCURRED


def test_unknown_type_is_rejected() -> None:
    with pytest.raises(EventValidationError) as error:
        parse_event("section_viewed", ex.VALID["screen_viewed"])
    assert (error.value.field, error.value.reason) == ("type", "неизвестный тип события")


def test_non_string_value_is_rejected() -> None:
    with pytest.raises(EventValidationError) as error:
        parse_event("user_logout", {**ex.VALID["user_logout"], "user_id": 42})
    assert (error.value.field, error.value.reason) == ("user_id", "ожидается строка")


def test_events_are_immutable() -> None:
    event = parse_event("user_logout", ex.VALID["user_logout"])
    with pytest.raises(AttributeError):
        setattr(event, "user_id", UUID(ex.COMPANY_ID))
