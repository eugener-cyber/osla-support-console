"""Вход сотрудников через Яндекс ID, сессия консоли и сверка с Яндекс 360 (#47, ADR-0002)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from support.audit import SYSTEM, acting_as
from support.models import AuditAction, AuditEntry, StaffMember
from support.services.business_time import CalendarDay
from support.services.visibility import StaffRole
from support.tasks import clear_sessions_task
from support.yandex import gateway as yandex
from support.yandex.gateway import Yandex360Gateway

pytestmark = pytest.mark.django_db

UID = "1130000012345678"
# Вторник 15.12.2026, 12:00 МСК — рабочее время.
NOON = datetime(2026, 12, 15, 9, tzinfo=UTC)


class FakeYandex:
    """Яндекс ID и каталог 360 за ``httpx.MockTransport``."""

    def __init__(self) -> None:
        self.profile: dict[str, Any] = {
            "id": UID, "login": "anna", "default_email": "anna@osla.example",
        }  # fmt: skip
        self.org: list[dict[str, Any]] = [
            {"id": int(UID), "is_enabled": True, "is_2fa_enabled": True, "nickname": "anna"}
        ]
        self.token_status = 200
        self.fail: str | None = None
        self.requests: list[httpx.Request] = []

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if self.fail and self.fail in path:
            raise httpx.ConnectError("нет сети")
        if path == "/token":
            form = parse_qs(request.content.decode())
            assert form["code_verifier"] and form["client_secret"] == ["test-secret"]
            return httpx.Response(self.token_status, json={"access_token": "ya-token"})
        if path == "/info":
            assert request.headers["Authorization"] == "OAuth ya-token"
            return httpx.Response(200, json=self.profile)
        if path == "/v1/directory/organizations/1001/users":
            assert request.headers["Authorization"] == "OAuth test-360-token"
            limit, offset = int(request.url.params["limit"]), int(request.url.params["offset"])
            items = self.org[offset : offset + limit]
            return httpx.Response(
                200, json={"limit": limit, "offset": offset, "total": len(self.org), "items": items}
            )
        return httpx.Response(404)


@pytest.fixture
def ya(mocker: MockerFixture) -> FakeYandex:
    fake = FakeYandex()
    for name in ("YandexIdGateway", "Yandex360Gateway"):
        cls = getattr(yandex, name)
        mocker.patch(
            f"support.api.auth.{name}", side_effect=lambda cls=cls: cls(transport=fake.transport())
        )
    return fake


@pytest.fixture
def now(mocker: MockerFixture) -> datetime:
    mocker.patch("support.api.auth.timezone.now", return_value=NOON)
    return NOON


@pytest.fixture
def working_days(mocker: MockerFixture) -> None:
    mocker.patch(
        "support.api.auth.StoredCalendar.day",
        side_effect=lambda value: CalendarDay(is_working=value.weekday() < 5),
    )


def staff(login: str = "Anna@OSLA.example", **over: Any) -> StaffMember:
    with acting_as(SYSTEM):
        return StaffMember.objects.create(
            **({"full_name": "Иванова Анна", "yandex_login": login, "role": StaffRole.OPERATOR}
               | over)
        )  # fmt: skip


def login(client: APIClient) -> httpx.URL:
    """Пройти вход: начало → «Яндекс» → callback. Вернуть адрес финального редиректа."""
    start = client.get("/auth/yandex/login/")
    assert start.status_code == 302
    query = parse_qs(urlparse(start["Location"]).query)
    done = client.get("/auth/yandex/callback/", {"code": "c0de", "state": query["state"][0]})
    assert done.status_code == 302
    return httpx.URL(done["Location"])


def denied(reason: str) -> list[dict[str, Any]]:
    return [
        e.details
        for e in AuditEntry.objects.filter(action=AuditAction.STAFF_LOGIN_DENIED)
        if e.details.get("reason") == reason
    ]


# --- вход ----------------------------------------------------------------------------------


def test_login_redirects_with_pkce_and_state(ya: FakeYandex) -> None:
    response = APIClient().get("/auth/yandex/login/")

    url = urlparse(response["Location"])
    query = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://oauth.yandex.ru/authorize"
    assert query["code_challenge_method"] == ["S256"] and len(query["state"][0]) >= 32
    assert query["redirect_uri"] == ["http://testserver/auth/yandex/callback/"]
    assert query["client_id"] == ["test-client"]


def test_successful_login_binds_uid_and_opens_a_session(
    ya: FakeYandex, now: datetime, working_days: None
) -> None:
    anna = staff()
    client = APIClient()

    assert login(client).path == "/"

    anna.refresh_from_db()
    assert anna.yandex_uid == UID
    cookie = client.cookies["osla_console_session"]
    assert cookie["httponly"] and cookie["secure"] and cookie["samesite"] == "Lax"
    me = client.get("/api/v1/me/")
    assert me.status_code == 200
    assert me.json()["fullName"] == "Иванова Анна" and me.json()["role"] == "operator"
    # Конец рабочего дня 19:00 МСК = 16:00 UTC.
    assert me.json()["sessionUntil"].startswith("2026-12-15T19:00:00+03:00")
    assert "csrftoken" in client.cookies
    actions = list(AuditEntry.objects.values_list("action", flat=True))
    assert {"staff_bound", "staff_login"} <= set(actions)
    login_entry = AuditEntry.objects.get(action=AuditAction.STAFF_LOGIN)
    assert login_entry.actor_id == anna.id
    assert "ya-token" not in str(list(AuditEntry.objects.values_list("details", flat=True)))


def test_next_login_finds_the_staff_by_uid_even_after_a_rename(
    ya: FakeYandex, now: datetime, working_days: None
) -> None:
    staff(yandex_uid=UID)
    ya.profile["login"] = "anna.ivanova"
    ya.profile["default_email"] = "anna.ivanova@osla.example"

    assert login(APIClient()).path == "/"
    assert not AuditEntry.objects.filter(action=AuditAction.STAFF_BOUND).exists()


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("personal", "not_in_org"),
        ("disabled", "blocked_in_360"),
        ("no2fa", "no_2fa"),
        ("stranger", "not_staff"),
        ("other_uid", "uid_mismatch"),
        ("blocked", "blocked"),
        ("refused", "yandex_error"),
        ("down", "unavailable"),
        ("bad_org", "unavailable"),
    ],
)
def test_login_refusals(
    ya: FakeYandex, now: datetime, working_days: None, case: str, reason: str
) -> None:
    anna = staff()
    match case:
        case "personal":
            # Личный аккаунт с тем же логином «anna»: в каталоге 360 его uid нет.
            ya.org = [{"id": "999", "is_enabled": True, "is_2fa_enabled": True}]
        case "disabled":
            ya.org[0]["is_enabled"] = False
        case "no2fa":
            ya.org[0]["is_2fa_enabled"] = False
        case "stranger":
            ya.profile.update(login="boris", default_email="boris@osla.example")
        case "other_uid":
            anna.yandex_uid = "42"
            with acting_as(SYSTEM):
                anna.save()
        case "blocked":
            anna.is_blocked, anna.blocked_at = True, timezone.now()
            with acting_as(SYSTEM):
                anna.save()
        case "refused":
            ya.token_status = 400
        case "down":
            ya.fail = "/info"
        case _:
            ya.org = [{"id": UID}]  # нет is_enabled — ответ не по контракту
    client = APIClient()

    target = login(client)

    assert target.path == "/login" and target.params["error"] == reason
    assert client.get("/api/v1/me/").status_code == 401
    if case != "other_uid":
        anna.refresh_from_db()
        assert anna.yandex_uid is None  # отказ ничего не привязывает
    assert denied(reason)
    assert "ya-token" not in str(denied(reason))


@pytest.mark.parametrize("state", [None, "wrong"])
def test_bad_state_is_refused(ya: FakeYandex, state: str | None) -> None:
    client = APIClient()
    if state:
        client.get("/auth/yandex/login/")
    params = {"code": "c0de"} | ({"state": state} if state else {})

    response = client.get("/auth/yandex/callback/", params)

    assert response["Location"] == "/login?error=state"
    assert not [r for r in ya.requests if r.url.path == "/token"]


def test_yandex_error_parameter(ya: FakeYandex) -> None:
    client = APIClient()
    start = client.get("/auth/yandex/login/")
    state = parse_qs(urlparse(start["Location"]).query)["state"][0]

    response = client.get("/auth/yandex/callback/", {"state": state, "error": "access_denied"})

    assert response["Location"] == "/login?error=yandex_error"


def test_outside_hours_switch(
    ya: FakeYandex, mocker: MockerFixture, working_days: None, settings: Any
) -> None:
    staff()
    mocker.patch(
        "support.api.auth.timezone.now", return_value=datetime(2026, 12, 15, 18, tzinfo=UTC)
    )
    settings.STAFF_LOGIN_OUTSIDE_HOURS = False

    assert login(APIClient()).params["error"] == "outside_hours"

    settings.STAFF_LOGIN_OUTSIDE_HOURS = True
    client = APIClient()
    assert login(client).path == "/"
    # 21:00 МСК + 8 ч упирается в полночь.
    assert client.get("/api/v1/me/").json()["sessionUntil"].startswith("2026-12-16T00:00:00+03:00")


# --- сессия --------------------------------------------------------------------------------


@pytest.fixture
def signed_in(ya: FakeYandex, now: datetime, working_days: None) -> APIClient:
    staff()
    client = APIClient(enforce_csrf_checks=True)
    login(client)
    client.get("/api/v1/me/")
    return client


def test_csrf_token_changes_at_login(ya: FakeYandex, now: datetime, working_days: None) -> None:
    """Вход идёт не через auth.login: токен CSRF, выданный до входа, должен смениться."""
    staff()
    client = APIClient()
    client.get("/api/v1/me/")
    before = client.cookies["csrftoken"].value

    login(client)

    assert client.cookies["csrftoken"].value != before


def test_csrf_is_required_for_changes(signed_in: APIClient) -> None:
    assert signed_in.post("/auth/logout/").status_code == 403

    token = signed_in.cookies["csrftoken"].value
    assert signed_in.post("/auth/logout/", headers={"X-CSRFToken": token}).status_code == 204


def test_logout_kills_the_session(signed_in: APIClient) -> None:
    old = signed_in.cookies["osla_console_session"].value
    token = signed_in.cookies["csrftoken"].value

    signed_in.post("/auth/logout/", headers={"X-CSRFToken": token})

    replay = APIClient()
    replay.cookies["osla_console_session"] = old
    assert replay.get("/api/v1/me/").status_code == 401
    assert AuditEntry.objects.filter(action=AuditAction.STAFF_LOGOUT).exists()


def test_session_ends_with_the_working_day(signed_in: APIClient, mocker: MockerFixture) -> None:
    after = datetime(2026, 12, 15, 16, 1, tzinfo=UTC)
    mocker.patch("django.contrib.sessions.backends.db.timezone.now", return_value=after)

    assert signed_in.get("/api/v1/me/").status_code == 401


def test_blocked_staff_loses_access_on_the_next_request(signed_in: APIClient) -> None:
    anna = StaffMember.objects.get()
    anna.is_blocked, anna.blocked_at = True, timezone.now()
    with acting_as(SYSTEM):
        anna.save()

    assert signed_in.get("/api/v1/me/").status_code == 401


def test_staff_request_is_journaled_as_the_staff(signed_in: APIClient) -> None:
    # LogoutView не задаёт автора сам: его ставит StaffActorMiddleware из сессии.
    anna = StaffMember.objects.get()
    token = signed_in.cookies["csrftoken"].value

    signed_in.post("/auth/logout/", headers={"X-CSRFToken": token})

    entry = AuditEntry.objects.get(action=AuditAction.STAFF_LOGOUT)
    assert entry.actor_id == anna.id and entry.actor_role == "operator"


def _staff_urls() -> list[str]:
    """Все маршруты /api/v1/, кроме клиентских и схемы, с подставленными UUID."""

    def walk(patterns: list[URLPattern | URLResolver], prefix: str) -> list[str]:
        found: list[str] = []
        for p in patterns:
            route = prefix + str(p.pattern)
            if isinstance(p, URLResolver):
                found += walk(p.url_patterns, route)
            else:
                found.append(route)
        return found

    routes = [r for r in walk(get_resolver().url_patterns, "/") if r.startswith("/api/v1/")]
    staff_routes = [r for r in routes if not r.startswith(("/api/v1/client/", "/api/v1/schema/"))]
    # Любой параметр <uuid:…> — случайным UUID, <int:…> — единицей, <str:…> — словом:
    # новый маршрут не выпадет.
    filled = (re.sub(r"<uuid:\w+>", lambda _: str(uuid4()), r) for r in staff_routes)
    return sorted({re.sub(r"<str:\w+>", "x", re.sub(r"<int:\w+>", "1", r)) for r in filled})


@pytest.mark.parametrize("url", _staff_urls())
def test_asu_jwt_is_401_on_every_staff_endpoint(url: str) -> None:
    assert "<" not in url, f"неизвестный параметр в {url}"
    token = AccessToken()
    token["user_id"], token["company_id"] = str(uuid4()), str(uuid4())

    response = APIClient().get(url, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


def test_staff_urls_cover_the_api() -> None:
    urls = _staff_urls()
    assert "/api/v1/me/" in urls and "/api/v1/tickets/" in urls and len(urls) >= 7


def test_clear_sessions_task(signed_in: APIClient, mocker: MockerFixture) -> None:
    from django.contrib.sessions.models import Session

    mocker.patch(
        "django.contrib.sessions.backends.db.timezone.now",
        return_value=NOON + timedelta(days=2),
    )

    clear_sessions_task()

    assert Session.objects.count() == 0
