"""Стенд, часть 2b-1 (#76): вход сотрудника через заглушку Яндекса настоящим кодом консоли."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from django.conf import LazySettings
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from stand import seed_staff
from stand.client_token import NotStand
from stand.fake_asu.app import FakeAsu
from stand.fake_asu.yandex import ACCOUNTS, STAND_360_TOKEN, Account, _challenge
from support.models import AuditAction, AuditEntry, CompanyAssignment, StaffMember
from support.services.business_time import CalendarDay
from support.yandex import gateway as yandex
from support.yandex.sync import sync_yandex360

pytestmark = pytest.mark.django_db

BASE = "http://fake"
REDIRECT = "http://testserver/auth/yandex/callback/"  # cfg/test.env


def account(login: str, note: str = "") -> Account:
    return next(a for a in ACCOUNTS if a.login == login and note in a.note)


@pytest.fixture
def fake(settings: LazySettings, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch) -> FakeAsu:
    app = FakeAsu(settings.SECRET_KEY, "stand-secret", settings.YANDEX_REDIRECT_URI)
    settings.YANDEX_CLIENT_ID, settings.YANDEX_CLIENT_SECRET = "stand-client", "stand-secret"
    settings.YANDEX_360_ORG_ID, settings.YANDEX_360_TOKEN = "1", STAND_360_TOKEN
    for name in ("YANDEX_OAUTH_HOST", "YANDEX_LOGIN_HOST", "YANDEX_360_HOST"):
        setattr(settings, name, f"{BASE}/ya")
    for name in ("YandexIdGateway", "Yandex360Gateway"):
        cls = getattr(yandex, name)
        mocker.patch(
            f"support.api.auth.{name}",
            side_effect=lambda cls=cls: cls(transport=httpx.WSGITransport(app=app)),
        )
    # Вторник 15.12.2026, 12:00 МСК, будни без праздников.
    mocker.patch(
        "support.api.auth.timezone.now", return_value=datetime(2026, 12, 15, 9, tzinfo=UTC)
    )
    mocker.patch(
        "support.api.auth.StoredCalendar.day",
        side_effect=lambda value: CalendarDay(is_working=value.weekday() < 5),
    )
    monkeypatch.setenv("ENVIRONMENT", "stand")
    seed_staff.seed(timezone.now())
    return app


def yandex_client(app: FakeAsu) -> httpx.Client:
    return httpx.Client(transport=httpx.WSGITransport(app=app), base_url=BASE)


def sign_in(client: APIClient, app: FakeAsu, who: Account) -> str:
    """Вход как в браузере: консоль → «Войти как…» → callback. Вернуть финальный адрес."""
    start = client.get("/auth/yandex/login/")
    chooser = urlparse(start["Location"])
    query = parse_qs(chooser.query)
    page = yandex_client(app).get(chooser.path, params={k: v[0] for k, v in query.items()})
    assert who.name in page.text  # страница выбора аккаунта
    chosen = yandex_client(app).get(
        chooser.path, params={**{k: v[0] for k, v in query.items()}, "as": who.uid}
    )
    back = urlparse(chosen.headers["Location"])
    done = client.get(back.path, {k: v[0] for k, v in parse_qs(back.query).items()})
    return str(done["Location"])


@pytest.mark.parametrize("login", ["lead", "operator1", "engineer", "auditor", "admin", "sales"])
def test_every_role_signs_in(fake: FakeAsu, login: str) -> None:
    client = APIClient()

    assert sign_in(client, fake, account(login)) == "/"

    me = client.get("/api/v1/me/").json()
    assert me["fullName"] == account(login).name
    assert (
        StaffMember.objects.get(yandex_login=account(login).email).yandex_uid == account(login).uid
    )


@pytest.mark.parametrize(
    ("login", "note", "reason"),
    [
        ("no2fa", "", "no_2fa"),
        ("fired", "", "blocked_in_360"),
        ("blocked", "", "blocked"),
        ("operator1", "личный", "not_in_org"),
        ("stranger", "", "not_staff"),
    ],
)
def test_refusal_accounts(fake: FakeAsu, login: str, note: str, reason: str) -> None:
    client = APIClient()

    assert sign_in(client, fake, account(login, note)) == f"/login?error={reason}"
    assert client.get("/api/v1/me/").status_code == 401
    # Личный аккаунт с логином оператора не привязался к оператору.
    assert StaffMember.objects.get(yandex_login=account("operator1").email).yandex_uid is None


# --- заглушка Яндекса ----------------------------------------------------------------------


def authorize(app: FakeAsu, verifier: str = "v" * 50, **extra: str) -> str:
    params = {"client_id": "stand-client", "redirect_uri": REDIRECT, "state": "s",
              "code_challenge": _challenge(verifier), "code_challenge_method": "S256",
              "as": account("operator1").uid} | extra  # fmt: skip
    location = yandex_client(app).get("/ya/authorize", params=params).headers["Location"]
    return parse_qs(urlparse(location).query)["code"][0]


def token(app: FakeAsu, code: str, verifier: str = "v" * 50) -> httpx.Response:
    return yandex_client(app).post("/ya/token", data={
        "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
        "client_id": "stand-client", "client_secret": "stand-secret"})  # fmt: skip


def test_pkce_and_single_use_code(fake: FakeAsu) -> None:
    assert token(fake, authorize(fake), verifier="w" * 50).status_code == 400
    code = authorize(fake)
    assert token(fake, code).status_code == 200
    assert token(fake, code).status_code == 400


@pytest.mark.parametrize(
    "extra",
    [
        {"client_id": "other"},
        {"code_challenge_method": "plain"},
        {"state": ""},
        {"redirect_uri": "https://evil.example/cb"},
    ],
    ids=["client", "plain", "no-state", "foreign-redirect"],
)
def test_authorize_checks_the_request(fake: FakeAsu, extra: dict[str, str]) -> None:
    params = {"client_id": "stand-client", "redirect_uri": REDIRECT, "state": "s",
              "code_challenge": "x", "code_challenge_method": "S256"} | extra  # fmt: skip

    assert yandex_client(fake).get("/ya/authorize", params=params).status_code == 400


def test_info_needs_a_token_and_unknown_route(fake: FakeAsu) -> None:
    client = yandex_client(fake)

    assert client.get("/ya/info").status_code == 401
    assert client.get("/ya/nothing").status_code == 404


def test_directory_pages_and_token(fake: FakeAsu) -> None:
    client = yandex_client(fake)
    url = "/ya/v1/directory/organizations/1/users"
    auth = {"Authorization": f"OAuth {STAND_360_TOKEN}"}

    first = client.get(url, params={"limit": 3, "offset": 0}, headers=auth).json()

    assert first["total"] == len([a for a in ACCOUNTS if a.in_org]) and len(first["items"]) == 3
    assert client.get(url).status_code == 403
    assert client.get("/ya/v1/directory/organizations/2/users", headers=auth).status_code == 404
    assert client.get(url, params={"limit": "x"}, headers=auth).status_code == 422


def test_yandex_and_asu_tokens_do_not_mix(fake: FakeAsu) -> None:
    client = yandex_client(fake)
    code = authorize(fake)
    ya_token = token(fake, code).json()["access_token"]

    # /ya не требует служебного токена ASU…
    assert client.get("/ya/info", headers={"Authorization": f"OAuth {ya_token}"}).status_code == 200
    # …а пути ASU не принимают токен Яндекса.
    asu = client.get("/api/internal/v1/core/company/",
                     headers={"Authorization": f"OAuth {ya_token}", "X-User-Id": "x"})  # fmt: skip
    assert asu.status_code == 401


def test_sync_blocks_the_account_fired_in_360(fake: FakeAsu, settings: LazySettings) -> None:
    fired = StaffMember.objects.get(yandex_login=account("fired").email)
    fired.yandex_uid = account("fired").uid
    from support.audit import SYSTEM, acting_as

    with acting_as(SYSTEM):
        fired.save()
    for login in ("lead", "operator1", "engineer"):
        staff = StaffMember.objects.get(yandex_login=account(login).email)
        staff.yandex_uid = account(login).uid
        with acting_as(SYSTEM):
            staff.save()

    with yandex.Yandex360Gateway(transport=httpx.WSGITransport(app=fake)) as directory:
        result = sync_yandex360(directory)

    assert result.blocked == (str(fired.id),)


# --- сотрудники стенда ---------------------------------------------------------------------


def test_seed_is_idempotent(fake: FakeAsu) -> None:
    staff, assignments = StaffMember.objects.count(), CompanyAssignment.objects.count()

    assert seed_staff.seed(timezone.now()) == (0, 0)

    assert (StaffMember.objects.count(), CompanyAssignment.objects.count()) == (staff, assignments)
    roles = set(StaffMember.objects.values_list("role", flat=True))
    assert roles == {"lead", "operator", "engineer", "auditor", "admin", "sales", "commercial"}
    assert assignments == 4
    assert StaffMember.objects.get(yandex_login=account("blocked").email).is_blocked


@pytest.mark.parametrize("environment", ["", "test", "prod"])
def test_seed_refuses_outside_the_stand(monkeypatch: pytest.MonkeyPatch, environment: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)

    with pytest.raises(NotStand):
        seed_staff.seed(timezone.now())

    assert not StaffMember.objects.exists()
    assert not AuditEntry.objects.filter(action=AuditAction.STAFF_CHANGED).exists()
