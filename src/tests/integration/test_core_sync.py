"""Копия данных Core: шлюз, синхронизация и первичная загрузка (WP4a, #56)."""

from __future__ import annotations

import io
from uuid import UUID, uuid4

import httpx
import pytest
from django.core.management import call_command
from pytest_mock import MockerFixture

from support.core.gateway import CoreContractError, CoreGateway, CoreUnavailable
from support.core.sync import CoreModel, refresh, refresh_company, refresh_user
from support.models import ClientCompany, ClientUser, CompanyMembership
from tests.integration.fake_core import FakeCore, as_uuid, company, organization, user

pytestmark = pytest.mark.django_db


@pytest.fixture
def core() -> FakeCore:
    return FakeCore()


def active(user_id: UUID) -> set[UUID]:
    return set(
        CompanyMembership.objects.filter(user_id=user_id, removed_at=None).values_list(
            "company_id", flat=True
        )
    )


# --- шлюз ------------------------------------------------------------------------------------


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


# --- компании --------------------------------------------------------------------------------


def test_company_is_copied_with_inn_and_nothing_extra(core: FakeCore) -> None:
    org = core.add("organizations", organization())
    c = core.add("companies", company(main_organization_id=org["id"], type="CONTRACTOR"))

    assert refresh_company(as_uuid(c), core.gateway()).result == "saved"

    copy = ClientCompany.objects.get(id=c["id"])
    assert (copy.name, copy.type, copy.inn) == ("СК Монолит", "CONTRACTOR", "7701234567")
    assert copy.core_created_at.isoformat() == "2026-12-01T06:00:00.123456+00:00"
    assert not hasattr(copy, "phone") and not hasattr(copy, "email")


@pytest.mark.parametrize("org", [None, "empty-inn", "missing-org"])
def test_company_without_inn(core: FakeCore, org: str | None) -> None:
    org_id = None
    if org == "empty-inn":
        org_id = core.add("organizations", organization(itn=None))["id"]
    if org == "missing-org":
        org_id = str(uuid4())
    c = core.add("companies", company(main_organization_id=org_id))

    refresh_company(as_uuid(c), core.gateway())

    assert ClientCompany.objects.get(id=c["id"]).inn is None


def test_company_update_removal_and_return(core: FakeCore) -> None:
    c = core.add("companies", company())
    gateway = core.gateway()
    refresh_company(as_uuid(c), gateway)

    c["name"] = "СК Монолит-2"
    refresh_company(as_uuid(c), gateway)
    assert ClientCompany.objects.get(id=c["id"]).name == "СК Монолит-2"

    del core.companies[c["id"]]
    assert refresh_company(as_uuid(c), gateway).result == "removed"
    assert refresh_company(as_uuid(c), gateway).result == "unchanged"
    assert ClientCompany.objects.get(id=c["id"]).removed_at is not None

    core.add("companies", c)
    refresh_company(as_uuid(c), gateway)
    assert ClientCompany.objects.get(id=c["id"]).removed_at is None
    assert ClientCompany.objects.count() == 1


def test_core_failure_leaves_the_copy_untouched(core: FakeCore) -> None:
    c = core.add("companies", company())
    refresh_company(as_uuid(c), core.gateway())
    c["name"] = "Новое имя"
    core.fail = 500

    with pytest.raises(CoreUnavailable):
        refresh_company(as_uuid(c), core.gateway())

    assert ClientCompany.objects.get(id=c["id"]).name == "СК Монолит"


# --- пользователи ----------------------------------------------------------------------------


def test_user_is_copied_with_memberships_and_only_name_and_email(core: FakeCore) -> None:
    a, b = str(uuid4()), str(uuid4())
    u = core.add("users", user(a, b))

    refresh_user(as_uuid(u), core.gateway())

    copy = ClientUser.objects.get(id=u["id"])
    assert (copy.full_name, copy.email) == ("Петров Пётр Петрович", "petrov@example.test")
    assert not hasattr(copy, "phone") and not hasattr(copy, "middle_name")
    assert active(copy.id) == {UUID(a), UUID(b)}


def test_memberships_follow_core(core: FakeCore) -> None:
    a, b = str(uuid4()), str(uuid4())
    u = core.add("users", user(a, b))
    gateway = core.gateway()
    refresh_user(as_uuid(u), gateway)
    left = u["company_users"].pop(0)

    refresh_user(as_uuid(u), gateway)
    assert active(as_uuid(u)) == {UUID(b)}

    u["company_users"].append(left)  # вернули в компанию — то же членство в Core
    refresh_user(as_uuid(u), gateway)
    assert active(as_uuid(u)) == {UUID(a), UUID(b)}
    assert CompanyMembership.objects.count() == 2


def test_user_outside_companies_is_not_copied_and_leaving_all_marks_removed(core: FakeCore) -> None:
    lone = core.add("users", user())
    gateway = core.gateway()
    assert refresh_user(as_uuid(lone), gateway).result == "unchanged"
    assert not ClientUser.objects.exists()

    u = core.add("users", user(str(uuid4())))
    refresh_user(as_uuid(u), gateway)
    u["company_users"] = []

    assert refresh_user(as_uuid(u), gateway).result == "removed"
    assert ClientUser.objects.get(id=u["id"]).removed_at is not None
    assert active(as_uuid(u)) == set()


def test_user_deleted_in_core_is_marked_removed(core: FakeCore) -> None:
    u = core.add("users", user(str(uuid4())))
    refresh_user(as_uuid(u), core.gateway())
    del core.users[u["id"]]

    assert refresh_user(as_uuid(u), core.gateway()).result == "removed"


# --- общий вход для событий ------------------------------------------------------------------


def test_refresh_dispatches_by_model(core: FakeCore) -> None:
    c = core.add("companies", company())
    u = core.add("users", user(c["id"]))
    gateway = core.gateway()

    assert refresh(CoreModel.COMPANY, as_uuid(c), gateway=gateway).result == "saved"
    member_id = UUID(u["company_users"][0]["id"])
    # Членство неизвестно и user_id нет — обновлять нечего.
    assert refresh(CoreModel.COMPANY_USER, member_id, gateway=gateway).result == "unchanged"
    # С user_id — перечитывается пользователь.
    assert (
        refresh(CoreModel.COMPANY_USER, member_id, user_id=as_uuid(u), gateway=gateway).result
        == "saved"
    )
    # Членство уже в копии — пользователь находится по нему.
    u["company_users"] = []
    assert refresh(CoreModel.COMPANY_USER, member_id, gateway=gateway).result == "removed"


@pytest.mark.parametrize(
    "model", [CoreModel.COMPANY_USER_ROLE, CoreModel.ROLE_PERMISSION, CoreModel.USER_INVITE]
)
def test_models_without_source_are_deferred(core: FakeCore, model: CoreModel) -> None:
    assert refresh(model, uuid4(), gateway=core.gateway()).result == "deferred"
    assert core.requests == []


# --- первичная загрузка ----------------------------------------------------------------------


def test_core_sync_loads_everything_and_rerun_does_not_duplicate(
    core: FakeCore, mocker: MockerFixture
) -> None:
    companies = [core.add("companies", company()) for _ in range(3)]
    for i in range(5):
        core.add("users", user(companies[i % 3]["id"]))
    core.add("users", user())  # вне компаний — не копируется
    mocker.patch("support.management.commands.core_sync.CoreGateway", return_value=core.gateway())
    mocker.patch("support.core.gateway.USERS_PAGE_SIZE", 2)
    mocker.patch.object(type(core.gateway()).users, "__defaults__", (2,))

    out = io.StringIO()
    call_command("core_sync", stdout=out)
    call_command("core_sync", stdout=out)

    assert "Компании: сохранено 3" in out.getvalue()
    assert (
        "Пользователи: сохранено 5, вне компаний пропущено 1, помечено удалёнными 0"
        in out.getvalue()
    )
    assert (ClientCompany.objects.count(), ClientUser.objects.count()) == (3, 5)
    pages = [r for r in core.requests if r.url.path.endswith("/user/")]
    assert len(pages) == 6  # 6 пользователей по 2 на страницу, два запуска


def test_core_sync_parts(core: FakeCore, mocker: MockerFixture) -> None:
    core.add("companies", company())
    mocker.patch("support.management.commands.core_sync.CoreGateway", return_value=core.gateway())
    out = io.StringIO()

    call_command("core_sync", "--companies", stdout=out)
    call_command("core_sync", "--users", stdout=out)

    assert "Компании" in out.getvalue() and "Пользователи: сохранено 0" in out.getvalue()


def test_production_gateway_uses_settings_and_real_transport() -> None:
    from asu_s_sdk.connectors.asu_s.core.user import AsuCoreUserConnector

    connector = CoreGateway()._connector(AsuCoreUserConnector)

    assert connector.client_options["base_url"] == "http://core.test"
    assert "transport" not in connector.client_options
    assert connector.max_retries == 0


def test_copies_read_as_names(core: FakeCore) -> None:
    c = core.add("companies", company())
    u = core.add("users", user(c["id"]))
    refresh_company(as_uuid(c), core.gateway())
    refresh_user(as_uuid(u), core.gateway())

    assert str(ClientCompany.objects.get()) == "СК Монолит"
    assert str(ClientUser.objects.get()) == "Петров Пётр Петрович"
