"""Стенд (#71): настоящие шлюзы консоли против заглушки ASU, без сети."""

from __future__ import annotations

import io
from datetime import date
from typing import Any
from uuid import UUID

import httpx
import pytest
from asu_s_sdk.utils.crypto import encrypt
from django.conf import settings
from django.core.management import call_command
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from stand import client_token
from stand.fake_asu import data
from stand.fake_asu.app import FakeAsu
from support.catalog.gateway import CatalogGateway
from support.catalog.sync import sync_calendar
from support.core.gateway import CoreGateway, CoreUnavailable
from support.help import gateway as help_gateway
from support.help.gateway import HelpGateway
from support.models import (
    CalendarDayCopy,
    CalendarYear,
    ClientCompany,
    ClientUser,
    CompanyMembership,
    KbArticle,
    KbSource,
    Ticket,
)
from support.notifications import tasks
from support.notifications.gateway import NotificationsGateway, NotificationsRejected
from support.services.applications import valid_inn
from support.services.tickets import TicketType

pytestmark = pytest.mark.django_db


@pytest.fixture
def fake() -> FakeAsu:
    return FakeAsu(settings.SECRET_KEY)


def transport(app: FakeAsu) -> httpx.WSGITransport:
    return httpx.WSGITransport(app=app)


@pytest.fixture
def synced(fake: FakeAsu, mocker: MockerFixture) -> FakeAsu:
    mocker.patch(
        "support.management.commands.core_sync.CoreGateway",
        side_effect=lambda: CoreGateway(transport=transport(fake)),
    )
    call_command("core_sync", stdout=io.StringIO())
    return fake


def user(key: str) -> UUID:
    return data.uid(f"user:{key}")


def company(key: str) -> UUID:
    return data.uid(f"company:{key}")


# --- Core ----------------------------------------------------------------------------------


def test_stand_inns_pass_the_checksum() -> None:
    # Форма заявки отвергает ИНН с неверной контрольной суммой: на стенде они должны быть верными (#155).
    inns = [o["itn"] for o in data.ORGANIZATIONS.values()]
    assert inns and all(valid_inn(inn) for inn in inns)


def test_core_sync_copies_the_stub(synced: FakeAsu) -> None:
    assert ClientCompany.objects.count() == 4
    assert ClientCompany.objects.get(id=company("monolit")).inn == "7701000001"
    assert ClientCompany.objects.get(id=company("new")).inn is None
    # Пользователь без компаний консоли в копию не попадает.
    assert ClientUser.objects.count() == len(data.USERS) - 1
    assert ClientUser.objects.get(id=user("blocked")).is_blocked is True
    assert ClientUser.objects.get(id=user("inactive")).is_active is False
    both = CompanyMembership.objects.filter(user_id=user("volkova"), removed_at__isnull=True)
    assert {m.company_id for m in both} == {company("monolit"), company("podryad")}
    assert not ClientUser.objects.filter(id=user("left")).exists()


def test_users_are_read_page_by_page(fake: FakeAsu) -> None:
    pages: list[str] = []

    def spy(request: httpx.Request) -> httpx.Response:
        pages.append(request.url.params["offset"])
        return transport(fake).handle_request(request)

    gateway = CoreGateway(transport=httpx.MockTransport(spy))

    found = list(gateway.users(page_size=5))

    assert len(found) == len(data.USERS)
    assert pages == ["0", "5", "10"]


def test_unknown_id_is_none(fake: FakeAsu) -> None:
    gateway = CoreGateway(transport=transport(fake))
    missing = UUID(int=1)

    assert gateway.company(missing) is None
    assert gateway.user(missing) is None
    assert gateway.inn(missing) is None


@pytest.mark.parametrize("header", [None, "Token garbage", "Token other", "Bearer x"])
def test_service_token_is_checked(fake: FakeAsu, header: str | None) -> None:
    headers = {"X-User-Id": "x"}
    if header == "Token other":
        header = f"Token {encrypt('чужой ключ', 'чужой ключ')}"
    if header:
        headers["Authorization"] = header
    client = httpx.Client(transport=transport(fake), base_url="http://fake")

    assert client.get("/api/internal/v1/core/company/", headers=headers).status_code == 401
    assert fake.outbox == []


def test_gateway_with_a_wrong_key_is_refused(fake: FakeAsu, mocker: MockerFixture) -> None:
    fake.secret_key = "другой ключ стенда, которого у консоли нет"

    with pytest.raises(CoreUnavailable, match="401"):
        CoreGateway(transport=transport(fake)).companies()


def test_core_requires_x_user_id_and_unknown_routes(fake: FakeAsu) -> None:
    token = {"Authorization": f"Token {encrypt(settings.SECRET_KEY, settings.SECRET_KEY)}"}
    client = httpx.Client(transport=transport(fake), base_url="http://fake", headers=token)

    assert client.get("/api/internal/v1/core/company/").status_code == 400
    assert client.get("/api/internal/v1/core/nothing/").status_code == 404
    assert client.post("/api/internal/v1/core/user/").status_code == 405
    assert client.get("/api/internal/v1/core/user/?limit=x").status_code == 400
    assert client.get(f"/api/internal/v1/core/user/?ids={user('orlov')}").json()["count"] == 1


def test_stub_permissions_only_for_members(fake: FakeAsu) -> None:
    gateway = CoreGateway(transport=transport(fake))
    forever = float("inf")

    granted = gateway.permissions(user("petrov"), company("monolit"), deadline=forever)

    assert [(p.module, p.actions) for p in granted] == [
        ("DISK", ("read", "create")),
        ("TASK", ("read", "approve")),
    ]
    assert gateway.permissions(user("petrov"), company("sever"), deadline=forever) == []


# --- CATALOG -------------------------------------------------------------------------------


def test_calendar_sync_takes_the_country_calendar(fake: FakeAsu) -> None:
    result = sync_calendar(date(2026, 12, 17), CatalogGateway(transport=transport(fake)))

    assert sorted(CalendarYear.objects.values_list("year", flat=True)) == [2026, 2027]
    assert result is not None
    assert CalendarYear.objects.get(year=2026).calendar_id == data.uid("calendar:ru-2026")
    assert CalendarDayCopy.objects.get(day=date(2026, 1, 5)).is_working is False
    assert CalendarDayCopy.objects.get(day=date(2026, 4, 30)).shortened_minutes == 480 - data.SHORT
    # Исключение календаря организации в копию не попало: 21.12.2026 — рабочий день.
    assert CalendarDayCopy.objects.get(day=date(2026, 12, 21)).is_working is True


def test_calendar_filters(fake: FakeAsu) -> None:
    token = {"Authorization": f"Token {encrypt(settings.SECRET_KEY, settings.SECRET_KEY)}"}
    client = httpx.Client(transport=transport(fake), base_url="http://fake", headers=token)
    url = "/api/internal/v1/planning/production_calendar/"

    years = client.get(url, params={"year_min": 2027, "year_max": 2027, "is_active": "true",
                                    "country_code": "RU"}).json()  # fmt: skip

    assert [c["year"] for c in years["results"]] == [2027]
    paged = client.get(url, params={"limit": 1, "offset": 1}).json()
    assert paged["count"] == 3 and paged["next"] and paged["previous"]
    every = client.get("/api/internal/v1/planning/calendar_exception/", params={"limit": 1000})
    assert every.json()["count"] == len(data.EXCEPTIONS)


# --- NOTIFICATIONS -------------------------------------------------------------------------


def test_notifications_land_in_the_outbox(
    synced: FakeAsu, mocker: MockerFixture, django_user_model: Any
) -> None:
    from support.models import StaffMember
    from support.services.visibility import StaffRole
    from support.tickets import operator_reply

    mocker.patch(
        "support.notifications.tasks.NotificationsGateway",
        side_effect=lambda: NotificationsGateway(transport=transport(synced)),
    )
    staff = StaffMember.objects.create(
        full_name="Иванова Анна", yandex_login="a@osla.example", role=StaffRole.OPERATOR
    )
    ticket = Ticket.objects.create(
        company_id=company("monolit"), author_id=user("petrov"), subject="Файл",
        type=TicketType.TECHNICAL,
    )  # fmt: skip
    message = operator_reply(ticket.id, staff, "Проверьте формат")

    tasks.send_in_app("reply", str(message.id))
    tasks.send_email("reply", str(message.id))

    in_app, email = synced.outbox
    assert (in_app["channel"], in_app["recipient_id"], in_app["channels"]) == (
        "in_app",
        str(user("petrov")),
        ["IN_APP"],
    )
    assert (email["channel"], email["email"]) == ("email", "petrov@example.test")
    assert email["message"] == "Проверьте формат"


def test_invalid_notification_is_rejected(fake: FakeAsu) -> None:
    gateway = NotificationsGateway(transport=transport(fake))

    with pytest.raises(NotificationsRejected, match="422"):
        gateway.email("", "Тема", "Текст")

    assert fake.outbox == []


def test_notification_body_must_be_json(fake: FakeAsu) -> None:
    token = {"Authorization": f"Token {encrypt(settings.SECRET_KEY, settings.SECRET_KEY)}"}
    client = httpx.Client(transport=transport(fake), base_url="http://fake", headers=token)

    response = client.post("/api/internal/v1/notifications/", content=b"{not json")

    assert response.status_code == 422
    assert [e["loc"][-1] for e in response.json()["detail"]] == ["recipient_id", "title"]


def test_outbox_is_readable_without_a_token(fake: FakeAsu) -> None:
    fake.outbox.append({"id": "1"})
    client = httpx.Client(transport=transport(fake), base_url="http://fake")

    assert client.get("/_stand/outbox/").json() == [{"id": "1"}]


# --- пропуск клиента -------------------------------------------------------------------------


def test_client_token_lets_a_stub_user_open_a_ticket(
    synced: FakeAsu, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "stand")
    mocker.patch("support.tickets.after_hours_reply", return_value="Вне рабочего времени")
    token = client_token.issue(user("smirnova"), company("monolit"), role="engineer")
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    response = api.post(
        "/api/v1/client/tickets/",
        {"subject": "Не открывается файл", "type": "technical", "text": "Ошибка 500"},
        format="json",
    )

    assert response.status_code == 201
    assert Ticket.objects.get(id=response.json()["id"]).context["role"] == "engineer"


@pytest.mark.parametrize("environment", ["", "test", "prod", "dev"])
def test_client_token_refuses_outside_the_stand(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)

    with pytest.raises(client_token.NotStand):
        client_token.issue(user("smirnova"), company("monolit"))


def test_client_token_without_a_role(monkeypatch: pytest.MonkeyPatch) -> None:
    from rest_framework_simplejwt.tokens import AccessToken

    monkeypatch.setenv("ENVIRONMENT", "stand")

    claims = AccessToken(client_token.issue(user("orlov"), company("sever")))  # type: ignore[arg-type]  # строка — штатный вход

    assert claims["user_id"] == str(user("orlov")) and "role" not in claims
    assert claims["company_id"] == str(company("sever"))


# --- HELP ----------------------------------------------------------------------------------


def test_help_sync_copies_published_stub_guides(fake: FakeAsu, mocker: MockerFixture) -> None:
    mocker.patch.object(help_gateway, "PAGE_SIZE", 2)  # три страницы списка
    mocker.patch(
        "support.management.commands.help_sync.HelpGateway",
        side_effect=lambda: HelpGateway(transport=transport(fake)),
    )
    call_command("help_sync", stdout=io.StringIO())
    stored = {a.id: a for a in KbArticle.objects.filter(source=KbSource.HELP)}
    assert set(stored) == {g["id"] for g in data.GUIDES if g["status"] == "ACTIVE"}
    invite = stored[str(data.uid("guide:invite"))]
    assert invite.category == "Компания и сотрудники"
    assert invite.related == [str(data.uid("guide:roles"))]
    assert stored[str(data.uid("guide:plain"))].category == ""


def test_stub_guide_unknown_id_is_none(fake: FakeAsu) -> None:
    assert HelpGateway(transport=transport(fake)).guide(data.uid("guide:нет")) is None
