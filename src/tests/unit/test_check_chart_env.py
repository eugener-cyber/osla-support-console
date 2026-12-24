"""Тесты scripts/check_chart_env.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_chart_env", REPO_ROOT / "scripts" / "check_chart_env.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_chart_env = _load()

VALUES = """\
image:
  tag: ""
secretKeys:
  - DJANGO_SECRET_KEY
env:
  ENVIRONMENT: stage
  # комментарий
  REDIS_HOST: ""
api:
  POSTGRES_HOST: x
"""
HELPERS = 'ALLOWED_HOSTS: {{ join "," $hosts | quote }}\n'


def test_required_reads_require_and_hosts() -> None:
    settings = '_require("ENVIRONMENT")\n_hosts("ALLOWED_HOSTS")\nos.environ.get("X")\n'
    assert check_chart_env.required(settings) == {"ENVIRONMENT", "ALLOWED_HOSTS"}


def test_provided_takes_env_secrets_and_template_keys_only() -> None:
    keys = check_chart_env.provided(VALUES, HELPERS)
    assert keys == {"DJANGO_SECRET_KEY", "ENVIRONMENT", "REDIS_HOST", "ALLOWED_HOSTS"}


def test_real_chart_covers_settings() -> None:
    assert check_chart_env.main() == 0
