"""Журнал запросов gunicorn не пишет строку запроса и Referer (#153)."""

import runpy
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

from gunicorn.config import Config
from gunicorn.glogging import Logger

CONF = Path(__file__).resolve().parents[2] / "gunicorn.conf.py"


def test_format_has_no_query_string_or_referer() -> None:
    access_format = runpy.run_path(str(CONF))["access_log_format"]
    for atom in ("%(r)s", "%(q)s", "%(f)s", "%({"):
        assert atom not in access_format


def test_access_line_shows_the_path_without_parameters() -> None:
    config = Config()
    config.set("access_log_format", runpy.run_path(str(CONF))["access_log_format"])
    logger = Logger(config)
    environ = {
        "REQUEST_METHOD": "GET",
        "RAW_URI": "/auth/yandex/callback/?code=secret-code&state=s",
        "PATH_INFO": "/auth/yandex/callback/",
        "QUERY_STRING": "code=secret-code&state=s",
        "SERVER_PROTOCOL": "HTTP/1.1",
        "REMOTE_ADDR": "203.0.113.7",
        "HTTP_REFERER": "https://console.example/portfolio?query=secret-search",
        "HTTP_USER_AGENT": "pytest",
    }
    request = SimpleNamespace(headers=[("REFERER", environ["HTTP_REFERER"])])
    response = SimpleNamespace(status="302 Found", response_length=0, sent=0, headers=[])
    atoms = logger.atoms(response, request, environ, timedelta(milliseconds=5))

    line = config.access_log_format % atoms

    assert "/auth/yandex/callback/" in line and "302" in line
    assert "secret" not in line
