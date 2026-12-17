"""Шлюз к внутреннему API Core (WP4a, #56): заголовки, коды ответа, строгий разбор."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest
from pytest_mock import MockerFixture

from support.core.gateway import CoreContractError, CoreGateway, CoreUnavailable
from tests.integration.fake_core import FakeCore, as_uuid, company, organization, user


@pytest.fixture
def core() -> FakeCore:
    return FakeCore()


def test_gateway_sends_service_headers(core: FakeCore) -> None:
    c = core.add("companies", company())

    core.gateway().company(as_uuid(c))

    sent = core.requests[0]
    assert sent.url.host == "core.test"
    assert sent.headers["X-User-Id"] == "00000000-0000-0000-0000-000000000001"
    assert sent.headers["Authorization"].startswith("Token ")


def test_gateway_returns_none_for_404_and_raises_for_server_errors(core: FakeCore) -> None:
    assert core.gateway().user(uuid4()) is None

    core.fail = 503
    with pytest.raises(CoreUnavailable, match="503"):
        core.gateway().user(uuid4())
    assert len(core.requests) == 2  # без повторов SDK: повтор решает вызывающий


@pytest.mark.parametrize("status", [400, 422, 500])
def test_gateway_treats_every_error_status_as_failure(core: FakeCore, status: int) -> None:
    core.fail = status

    with pytest.raises(CoreUnavailable, match=str(status)):
        core.gateway().company(uuid4())


def test_gateway_rejects_non_json(core: FakeCore) -> None:
    core.on_request = lambda request: None
    core.fail = None
    gateway = CoreGateway(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html>"))
    )

    with pytest.raises(CoreUnavailable, match="не JSON"):
        gateway.user(uuid4())


def test_gateway_reports_network_failure(core: FakeCore) -> None:
    def down(request: httpx.Request) -> None:
        raise httpx.ConnectError("нет связи", request=request)

    core.on_request = down

    with pytest.raises(CoreUnavailable, match="недоступен"):
        core.gateway().company(uuid4())


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"email": None}, r"user\.email: ожидалась строка"),
        ({"is_blocked": "нет"}, r"user\.is_blocked: ожидалось true/false"),
        ({"id": "42"}, r"user\.id: ожидался UUID"),
        ({"created_at": "2026-12-01T09:00:00"}, r"user\.created_at: дата без часового пояса"),
        ({"created_at": "вчера"}, r"user\.created_at: ожидалась дата"),
        ({"company_users": {}}, r"user\.company_users: ожидался список"),
        (
            {"company_users": [{"id": str(uuid4())}]},
            r"user\.company_users\[0\]\.company_id: поле отсутствует",
        ),
        ({"company_users": ["x"]}, r"user\.company_users\[0\]: ожидался объект"),
    ],
)
def test_gateway_rejects_unexpected_shapes_with_field_name(
    core: FakeCore, override: dict[str, object], message: str
) -> None:
    u = core.add("users", user(str(uuid4())) | override | {"id": override.get("id", str(uuid4()))})

    with pytest.raises(CoreContractError, match=message):
        core.gateway().user(u["id"])


def test_company_list_must_be_an_array(core: FakeCore, mocker: MockerFixture) -> None:
    mocker.patch.object(CoreGateway, "_call", return_value={"results": []})

    with pytest.raises(CoreContractError, match="ожидался массив"):
        core.gateway().companies()


def test_production_gateway_uses_settings_and_real_transport() -> None:
    from asu_s_sdk.connectors.asu_s.core.user import AsuCoreUserConnector

    connector = CoreGateway()._connector(AsuCoreUserConnector)

    assert connector.client_options["base_url"] == "http://core.test"
    assert "transport" not in connector.client_options
    # Обход опирается на это: транспорт SDK создаёт клиента из того же словаря (ADR-0007).
    assert connector.transport.client_options is connector.client_options
    assert connector.max_retries == 0


def test_companies_and_inn(core: FakeCore) -> None:
    org = core.add("organizations", organization())
    blank = core.add("organizations", organization(itn=""))
    nulled = core.add("organizations", organization(itn=None))
    core.add("companies", company(main_organization_id=org["id"]))
    gateway = core.gateway()

    [found] = gateway.companies()

    assert found.main_organization_id == as_uuid(org)
    assert gateway.inn(as_uuid(org)) == "7701234567"
    assert gateway.inn(as_uuid(blank)) is None
    assert gateway.inn(as_uuid(nulled)) is None
    assert gateway.inn(uuid4()) is None


def test_users_are_read_page_by_page(core: FakeCore) -> None:
    for _ in range(5):
        core.add("users", user(str(uuid4())))

    found = list(core.gateway().users(page_size=2))

    assert len(found) == 5
    offsets = [r.url.params["offset"] for r in core.requests]
    assert offsets == ["0", "2", "4"]
    assert {r.url.params["limit"] for r in core.requests} == {"2"}


def test_empty_user_list_stops(core: FakeCore) -> None:
    assert list(core.gateway().users()) == []
    assert core.requests[0].url.params["limit"] == "200"
