"""Лимиты частоты и доступ к документации API (решения Архитектора 20.12.2026, #148)."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from django.contrib.sessions.models import Session
from django.utils import timezone
from rest_framework.test import APIClient

from support.models import AuditAction, AuditEntry, CompanyAssignment, StaffMember
from support.services.visibility import StaffRole
from tests.integration.test_client_tickets_api import NEW, client_user, company, jwt_client
from tests.integration.test_contacts import company as contacts_company
from tests.integration.test_contacts import member
from tests.integration.test_yandex_login import FakeYandex, ya  # noqa: F401 — фикстура

pytestmark = pytest.mark.django_db

LOGIN, CALLBACK = "/auth/yandex/login/", "/auth/yandex/callback/"


def journal() -> int:
    return AuditEntry.objects.count()


# --- вход (M1) ---


def test_login_limit_redirects_without_journal_or_session(ya: FakeYandex) -> None:
    client = APIClient()
    for _ in range(20):
        assert client.get(LOGIN).status_code == 302
    entries, sessions = journal(), Session.objects.count()

    stranger = APIClient()  # новая сессия была бы видна по числу строк
    for path in (LOGIN, CALLBACK):
        response = stranger.get(path)
        assert response["Location"] == "/login?error=too_many"

    assert (journal(), Session.objects.count()) == (entries, sessions)


def test_login_and_callback_share_one_counter_per_address(ya: FakeYandex) -> None:
    client = APIClient()
    for _ in range(10):
        client.get(LOGIN)
        client.get(CALLBACK)
    assert client.get(LOGIN)["Location"] == "/login?error=too_many"
    other = APIClient(REMOTE_ADDR="10.0.0.2")
    assert other.get(LOGIN).status_code == 302
    assert "too_many" not in other.get(LOGIN)["Location"]


def test_callback_without_a_started_login_is_not_journaled(ya: FakeYandex) -> None:
    response = APIClient().get(CALLBACK, {"code": "c0de", "state": "x"})
    assert response["Location"] == "/login?error=state"
    assert not AuditEntry.objects.filter(action=AuditAction.STAFF_LOGIN_DENIED).exists()


def test_callback_with_a_foreign_state_is_journaled(ya: FakeYandex) -> None:
    client = APIClient()
    client.get(LOGIN)
    response = client.get(CALLBACK, {"code": "c0de", "state": "чужой"})
    assert response["Location"] == "/login?error=state"
    [entry] = AuditEntry.objects.filter(action=AuditAction.STAFF_LOGIN_DENIED)
    assert entry.details["reason"] == "state"


def test_pending_login_session_lives_ten_minutes(ya: FakeYandex) -> None:
    client = APIClient()
    client.get(LOGIN)
    assert client.session.get_expiry_age() == 600


def test_forwarded_address_counts_by_the_trusted_proxy_part(ya: FakeYandex, settings: Any) -> None:
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}

    def via_proxy(forwarded: str) -> APIClient:
        return APIClient(HTTP_X_FORWARDED_FOR=forwarded, REMOTE_ADDR="10.0.0.1")

    for n in range(20):  # левую часть подделывает клиент, правую дописал ingress
        assert "too_many" not in via_proxy(f"1.1.1.{n}, 203.0.113.7").get(LOGIN)["Location"]
    again = via_proxy("9.9.9.9, 203.0.113.7")
    assert again.get(LOGIN)["Location"] == "/login?error=too_many"
    other = via_proxy("9.9.9.9, 203.0.113.8")
    assert "too_many" not in other.get(LOGIN)["Location"]


# --- обращения клиентов и письма (L5) ---


def test_client_ticket_limit_is_twenty_per_hour_and_reading_is_free() -> None:
    home = company()
    api = jwt_client(client_user(home).id, home.id)
    for _ in range(20):
        assert api.post("/api/v1/client/tickets/", NEW, format="json").status_code == 201
    refused = api.post("/api/v1/client/tickets/", NEW, format="json")
    assert refused.status_code == 429
    assert "Слишком много новых обращений" in str(refused.json())
    assert api.get("/api/v1/client/tickets/").status_code == 200


def test_contact_message_limit_is_thirty_per_hour(mocker: Any) -> None:
    mocker.patch("support.api.contacts.notify_after_commit")
    operator = StaffMember.objects.create(
        full_name="АМ", yandex_login=f"{uuid4().hex[:8]}@osla.example", role=StaffRole.OPERATOR
    )
    target = contacts_company()
    CompanyAssignment.objects.create(
        company_id=target.id, operator=operator, starts_at=timezone.now()
    )
    user = member(target)
    api = APIClient()
    api.force_authenticate(user=operator)  # type: ignore[arg-type]
    url = f"/api/v1/companies/{target.id}/contacts/"
    body = {"userId": str(user.id), "text": "Право выдано"}
    for _ in range(30):
        assert api.post(url, body, format="json").status_code == 201
    refused = api.post(url, body, format="json")
    assert refused.status_code == 429
    assert "Слишком много писем" in str(refused.json())
    assert api.get(url).status_code == 200


# --- документация API (L3) ---


@pytest.mark.parametrize("path", ["/api/v1/schema/", "/api/docs/"])
def test_client_pass_does_not_open_the_api_docs(path: str) -> None:
    home = company()
    assert jwt_client(client_user(home).id, home.id).get(path).status_code == 401


@pytest.mark.parametrize("path", ["/api/v1/schema/", "/api/docs/"])
def test_staff_session_opens_the_api_docs(path: str) -> None:
    staff = StaffMember.objects.create(
        full_name="Л", yandex_login=f"{uuid4().hex[:8]}@osla.example", role=StaffRole.LEAD
    )
    api = APIClient()
    api.force_authenticate(user=staff)  # type: ignore[arg-type]
    assert api.get(path).status_code == 200
    blocked = StaffMember.objects.create(
        full_name="Б",
        yandex_login=f"{uuid4().hex[:8]}@osla.example",
        role=StaffRole.LEAD,
        is_blocked=True,
        blocked_at=timezone.now(),
    )
    api.force_authenticate(user=blocked)  # type: ignore[arg-type]
    assert api.get(path).status_code == 403


def test_login_rate_comes_from_settings(ya: FakeYandex, settings: Any) -> None:
    rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
    settings.REST_FRAMEWORK = {
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {**rates, "staff_login": "3/min"},
    }
    client = APIClient()
    for _ in range(3):
        assert "too_many" not in client.get(LOGIN)["Location"]
    assert client.get(LOGIN)["Location"] == "/login?error=too_many"
