"""Каркас сервиса: проверки работоспособности, вход по JWT ASU, схема API, деплой-проверки."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import jwt
import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.test import override_settings
from pytest_mock import MockerFixture
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

SRC_DIR = Path(__file__).resolve().parents[2]


def production_settings(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Настройки, которые сервис получил бы в prod (файл настроек исполняется заново)."""
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("DJANGO_SECRET_KEY", "p" * 50)
    return runpy.run_path(str(SRC_DIR / "project" / "settings.py"))


@pytest.fixture
def client() -> APIClient:
    return APIClient()


def console_staff() -> Any:
    from support.audit import SYSTEM, acting_as
    from support.models import StaffMember

    with acting_as(SYSTEM):
        return StaffMember.objects.create(
            full_name="Л", yandex_login=f"{uuid4().hex[:8]}@osla.example", role="lead"
        )


def asu_token() -> str:
    """JWT, как его выдаёт ASU: подписан общим ключом, полезная нагрузка — пользователь."""
    token = AccessToken()
    token["user_id"] = str(uuid4())
    token["company_id"] = str(uuid4())
    token["role"] = "operator"
    return str(token)


def foreign_token() -> str:
    """Та же полезная нагрузка, но подпись чужим ключом."""
    payload: dict[str, Any] = jwt.decode(asu_token(), options={"verify_signature": False})
    return jwt.encode(payload, "x" * 32 + "-foreign", algorithm="HS256")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health_answers_without_token(client: APIClient) -> None:
    response = client.get("/health/")

    assert response.status_code == 200
    assert response.json() == "ok"


@pytest.mark.django_db
def test_ready_checks_database_and_cache_without_token(client: APIClient) -> None:
    assert client.get("/ready/").status_code == 200


@pytest.mark.django_db
def test_ready_reports_unavailable_cache(client: APIClient, mocker: MockerFixture) -> None:
    broken = MagicMock()
    broken.__getitem__.return_value.set.side_effect = ConnectionError("redis down")
    mocker.patch("asu_s_sdk.django.health.views.caches", broken)

    assert client.get("/ready/").status_code == 503


def test_internal_http_call_is_not_redirected_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prod = production_settings(monkeypatch)

    with override_settings(
        SECURE_SSL_REDIRECT=prod["SECURE_SSL_REDIRECT"], ALLOWED_HOSTS=["asu-support-main"]
    ):
        response = APIClient().get("/health/", HTTP_HOST="asu-support-main")

    assert response.status_code == 200


@pytest.mark.parametrize("path", ["/api/v1/schema/", "/api/docs/"])
def test_api_without_token_is_401(client: APIClient, path: str) -> None:
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("path", ["/api/v1/schema/", "/api/docs/"])
def test_api_with_foreign_signature_is_401(client: APIClient, path: str) -> None:
    assert client.get(path, headers=bearer(foreign_token())).status_code == 401


def test_api_with_malformed_token_is_401(client: APIClient) -> None:
    assert client.get("/api/v1/schema/", headers=bearer("not-a-jwt")).status_code == 401


def test_asu_token_does_not_open_the_schema(client: APIClient) -> None:
    # Схему и документацию читают только сотрудники консоли (#148).
    assert client.get("/api/v1/schema/", headers=bearer(asu_token())).status_code == 401
    assert client.get("/api/docs/", headers=bearer(asu_token())).status_code == 401


@pytest.mark.django_db
def test_schema_for_staff(client: APIClient) -> None:
    client.force_authenticate(user=console_staff())
    response = client.get("/api/v1/schema/?format=json")

    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "OSLA Support Console API"
    # drf-spectacular дописывает версию API из NamespaceVersioning.
    assert schema["info"]["version"] == f"{settings.VERSION} (v1)"
    assert not any(path.startswith(("/health", "/ready", "/api/docs")) for path in schema["paths"])


@pytest.mark.django_db
def test_docs_for_staff(client: APIClient) -> None:
    client.force_authenticate(user=console_staff())
    response = client.get("/api/docs/")

    assert response.status_code == 200
    assert b"OSLA Support Console API" in response.content
    assert b"/api/v1/schema/" in response.content


def test_entry_points_load() -> None:
    from project.asgi import application as asgi_app
    from project.celery import app as celery_app
    from project.wsgi import application as wsgi_app

    assert asgi_app is not None and wsgi_app is not None
    assert celery_app.conf.broker_url == settings.REDIS_HOST
    assert celery_app.conf.broker_transport_options == {"global_keyprefix": "SUPPORT"}


@pytest.mark.django_db
def test_no_missing_migrations() -> None:
    call_command("makemigrations", "--check", "--dry-run", verbosity=0)


def test_deploy_check_passes_in_production() -> None:
    env = {
        **os.environ,
        "ENVIRONMENT": "prod",
        # Django предупреждает о ключах короче 50 символов (security.W009).
        "DJANGO_SECRET_KEY": "Prod-like-key-" + uuid4().hex + uuid4().hex,
        "DEBUG": "false",
        "ALLOWED_HOSTS": "support.example",
    }
    result = subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
        cwd=SRC_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_openapi_schema_builds_without_warnings(tmp_path: Path) -> None:
    """Эндпоинт без описания (extend_schema) роняет сборку схемы, а не пропадает из неё молча."""
    target = tmp_path / "schema.json"

    call_command(
        "spectacular",
        "--api-version",
        "v1",
        "--validate",
        "--fail-on-warn",
        "--format",
        "openapi-json",
        "--file",
        str(target),
    )

    paths = json.loads(target.read_text())["paths"]
    assert "/api/v1/audit/entries/" in paths


# --- порог лимита входа (#151) ---


def test_login_rate_defaults_to_twenty_per_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STAFF_LOGIN_RATE", raising=False)
    config = production_settings(monkeypatch)
    assert config["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"]["staff_login"] == "20/min"


@pytest.mark.parametrize("rate", ["10/min", "20/min", "20/hour"])
def test_production_accepts_a_stricter_login_rate(
    monkeypatch: pytest.MonkeyPatch, rate: str
) -> None:
    monkeypatch.setenv("STAFF_LOGIN_RATE", rate)
    assert production_settings(monkeypatch)["STAFF_LOGIN_RATE"] == rate


@pytest.mark.parametrize("rate", ["21/min", "600/min", "1/sec"])
def test_production_refuses_a_looser_login_rate(monkeypatch: pytest.MonkeyPatch, rate: str) -> None:
    monkeypatch.setenv("STAFF_LOGIN_RATE", rate)
    with pytest.raises(ImproperlyConfigured, match="не больше 20 запросов в минуту"):
        production_settings(monkeypatch)


def test_stand_may_loosen_the_login_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STAFF_LOGIN_RATE", "600/min")
    monkeypatch.setenv("ENVIRONMENT", "stand")
    monkeypatch.setenv("DJANGO_SECRET_KEY", "p" * 50)
    config = runpy.run_path(str(SRC_DIR / "project" / "settings.py"))
    assert config["STAFF_LOGIN_RATE"] == "600/min"


@pytest.mark.parametrize("rate", ["600/minute", "abc", "0/min", "/min", "20", "²/min"])
def test_malformed_login_rate_stops_the_start(monkeypatch: pytest.MonkeyPatch, rate: str) -> None:
    monkeypatch.setenv("STAFF_LOGIN_RATE", rate)
    with pytest.raises(ImproperlyConfigured) as error:
        production_settings(monkeypatch)
    assert "ожидается <число>/<sec|min|hour|day>" in str(error.value)
