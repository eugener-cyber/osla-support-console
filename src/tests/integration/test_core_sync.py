"""Копия данных Core: шлюз, синхронизация и первичная загрузка (WP4a, #56)."""

from __future__ import annotations

import io
from uuid import UUID, uuid4

import pytest
from django.core.management import call_command
from pytest_mock import MockerFixture

from support.core.gateway import CoreUnavailable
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


def test_refresh_dispatches_by_model(core: FakeCore, caplog: pytest.LogCaptureFixture) -> None:
    c = core.add("companies", company())
    u = core.add("users", user(c["id"]))
    gateway = core.gateway()

    assert refresh(CoreModel.COMPANY, as_uuid(c), gateway=gateway).result == "saved"
    member_id = UUID(u["company_users"][0]["id"])
    # Членство неизвестно и user_id нет — связать не с чем: unresolved и предупреждение.
    assert refresh(CoreModel.COMPANY_USER, member_id, gateway=gateway).result == "unresolved"
    assert f"Членство {member_id} неизвестно" in caplog.text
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


def test_copies_read_as_names(core: FakeCore) -> None:
    c = core.add("companies", company())
    u = core.add("users", user(c["id"]))
    refresh_company(as_uuid(c), core.gateway())
    refresh_user(as_uuid(u), core.gateway())

    assert str(ClientCompany.objects.get()) == "СК Монолит"
    assert str(ClientUser.objects.get()) == "Петров Пётр Петрович"


def test_core_sync_finds_records_gone_from_core(core: FakeCore, mocker: MockerFixture) -> None:
    kept, gone = core.add("companies", company()), core.add("companies", company())
    stays, leaves = core.add("users", user(kept["id"])), core.add("users", user(kept["id"]))
    mocker.patch("support.management.commands.core_sync.CoreGateway", return_value=core.gateway())
    call_command("core_sync", stdout=io.StringIO())
    del core.companies[gone["id"]]
    del core.users[leaves["id"]]

    out = io.StringIO()
    call_command("core_sync", stdout=out)

    assert "Компании: сохранено 1, пропавших в Core 1" in out.getvalue()
    assert "помечено удалёнными 1" in out.getvalue()
    assert ClientCompany.objects.get(id=gone["id"]).removed_at is not None
    assert ClientUser.objects.get(id=leaves["id"]).removed_at is not None
    assert ClientUser.objects.get(id=stays["id"]).removed_at is None


def test_core_sync_rereads_a_user_skipped_between_pages(
    core: FakeCore, mocker: MockerFixture
) -> None:
    """Пользователь выпал из прохода (сдвиг страниц), но в Core он есть: не помечать удалённым."""
    c = core.add("companies", company())
    skipped = core.add("users", user(c["id"]))
    mocker.patch("support.management.commands.core_sync.CoreGateway", return_value=core.gateway())
    call_command("core_sync", stdout=io.StringIO())
    skipped["full_name"] = "Новое имя"
    gateway = core.gateway()
    mocker.patch.object(gateway, "users", return_value=iter([]))  # проход его не встретил
    mocker.patch("support.management.commands.core_sync.CoreGateway", return_value=gateway)

    out = io.StringIO()
    call_command("core_sync", "--users", stdout=out)

    assert "Пользователи: сохранено 1" in out.getvalue()
    copy = ClientUser.objects.get(id=skipped["id"])
    assert (copy.removed_at, copy.full_name) == (None, "Новое имя")
