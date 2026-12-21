"""Вход и staff API только из сети OSLA (#73, ADR-0002, раздел «Сеть»)."""

from __future__ import annotations

from datetime import datetime
from ipaddress import ip_network
from typing import Any

import pytest
from rest_framework.test import APIClient

from support.api.permissions import OUTSIDE_NETWORK
from support.audit import SYSTEM, acting_as
from support.models import AuditAction, AuditEntry, StaffMember
from support.services.visibility import StaffRole
from tests.integration.test_yandex_login import (  # noqa: F401  # фикстуры ya, now, working_days
    FakeYandex,
    _staff_urls,
    denied,
    login,
    now,
    staff,
    working_days,
    ya,
)

pytestmark = pytest.mark.django_db

OFFICE = "10.20.0.0/16"
INSIDE = "10.20.3.4"
OUTSIDE = "203.0.113.7"
PROXY = "10.255.0.9"  # nginx образа интерфейса


@pytest.fixture
def networks(settings: Any) -> None:
    settings.STAFF_NETWORKS = (ip_network(OFFICE), ip_network("2001:db8::/32"))
    settings.REST_FRAMEWORK = settings.REST_FRAMEWORK | {"NUM_PROXIES": 1}


def via(address: str) -> dict[str, str]:
    """Заголовки запроса через nginx образа: адрес клиента — последний в X-Forwarded-For."""
    return {"HTTP_X_FORWARDED_FOR": address, "REMOTE_ADDR": PROXY}


class From(APIClient):
    def __init__(self, address: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.defaults.update(via(address))


# --- вход ----------------------------------------------------------------------------------------


def test_login_from_the_office(
    networks: None, ya: FakeYandex, now: datetime, working_days: None
) -> None:
    staff()

    assert login(From(INSIDE)).path == "/"


def test_login_from_outside_is_refused_and_journaled(networks: None, ya: FakeYandex) -> None:
    response = From(OUTSIDE).get("/auth/yandex/login/")

    assert response.status_code == 302
    assert response["Location"] == "/login?error=network"
    assert denied("network") == [{"reason": "network", "login": ""}]
    assert OUTSIDE not in str(AuditEntry.objects.values_list("details", flat=True))


def test_callback_from_outside_is_refused(networks: None, ya: FakeYandex) -> None:
    response = From(OUTSIDE).get("/auth/yandex/callback/", {"code": "c", "state": "s"})

    assert response["Location"] == "/login?error=network"


def test_spoofed_left_address_does_not_help(networks: None, ya: FakeYandex) -> None:
    client = APIClient(HTTP_X_FORWARDED_FOR=f"{INSIDE}, {OUTSIDE}", REMOTE_ADDR=PROXY)

    assert client.get("/auth/yandex/login/")["Location"] == "/login?error=network"


@pytest.mark.parametrize("address", ["", "не-адрес"])
def test_unparsable_address_is_outside(networks: None, ya: FakeYandex, address: str) -> None:
    client = APIClient(HTTP_X_FORWARDED_FOR=address, REMOTE_ADDR=address)

    assert client.get("/auth/yandex/login/")["Location"] == "/login?error=network"


def test_ipv6_network(networks: None, ya: FakeYandex) -> None:
    assert "network" not in From("2001:db8::5").get("/auth/yandex/login/")["Location"]


def test_rate_limit_comes_first(networks: None, ya: FakeYandex, settings: Any) -> None:
    settings.REST_FRAMEWORK = settings.REST_FRAMEWORK | {
        "DEFAULT_THROTTLE_RATES": settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        | {"staff_login": "1/min"}
    }
    client = From(OUTSIDE)
    client.get("/auth/yandex/login/")

    assert client.get("/auth/yandex/login/")["Location"] == "/login?error=too_many"
    assert len(denied("network")) == 1


def test_no_networks_no_check(ya: FakeYandex) -> None:
    assert "network" not in From(OUTSIDE).get("/auth/yandex/login/")["Location"]


# --- staff API -----------------------------------------------------------------------------------


@pytest.fixture
def admin() -> StaffMember:
    with acting_as(SYSTEM):
        return StaffMember.objects.create(
            full_name="Админ", yandex_login="admin@osla.example", role=StaffRole.ADMIN
        )


def as_staff(member: StaffMember, address: str) -> APIClient:
    client = From(address)
    client.force_authenticate(user=member)  # type: ignore[arg-type]
    return client


ROUTES = [*_staff_urls(), "/api/v1/schema/", "/api/docs/"]


@pytest.mark.parametrize("url", ROUTES)
def test_every_staff_route_is_closed_outside(networks: None, admin: StaffMember, url: str) -> None:
    response = as_staff(admin, OUTSIDE).get(url)

    assert response.status_code == 403, url
    assert response.data == {"detail": OUTSIDE_NETWORK, "code": "outside_network"}


def test_routes_cover_schema_and_docs() -> None:
    assert {"/api/v1/me/", "/api/v1/schema/", "/api/docs/", "/api/v1/staff/"} <= set(ROUTES)


def test_inside_the_office_staff_api_works(networks: None, admin: StaffMember) -> None:
    assert as_staff(admin, INSIDE).get("/api/v1/me/").status_code == 200


def test_outside_is_journaled_once_per_session(networks: None, admin: StaffMember) -> None:
    client = as_staff(admin, OUTSIDE)
    for _ in range(3):
        client.get("/api/v1/me/")

    entries = AuditEntry.objects.filter(action=AuditAction.NETWORK_DENIED)
    assert [(e.actor_id, e.actor_role) for e in entries] == [(admin.id, "admin")]


def test_client_api_and_intake_are_not_checked(networks: None) -> None:
    # Без пропуска клиента и токена сайта — свои отказы (401), не отказ по сети.
    assert From(OUTSIDE).get("/api/v1/client/tickets/").status_code == 401
    intake = From(OUTSIDE).post("/api/intake/v1/applications/", {})
    assert "сети OSLA" not in intake.content.decode()
