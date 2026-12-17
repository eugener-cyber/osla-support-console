"""Сверка блокировок с Яндекс 360 и шлюзы Яндекса (#47, ADR-0002)."""

from __future__ import annotations

import base64
import hashlib
import logging
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from pytest_mock import MockerFixture

from support.audit import SYSTEM, acting_as
from support.models import AuditAction, AuditEntry, StaffMember
from support.services.visibility import StaffRole
from support.tasks import sync_yandex360_task
from support.yandex import gateway as yandex
from support.yandex.gateway import Pkce, Yandex360Gateway, YandexContractError
from support.yandex.sync import sync_yandex360

pytestmark = pytest.mark.django_db


class FakeYandex:
    """Каталог 360 за ``httpx.MockTransport``."""

    def __init__(self) -> None:
        self.org: list[dict[str, Any]] = []
        self.fail: str | None = None
        self.requests: list[httpx.Request] = []

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail and self.fail in request.url.path:
            raise httpx.ConnectError("нет сети")
        assert request.url.path == "/v1/directory/organizations/1001/users"
        assert request.headers["Authorization"] == "OAuth test-360-token"
        limit, offset = int(request.url.params["limit"]), int(request.url.params["offset"])
        items = self.org[offset : offset + limit]
        return httpx.Response(
            200, json={"limit": limit, "offset": offset, "total": len(self.org), "items": items}
        )


@pytest.fixture
def ya(mocker: MockerFixture) -> FakeYandex:
    fake = FakeYandex()
    mocker.patch(
        "support.yandex.sync.Yandex360Gateway",
        side_effect=lambda: Yandex360Gateway(transport=fake.transport()),
    )
    return fake


def staff(login: str, **over: Any) -> StaffMember:
    with acting_as(SYSTEM):
        return StaffMember.objects.create(
            **({"full_name": "Иванова Анна", "yandex_login": login, "role": StaffRole.OPERATOR}
               | over)
        )  # fmt: skip


# --- сверка с 360 --------------------------------------------------------------------------


def test_sync_blocks_absent_and_disabled(ya: FakeYandex) -> None:
    keep = staff("keep@osla.example", yandex_uid="1")
    off = staff("off@osla.example", yandex_uid="2")
    gone = staff("gone@osla.example", yandex_uid="3")
    unbound = staff("new@osla.example")
    others = [staff(f"x{i}@osla.example", yandex_uid=str(10 + i)) for i in range(3)]
    ya.org = [
        {"id": "1", "is_enabled": True, "is_2fa_enabled": True},
        {"id": "2", "is_enabled": False, "is_2fa_enabled": True},
        *({"id": str(10 + i), "is_enabled": True, "is_2fa_enabled": False} for i in range(3)),
    ]

    result = sync_yandex360(Yandex360Gateway(transport=ya.transport()))

    blocked = set(StaffMember.objects.filter(is_blocked=True).values_list("id", flat=True))
    assert blocked == {off.id, gone.id}
    assert {keep.id, unbound.id, *(o.id for o in others)}.isdisjoint(blocked)
    assert set(result.blocked) == {str(off.id), str(gone.id)}
    assert AuditEntry.objects.filter(action=AuditAction.STAFF_BLOCKED_BY_360).count() == 2


def test_sync_reads_every_page(ya: FakeYandex) -> None:
    ya.org = [{"id": str(i), "is_enabled": True, "is_2fa_enabled": True} for i in range(250)]
    staff("last@osla.example", yandex_uid="249")

    result = sync_yandex360(Yandex360Gateway(transport=ya.transport()))

    assert result.checked == 250 and result.blocked == ()
    pages = [r.url.params["offset"] for r in ya.requests]
    assert pages == ["0", "100", "200"]


@pytest.mark.parametrize("case", ["empty", "too_many"])
def test_sync_refuses_mass_blocking(
    ya: FakeYandex, case: str, caplog: pytest.LogCaptureFixture
) -> None:
    for i in range(4):
        staff(f"s{i}@osla.example", yandex_uid=str(i))
    ya.org = [] if case == "empty" else [{"id": "0", "is_enabled": True, "is_2fa_enabled": True}]

    with caplog.at_level(logging.ERROR):
        result = sync_yandex360(Yandex360Gateway(transport=ya.transport()))

    assert result.refused == case
    assert not StaffMember.objects.filter(is_blocked=True).exists()
    assert "блокировки не применены" in caplog.text


def test_sync_task_on_failures_blocks_nobody(
    ya: FakeYandex, caplog: pytest.LogCaptureFixture
) -> None:
    staff("a@osla.example", yandex_uid="1")
    ya.fail = "/directory/"

    with caplog.at_level(logging.ERROR):
        sync_yandex360_task()

    assert not StaffMember.objects.filter(is_blocked=True).exists()
    assert "Сверка с Яндекс 360 не выполнена" in caplog.text


@pytest.mark.parametrize("status", [401, 403])
def test_revoked_360_token_is_a_failure(status: int) -> None:
    gateway = Yandex360Gateway(transport=httpx.MockTransport(lambda r: httpx.Response(status)))

    with pytest.raises(yandex.YandexUnavailable, match=str(status)):
        list(gateway.users())


@pytest.mark.parametrize(
    "body",
    [
        {"items": [], "total": "x"},
        {"items": [], "total": 5},
        {"items": [{"id": True, "is_enabled": True, "is_2fa_enabled": True}], "total": 1},
        "not json",
    ],
    ids=["bad-total", "short", "bad-id", "not-json"],
)
def test_broken_directory_answers(body: Any) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if body == "not json":
            return httpx.Response(200, content=b"<html>")
        return httpx.Response(200, json=body)

    with pytest.raises(YandexContractError):
        list(Yandex360Gateway(transport=httpx.MockTransport(answer)).users())


def test_unexpected_token_status_and_network() -> None:
    def server_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502)

    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("нет сети")

    with pytest.raises(yandex.YandexUnavailable, match="502"):
        yandex.YandexIdGateway(transport=httpx.MockTransport(server_error)).exchange("c", "v")
    with pytest.raises(yandex.YandexUnavailable, match="недоступен"):
        yandex.YandexIdGateway(transport=httpx.MockTransport(offline)).exchange("c", "v")


def test_pkce_challenge_matches_the_verifier() -> None:
    pkce = Pkce.new()

    digest = base64.urlsafe_b64encode(hashlib.sha256(pkce.verifier.encode()).digest())
    assert pkce.challenge == digest.rstrip(b"=").decode() and 43 <= len(pkce.verifier) <= 128


def test_yandex_id_gateway(settings: Any) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            form = parse_qs(request.content.decode())
            assert form["code_verifier"] == ["v"] and form["client_secret"] == ["test-secret"]
            return httpx.Response(200, json={"access_token": "ya-token"})
        assert request.headers["Authorization"] == "OAuth ya-token"
        return httpx.Response(200, json={"id": 1130000012345678, "login": "anna"})

    ids = yandex.YandexIdGateway(transport=httpx.MockTransport(answer))
    pkce = Pkce.new()

    url = urlparse(ids.authorize_url("st", pkce))
    query = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://oauth.yandex.ru/authorize"
    assert query["code_challenge"] == [pkce.challenge] and query["code_challenge_method"] == [
        "S256"
    ]
    assert query["state"] == ["st"] and query["redirect_uri"] == [settings.YANDEX_REDIRECT_URI]
    profile = ids.profile(ids.exchange("c", "v"))
    assert (profile.uid, profile.login, profile.email) == ("1130000012345678", "anna", None)


def test_refused_code_and_bad_profile() -> None:
    refused = yandex.YandexIdGateway(
        transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"error": "bad_code"}))
    )
    with pytest.raises(yandex.YandexRefused):
        refused.exchange("c", "v")

    broken = yandex.YandexIdGateway(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"login": "anna"}))
    )
    with pytest.raises(YandexContractError, match="info.id"):
        broken.profile("t")


def test_find() -> None:
    fake = FakeYandex()
    fake.org = [{"id": "7", "is_enabled": True, "is_2fa_enabled": False}]
    gateway = Yandex360Gateway(transport=fake.transport())

    assert gateway.find("7") == yandex.OrgUser("7", True, False)
    assert gateway.find("8") is None
