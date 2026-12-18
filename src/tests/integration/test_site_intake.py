"""Приём заявок с сайта по сервисному токену: токен, тело, повтор, журнал, частота (#118)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.exceptions import ParseError
from rest_framework.test import APIClient

from support.api import intake
from support.applications import NewApplication, receive_site_application
from support.models import Application, ApplicationEvent, AuditAction, AuditEntry
from support.notifications import tasks
from support.services.applications import ApplicationSource
from tests.integration.test_applications_service import staff

pytestmark = pytest.mark.django_db

URL = "/api/intake/v1/applications/"
TOKEN, NEXT = "s" * 32, "n" * 40
INN = "7707083893"


@pytest.fixture(autouse=True)
def tokens(settings: Any) -> Iterator[None]:
    settings.SITE_INTAKE_TOKENS = (TOKEN, NEXT)
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def delay(mocker: MockerFixture) -> MagicMock:
    mock: MagicMock = mocker.patch.object(tasks.send_application_notice, "delay")
    return mock


def body(**over: Any) -> dict[str, Any]:
    return {
        "organization": "ООО «Ромашка»",
        "inn": INN,
        "contactName": "Иванова Анна",
        "contactPhone": "+7 900 123-45-67",
        "contactEmail": "anna@example.test",
        "services": "Задачник",
        "consentVersion": "2026-12",
        "consentAt": timezone.now().isoformat(),
        "siteRequestId": "site-1",
    } | over


def post(payload: Any, token: str | None = TOKEN, **extra: Any) -> Any:
    client = APIClient()
    if token is not None:
        extra["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    raw = payload.decode("latin-1") if isinstance(payload, bytes) else json.dumps(payload)
    return client.generic("POST", URL, raw, content_type="application/json", **extra)


def created() -> list[AuditEntry]:
    return [
        entry
        for entry in AuditEntry.objects.filter(action=AuditAction.APPLICATION_CHANGED)
        if entry.details.get("action") == "created"
    ]


# --- токен ---


@pytest.mark.parametrize(
    "header",
    [None, "Bearer", f"Token {TOKEN}", "Bearer wrong", "Bearer ключ-не-ascii", f"bearer {TOKEN}"],
)
def test_without_a_valid_token_it_is_401(header: str | None) -> None:
    extra = {} if header is None else {"HTTP_AUTHORIZATION": header}

    response = post(body(), token=None, **extra)

    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "Bearer"
    assert not Application.objects.exists()


def test_the_second_token_works_too(delay: MagicMock) -> None:
    assert post(body(), token=NEXT).status_code == 201


def test_empty_setting_turns_intake_off(settings: Any) -> None:
    settings.SITE_INTAKE_TOKENS = ()

    assert post(body()).status_code == 404
    assert post(body(), token=None).status_code == 404


# --- приём ---


def test_new_application_is_assigned_journaled_and_answers_only_the_number(
    delay: MagicMock, django_capture_on_commit_callbacks: Callable[..., Any]
) -> None:
    manager = staff()

    with django_capture_on_commit_callbacks(execute=True):
        response = post(body())

    app = Application.objects.get()
    assert response.status_code == 201 and response.json() == {"number": app.number}
    assert (app.source, app.assignee, app.consent_version) == ("site", manager, "2026-12")
    assert app.site_request_id == "site-1" and app.consent_at is not None
    delay.assert_called_once_with(str(app.pk), str(manager.pk))
    [entry] = created()
    assert entry.actor_id is None  # система
    assert entry.details == {"number": app.number, "action": "created", "source": "site",
                             "assignee": str(manager.pk)}  # fmt: skip


def test_repeat_returns_the_same_number_without_a_second_mail_or_journal(
    delay: MagicMock, django_capture_on_commit_callbacks: Callable[..., Any]
) -> None:
    staff()
    with django_capture_on_commit_callbacks(execute=True):
        first = post(body())
    with django_capture_on_commit_callbacks(execute=True):
        again = post(body(organization="Другая", inn="500100732259"))

    assert again.status_code == 201 and again.json() == first.json()
    assert Application.objects.count() == 1 and Application.objects.get().organization != "Другая"
    assert delay.call_count == 1 and len(created()) == 1
    assert ApplicationEvent.objects.filter(kind="created").count() == 1


def test_known_inn_gets_the_same_kind_of_answer(delay: MagicMock) -> None:
    staff()
    first = post(body())
    second = post(body(siteRequestId="site-2"))

    assert second.status_code == 201 and set(second.json()) == set(first.json()) == {"number"}
    assert second.json()["number"] != first.json()["number"]


def test_service_refuses_a_non_site_application() -> None:
    data = NewApplication(
        source=ApplicationSource.PHONE, received_at=timezone.now(), organization="О", inn=INN,
        contact_name="К", contact_phone="+7 900",
    )  # fmt: skip

    with pytest.raises(ValueError, match="site"):
        receive_site_application(data)


# --- ограничение модели ---


def row(**over: Any) -> Application:
    fields: dict[str, Any] = {
        "number": 990001, "received_at": timezone.now(), "organization": "О", "inn": INN,
        "contact_name": "К", "contact_phone": "+7 900", "source": "site",
        "consent_version": "2026-12", "consent_at": timezone.now(), "site_request_id": "row-1",
    }  # fmt: skip
    return Application(**(fields | over))


@pytest.mark.parametrize(
    "over",
    [
        {"consent_version": None},
        {"consent_at": None},
        {"site_request_id": None},
        {"source": "phone"},
        {"source": "phone", "consent_version": None, "consent_at": None},
    ],
)
def test_database_keeps_consent_only_on_site_applications(over: dict[str, Any]) -> None:
    # full_clean при приёме не проверяет site_request_id, поэтому сторожит сама база.
    with pytest.raises(IntegrityError, match="application_consent_iff_site"):
        with transaction.atomic():
            row(**over).save()


def test_database_accepts_both_valid_shapes() -> None:
    row().save()
    row(number=990002, source="phone", consent_version=None, consent_at=None,
        site_request_id=None).save()  # fmt: skip

    assert Application.objects.count() == 2


# --- тело и поля ---


def test_declared_length_over_the_limit_is_413() -> None:
    response = post(body(services="x" * (intake.MAX_BODY_BYTES + 1)))

    assert response.status_code == 413 and not Application.objects.exists()


def test_reads_no_more_than_the_limit_plus_one_byte() -> None:
    read = MagicMock(return_value=b"x" * (intake.MAX_BODY_BYTES + 1))
    request = SimpleNamespace(_request=SimpleNamespace(META={}, read=read))

    with pytest.raises(intake.TooLarge):
        intake._body(request)  # type: ignore[arg-type]
    read.assert_called_once_with(intake.MAX_BODY_BYTES + 1)


@pytest.mark.parametrize("length", ["abc", "²", "-1"])
def test_strange_content_length_is_400(length: str) -> None:
    request = SimpleNamespace(_request=SimpleNamespace(META={"CONTENT_LENGTH": length}))

    with pytest.raises(ParseError):
        intake._body(request)  # type: ignore[arg-type]


DEEP = intake.MAX_BODY_BYTES // 2 - 1  # самая глубокая вложенность, что влезает в лимит


@pytest.mark.parametrize("raw", [b"{", b"\xff", b"[1, 2]", b'"text"', b"[" * DEEP + b"]" * DEEP])
def test_body_must_be_a_json_object(raw: bytes) -> None:
    response = post(raw)

    assert response.status_code == 400


def test_too_deep_json_is_400_not_500(mocker: MockerFixture) -> None:
    # C-сканер CPython 3.14 справляется с любой вложенностью в 16 КиБ, а сканер на чистом
    # Python (сборка без _json) поднимает RecursionError — его и подменяем.
    mocker.patch("support.api.intake.json.loads", side_effect=RecursionError)
    request = SimpleNamespace(_request=SimpleNamespace(META={}, read=lambda size: b"[]"))

    with pytest.raises(ParseError, match="вложенность"):
        intake._body(request)  # type: ignore[arg-type]


def test_unknown_field_is_400() -> None:
    response = post(body(ip="10.0.0.1"))

    assert response.status_code == 400 and response.json() == {"ip": ["Неизвестное поле"]}


SECRET = "ЭХО-12345"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("inn", SECRET),
        ("contactEmail", SECRET),
        ("contactPhone", SECRET),
        ("consentAt", SECRET),
        ("consentAt", (timezone.now() + timedelta(days=1)).isoformat()),
        ("organization", SECRET * 40),
        ("siteRequestId", SECRET * 10),
    ],
)
def test_errors_do_not_echo_what_was_sent(field: str, value: Any) -> None:
    response = post(body(**{field: value}))

    assert response.status_code == 400
    assert SECRET not in response.content.decode() and str(value) not in response.content.decode()
    assert not Application.objects.exists()


def test_phone_or_email_is_required() -> None:
    response = post(body(contactPhone="", contactEmail=""))

    assert response.status_code == 400 and "телефон или почту" in response.content.decode()


# --- частота ---


def test_more_than_30_a_minute_per_token_is_429(delay: MagicMock) -> None:
    staff()
    answers = [post(body(siteRequestId=f"r{i}")).status_code for i in range(31)]
    other = post(body(siteRequestId="other"), token=NEXT)

    assert answers[:30] == [201] * 30 and answers[30] == 429
    assert other.status_code == 201  # у второго токена свой счётчик


def test_card_shows_the_consent_to_the_staff(delay: MagicMock) -> None:
    manager = staff()
    post(body())
    app = Application.objects.get()
    client = APIClient()
    client.force_authenticate(user=manager)  # type: ignore[arg-type]

    card = client.get(f"/api/v1/applications/{app.pk}/").json()

    assert card["consent"]["version"] == "2026-12" and card["consent"]["at"] is not None
