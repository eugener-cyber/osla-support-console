"""Настройки берутся из окружения и не пускают опасные значения вне local/test (ADR-0006)."""

from __future__ import annotations

import runpy
import tomllib
from pathlib import Path
from typing import Any

import pytest
from django.core.exceptions import ImproperlyConfigured

SRC_DIR = Path(__file__).resolve().parents[3]
SETTINGS_FILE = SRC_DIR / "project" / "settings.py"
PROD_KEY = "k" * 32

BASE_ENV = {
    "ENVIRONMENT": "test",
    "DJANGO_SECRET_KEY": "short",
    "DEBUG": "false",
    "ALLOWED_HOSTS": "support.example, ,localhost",
    "POSTGRES_NAME": "n",
    "POSTGRES_USER": "u",
    "POSTGRES_PASSWORD": "p",
    "POSTGRES_HOST": "h",
    "POSTGRES_PORT": "5432",
    "REDIS_HOST": "redis://r:6379/0",
}


def load(monkeypatch: pytest.MonkeyPatch, **overrides: str | None) -> dict[str, Any]:
    env = {**BASE_ENV, **overrides}
    for name, value in env.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    return runpy.run_path(str(SETTINGS_FILE))


def test_test_environment_loads_with_dev_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch)

    assert settings["IS_DEV"] is True
    assert settings["ALLOWED_HOSTS"] == ["support.example", "localhost"]
    assert settings["SECURE_SSL_REDIRECT"] is False
    assert settings["SECURE_HSTS_SECONDS"] == 0
    assert settings["SIMPLE_JWT"]["SIGNING_KEY"] == "short"


def test_version_comes_from_pyproject(monkeypatch: pytest.MonkeyPatch) -> None:
    with (SRC_DIR.parent / "pyproject.toml").open("rb") as pyproject:
        expected = tomllib.load(pyproject)["tool"]["poetry"]["version"]

    settings = load(monkeypatch)

    assert settings["VERSION"] == expected
    assert settings["SPECTACULAR_SETTINGS"]["VERSION"] == expected


def test_production_turns_on_https_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch, ENVIRONMENT="Prod", DJANGO_SECRET_KEY=PROD_KEY)

    assert settings["ENVIRONMENT"] == "prod"
    assert settings["IS_DEV"] is False
    assert settings["SECURE_SSL_REDIRECT"] is False
    assert settings["SECURE_HSTS_SECONDS"] == 31_536_000
    assert settings["SECURE_HSTS_INCLUDE_SUBDOMAINS"] is True
    assert settings["SECURE_PROXY_SSL_HEADER"] == ("HTTP_X_FORWARDED_PROTO", "https")
    assert settings["CSRF_COOKIE_SECURE"] is True


@pytest.mark.parametrize("name", sorted(BASE_ENV.keys() - {"DEBUG"}))
def test_missing_required_variable_stops_startup(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    with pytest.raises(ImproperlyConfigured, match=name):
        load(monkeypatch, **{name: None})


@pytest.mark.parametrize("value", ['["*"]', '"support.example"'])
def test_allowed_hosts_in_json_stops_startup(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    with pytest.raises(ImproperlyConfigured, match="не JSON"):
        load(monkeypatch, ALLOWED_HOSTS=value)


def test_blank_required_variable_stops_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        load(monkeypatch, DJANGO_SECRET_KEY="   ")


def test_short_secret_key_outside_dev_stops_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ImproperlyConfigured, match="32"):
        load(monkeypatch, ENVIRONMENT="stage", DJANGO_SECRET_KEY="k" * 31)


def test_short_secret_key_is_allowed_in_legacy_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch, ENVIRONMENT="dev", DJANGO_SECRET_KEY="k")

    assert settings["SECRET_KEY"] == "k"
    # dev — стенд в кластере: отладка в нём так же запрещена.
    assert settings["IS_DEV"] is False


def test_secret_key_of_exactly_32_chars_is_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch, ENVIRONMENT="stage", DJANGO_SECRET_KEY=PROD_KEY)["SECRET_KEY"]


def test_debug_is_off_when_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch, DEBUG=None)["DEBUG"] is False


def test_debug_allowed_in_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch, DEBUG="True")["DEBUG"] is True


def test_debug_outside_dev_stops_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ImproperlyConfigured, match="DEBUG"):
        load(monkeypatch, ENVIRONMENT="prod", DJANGO_SECRET_KEY=PROD_KEY, DEBUG="true")


def test_unclear_debug_value_stops_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ImproperlyConfigured, match="DEBUG"):
        load(monkeypatch, DEBUG="1")


@pytest.mark.parametrize("name", ["YANDEX_OAUTH_HOST", "YANDEX_LOGIN_HOST", "YANDEX_360_HOST"])
def test_plain_http_yandex_host_outside_stand_stops_startup(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    with pytest.raises(ImproperlyConfigured, match=name):
        load(monkeypatch, ENVIRONMENT="prod", DJANGO_SECRET_KEY=PROD_KEY, **{name: "http://x"})


def test_plain_http_yandex_host_is_allowed_on_the_stand(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(
        monkeypatch, ENVIRONMENT="stand", DJANGO_SECRET_KEY=PROD_KEY,
        YANDEX_OAUTH_HOST="http://127.0.0.1:8090/ya/",
    )  # fmt: skip

    assert settings["YANDEX_OAUTH_HOST"] == "http://127.0.0.1:8090/ya"
    assert settings["YANDEX_360_HOST"] == "https://cloud-api.yandex.net"


@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.5"])
def test_bad_event_retention_stops_startup(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    with pytest.raises(ImproperlyConfigured, match="PRODUCT_EVENT_RETENTION_DAYS"):
        load(monkeypatch, PRODUCT_EVENT_RETENTION_DAYS=value)


def test_event_retention_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    assert (
        load(monkeypatch, PRODUCT_EVENT_RETENTION_DAYS=" 30 ")["PRODUCT_EVENT_RETENTION_DAYS"] == 30
    )


FUNNEL = ["FUNNEL_TEAM_USERS", "FUNNEL_ACTIVE_USERS", "FUNNEL_ACTIVE_WINDOW_DAYS",
          "FUNNEL_REGULAR_WEEKS", "QUEUE_FINAL_DAYS", "APPLICATION_SPAM_RETENTION_DAYS",
          "APPLICATION_REJECTED_RETENTION_DAYS", "WEBHOOK_ERROR_RETENTION_DAYS"]  # fmt: skip


@pytest.mark.parametrize("name", FUNNEL)
@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.5", ""])
def test_bad_funnel_rule_stops_startup(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    with pytest.raises(ImproperlyConfigured, match=name):
        load(monkeypatch, **{name: value})


def test_funnel_rules_default_and_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    defaults = load(monkeypatch)
    assert [defaults[name] for name in FUNNEL] == [3, 3, 7, 3, 30, 30, 365, 7]
    assert load(monkeypatch, FUNNEL_REGULAR_WEEKS=" 4 ")["FUNNEL_REGULAR_WEEKS"] == 4


def test_application_email_and_console_url(monkeypatch: pytest.MonkeyPatch) -> None:
    defaults = load(monkeypatch)
    assert (defaults["APPLICATION_EMAIL_ENABLED"], defaults["CONSOLE_PUBLIC_URL"]) == (True, "")
    custom = load(
        monkeypatch, APPLICATION_EMAIL_ENABLED="false", CONSOLE_PUBLIC_URL=" https://c.test/ "
    )
    assert (custom["APPLICATION_EMAIL_ENABLED"], custom["CONSOLE_PUBLIC_URL"]) == (
        False,
        "https://c.test",
    )
    with pytest.raises(ImproperlyConfigured, match="APPLICATION_EMAIL_ENABLED"):
        load(monkeypatch, APPLICATION_EMAIL_ENABLED="нет")


def test_site_intake_is_off_without_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch, SITE_INTAKE_TOKENS=None)["SITE_INTAKE_TOKENS"] == ()


def test_two_site_tokens_for_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    tokens = load(monkeypatch, SITE_INTAKE_TOKENS=f" {'a' * 32} , {'b' * 40} ")

    assert tokens["SITE_INTAKE_TOKENS"] == ("a" * 32, "b" * 40)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("a" * 31, "не короче 32"),
        (f"{'a' * 16} {'a' * 16}", "без пробелов"),
        (f"{'a' * 32},{'a' * 32}", "не должны повторяться"),
        (f"{'a' * 32},{'b' * 32},{'c' * 32}", "не больше 2"),
        (f"{'a' * 32},", "не короче 32"),
    ],
)
def test_weak_site_tokens_stop_startup(
    monkeypatch: pytest.MonkeyPatch, value: str, message: str
) -> None:
    with pytest.raises(ImproperlyConfigured, match=message):
        load(monkeypatch, SITE_INTAKE_TOKENS=value)


def test_audit_anchor_emails(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch)["AUDIT_ANCHOR_EMAILS"] == ()
    found = load(monkeypatch, AUDIT_ANCHOR_EMAILS=" ib1@osla.example, ,ib2@osla.example ")
    assert found["AUDIT_ANCHOR_EMAILS"] == ("ib1@osla.example", "ib2@osla.example")


@pytest.mark.parametrize("value", ["не-адрес", "ib@osla.example,@osla"])
def test_bad_audit_anchor_email_stops_startup(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    with pytest.raises(ImproperlyConfigured, match="AUDIT_ANCHOR_EMAILS"):
        load(monkeypatch, AUDIT_ANCHOR_EMAILS=value)


def test_staff_networks(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch)["STAFF_NETWORKS"] == ()
    found = load(monkeypatch, STAFF_NETWORKS=" 10.20.0.0/16, ,2001:db8::/32", NUM_PROXIES="2")
    assert [str(n) for n in found["STAFF_NETWORKS"]] == ["10.20.0.0/16", "2001:db8::/32"]


@pytest.mark.parametrize("value", ["10.20.0.1/16", "10.20.0.0/33", "офис"])
def test_bad_staff_network_stops_startup(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    with pytest.raises(ImproperlyConfigured, match="STAFF_NETWORKS: неверная сеть"):
        load(monkeypatch, STAFF_NETWORKS=value, NUM_PROXIES="1")


def test_staff_networks_need_a_trusted_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch, NUM_PROXIES="0")["STAFF_NETWORKS"] == ()
    with pytest.raises(ImproperlyConfigured, match="NUM_PROXIES ≥ 1"):
        load(monkeypatch, STAFF_NETWORKS="10.20.0.0/16", NUM_PROXIES="0")


def test_kb_source_defaults_to_packages_and_help_host_is_optional(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = load(monkeypatch, KB_SOURCE=None, ASU_S_HELP_HOST=None)
    assert settings["KB_SOURCE"] == "package" and settings["ASU_S_HELP_HOST"] == ""


def test_help_source_needs_help_host(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ImproperlyConfigured, match="ASU_S_HELP_HOST"):
        load(monkeypatch, KB_SOURCE="help", ASU_S_HELP_HOST=" ")
    settings = load(monkeypatch, KB_SOURCE=" help ", ASU_S_HELP_HOST="http://help.local")
    assert settings["KB_SOURCE"] == "help" and settings["ASU_S_HELP_HOST"] == "http://help.local"


@pytest.mark.parametrize("value", ["HELP", "zip", "", "package,help"])
def test_unknown_kb_source_stops_startup(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    with pytest.raises(ImproperlyConfigured, match="KB_SOURCE"):
        load(monkeypatch, KB_SOURCE=value)


def test_cors_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch)["CORS_ALLOWED_ORIGINS"] == ()
    raw = "https://app.osla.example, https://b.example:8443,http://localhost:5173"
    assert load(monkeypatch, CORS_ALLOWED_ORIGINS=raw)["CORS_ALLOWED_ORIGINS"] == (
        "https://app.osla.example",
        "https://b.example:8443",
        "http://localhost:5173",
    )


@pytest.mark.parametrize(
    "value",
    ["*", '["https://a.example"]', "a.example", "https://a.example/", "https://a.example/app",
     "https://A.example", "https://a.example:443", "http://a.example:80", "https://*.a.example"],
)  # fmt: skip
def test_unsafe_or_unmatchable_cors_origin(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    with pytest.raises(ImproperlyConfigured, match="CORS_ALLOWED_ORIGINS"):
        load(monkeypatch, CORS_ALLOWED_ORIGINS=value)


def test_cors_requires_https_outside_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ImproperlyConfigured, match="CORS_ALLOWED_ORIGINS"):
        load(
            monkeypatch,
            ENVIRONMENT="stage",
            DJANGO_SECRET_KEY=PROD_KEY,
            CORS_ALLOWED_ORIGINS="http://app.osla.example",
        )
