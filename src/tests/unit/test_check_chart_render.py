"""Тесты scripts/check_chart_render.py на коротком образце вывода helm template."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_chart_render", REPO_ROOT / "scripts" / "check_chart_render.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _load()


def _pod(kind: str, name: str, extra: str = "") -> str:
    return f"""---
apiVersion: apps/v1
kind: {kind}
metadata:
  name: {name}
  labels:
    app.kubernetes.io/name: osla-console
spec:
{extra}  template:
    spec:
      securityContext:
        runAsNonRoot: true
        fsGroup: 101
      containers:
        - name: c
          image: r/api:1
          envFrom:
            - configMapRef:
                name: rel-env-migrate
            - secretRef:
                name: s
          securityContext:
            readOnlyRootFilesystem: true
          volumeMounts:
            - name: conf
              mountPath: /etc/nginx/conf.d
"""


def _cm(name: str, hook: bool, hosts: str = "a,b", redis: str = "redis://r:6379/0") -> str:
    annotations = "  annotations:\n    helm.sh/hook: pre-install\n" if hook else ""
    return f"""---
apiVersion: v1
kind: ConfigMap
metadata:
  name: {name}
{annotations}data:
  ALLOWED_HOSTS: "{hosts}"
  REDIS_HOST: "{redis}"
"""


GOOD = (
    _pod("Deployment", "rel-beat", "  replicas: 1\n  strategy:\n    type: Recreate\n")
    + _pod("Deployment", "rel-ui")
    + _pod("Job", "rel-migrate")
    + _cm("rel-env", hook=False)
    + _cm("rel-env-migrate", hook=True)
)


def test_good_render_passes() -> None:
    assert check.problems(GOOD) == []


def test_beat_without_recreate_fails() -> None:
    bad = GOOD.replace("type: Recreate", "type: RollingUpdate")
    assert any("beat" in p for p in check.problems(bad))


def test_json_hosts_and_bare_redis_fail() -> None:
    bad = GOOD.replace('"a,b"', '"[a]"').replace("redis://r:6379/0", "r:6379")
    found = check.problems(bad)
    assert any("ALLOWED_HOSTS" in p for p in found)
    assert any("REDIS_HOST" in p for p in found)


def test_rendered_secret_fails() -> None:
    bad = GOOD + "---\napiVersion: v1\nkind: Secret\nmetadata:\n  name: x\n"
    assert any("Secret" in p for p in check.problems(bad))


def test_writable_root_fails() -> None:
    bad = GOOD.replace("readOnlyRootFilesystem: true", "readOnlyRootFilesystem: false", 1)
    assert any("readOnlyRootFilesystem" in p for p in check.problems(bad))
