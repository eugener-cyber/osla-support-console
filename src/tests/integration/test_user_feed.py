"""Лента пользователя (#80, 3a-2)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from support.api import feed
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    CompanyMembership,
    ProductEvent,
    StaffMember,
)
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def frozen(mocker: MockerFixture) -> None:
    mocker.patch("support.api.feed.timezone.now", return_value=NOW)


def company(name: str = "СК Монолит") -> ClientCompany:
    return ClientCompany.objects.create(
        id=uuid4(), name=name, type="CUSTOMER", core_created_at=NOW, core_updated_at=NOW
    )


def member(at: ClientCompany, **membership: Any) -> ClientUser:
    user = ClientUser.objects.create(
        id=uuid4(), full_name="Петров Пётр", email="p@example.test", is_active=True,
        is_blocked=False, core_created_at=NOW,
    )  # fmt: skip
    CompanyMembership.objects.create(
        company_id=at.id, user=user, type="USER", core_created_at=NOW, core_updated_at=NOW,
        **membership,
    )  # fmt: skip
    return user


@pytest.fixture
def operator() -> StaffMember:
    return StaffMember.objects.create(
        full_name="Иванова Анна", yandex_login="a@osla.example", role=StaffRole.OPERATOR
    )


@pytest.fixture
def own(operator: StaffMember) -> ClientCompany:
    mine = company()
    CompanyAssignment.objects.create(
        company_id=mine.id, operator=operator, starts_at=timezone.now() - timedelta(days=1)
    )
    return mine


@pytest.fixture
def api(operator: StaffMember) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=operator)  # type: ignore[arg-type]
    return client


def event(at: ClientCompany, user: ClientUser, type_: str, minutes_ago: float,
          platform: str | None = "web", request_id: UUID | None = None,
          **data: Any) -> ProductEvent:  # fmt: skip
    return ProductEvent.objects.create(
        event_id=uuid4(), type=type_, occurred_at=NOW - timedelta(minutes=minutes_ago),
        company_id=at.id, user_id=user.id, platform=platform, request_id=request_id, data=data,
    )  # fmt: skip


def url(at: ClientCompany, user: ClientUser | UUID) -> str:
    user_id = user.id if isinstance(user, ClientUser) else user
    return f"/api/v1/companies/{at.id}/users/{user_id}/feed/"


def test_feed_has_sessions_in_frontend_shape(api: APIClient, own: ClientCompany) -> None:
    user = member(own)
    login = event(own, user, "user_login", 60, method="oidc")
    event(own, user, "screen_viewed", 59, screen="disk.files")
    event(own, user, "scenario_step", 58, scenario="disk", step="upload_file", status="started")
    event(own, user, "action_failed", 57, None, module="disk", object_type="file",
          object_id="1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d", http_status=500,
          error_code="server", route="/api/v1/disk/file/{id}/")  # fmt: skip
    event(own, user, "permission_denied", 56, None, module="disk", permission_alias="disk.edit",
          operation="update", action_name=None, route="/x/")  # fmt: skip
    event(own, user, "client_error", 55, screen="disk.upload", action="upload_file",
          kind="upload_failed")  # fmt: skip
    event(own, user, "user_logout", 54)

    body = api.get(url(own, user)).json()

    assert (body["userName"], body["companyName"], body["truncated"]) == (
        "Петров Пётр", "СК Монолит", False)  # fmt: skip
    [session] = body["sessions"]
    assert session["id"] == str(login.event_id) and session["platform"] == "web"
    assert session["endedAt"] is not None
    kinds = [e["kind"] for e in session["events"]]
    assert kinds == ["user_login", "screen_viewed", "scenario_step", "action_failed",
                     "permission_denied", "client_error", "user_logout"]  # fmt: skip
    events = {e["kind"]: e for e in session["events"]}
    assert events["user_login"]["method"] == "oidc"
    assert events["scenario_step"]["status"] == "started"
    assert events["action_failed"] | {"id": "", "at": ""} == {
        "kind": "action_failed", "id": "", "at": "", "module": "disk", "objectType": "file",
        "objectNumber": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d", "httpStatus": 500,
        "errorCode": "server"}  # fmt: skip
    assert events["permission_denied"]["permission"] == "disk.edit"
    assert events["client_error"]["errorKind"] == "upload_failed"
    assert set(events["user_logout"]) == {"kind", "id", "at"}


def test_failures_only_and_duplicates(api: APIClient, own: ClientCompany) -> None:
    user, request = member(own), uuid4()
    event(own, user, "user_login", 10, method="oidc")
    event(own, user, "permission_denied", 9, None, request, module="disk",
          permission_alias="disk.edit", operation="update", action_name=None, route="/x/")  # fmt: skip
    event(own, user, "action_failed", 9, None, request, module="disk", object_type="file",
          object_id=None, http_status=403, error_code="forbidden", route="/x/")  # fmt: skip
    event(own, user, "user_login", 300, "mobile", method="password")

    body = api.get(url(own, user), {"failuresOnly": "true"}).json()

    [session] = body["sessions"]
    assert [e["kind"] for e in session["events"]] == ["permission_denied"]


def test_window_and_limit_keep_the_latest(
    api: APIClient, own: ClientCompany, mocker: MockerFixture
) -> None:
    mocker.patch.object(feed, "LIMIT", 3)
    user = member(own)
    event(own, user, "screen_viewed", 31 * 24 * 60, screen="old")
    for minute in range(5, 0, -1):
        event(own, user, "screen_viewed", minute, screen=f"s{minute}")

    body = api.get(url(own, user)).json()

    screens = [e["screen"] for s in body["sessions"] for e in s["events"]]
    assert screens == ["s3", "s2", "s1"] and body["truncated"] is True


def test_events_of_other_users_and_companies_are_not_shown(
    api: APIClient, own: ClientCompany
) -> None:
    user, other = member(own), member(own)
    event(own, other, "screen_viewed", 1, screen="other")
    ProductEvent.objects.create(event_id=uuid4(), type="action_failed", occurred_at=NOW,
                                company_id=None, user_id=user.id, data={})  # fmt: skip

    assert api.get(url(own, user)).json()["sessions"] == []


def test_former_member_feed_is_available(api: APIClient, own: ClientCompany) -> None:
    user = member(own, removed_at=NOW)

    assert api.get(url(own, user)).status_code == 200


@pytest.mark.parametrize("case", ["foreign-company", "not-a-member", "unknown-user"])
def test_feed_is_404(api: APIClient, own: ClientCompany, case: str) -> None:
    foreign = company("Чужая")
    targets: dict[str, tuple[ClientCompany, ClientUser | UUID]] = {
        "foreign-company": (foreign, member(foreign)),
        "not-a-member": (own, member(foreign)),
        "unknown-user": (own, uuid4()),
    }
    at, user = targets[case]

    assert api.get(url(at, user)).status_code == 404
    assert not AuditEntry.objects.filter(action=AuditAction.FEED_VIEWED).exists()


def test_feed_view_is_journaled(api: APIClient, own: ClientCompany, operator: StaffMember) -> None:
    user = member(own)

    api.get(url(own, user), {"failuresOnly": "1"})

    entry = AuditEntry.objects.get(action=AuditAction.FEED_VIEWED)
    assert (entry.company_id, entry.object_id) == (own.id, str(user.id))
    assert entry.details == {"filter": "failures"}
    assert entry.actor_id == operator.id
