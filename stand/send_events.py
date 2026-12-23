"""События продукта для стенда: выдуманные сессии пользователей заглушки Core (#80).

    poetry run python -m stand.send_events

Шлёт события в настоящий приём консоли (вебхук ASU с внутренним токеном), как это будет
делать ASU. id событий детерминированы: повторный запуск ничего не дублирует. Работает
только при ``ENVIRONMENT=stand``.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from typing import Any, Final

import httpx

from stand.client_token import NotStand, ensure_stand
from stand.fake_asu.data import GUIDES, uid

CONSOLE: Final = "http://localhost:8000"
INTAKE: Final = "/api/internal/v1/webhooks/events/"

# (пользователь, компания, платформа, начало: дней и часов назад, шаги сессии в минутах)
Step = tuple[float, str, dict[str, Any]]
SESSIONS: Final[list[tuple[str, str, str, float, list[Step]]]] = [
    ("petrov", "monolit", "web", 0.2, [
        (0, "user_login", {"method": "oidc", "app_version": "1.4.142",
                           "browser": "chrome-131", "os": "windows-11"}),
        (1, "screen_viewed", {"screen": "disk.files"}),
        (2, "scenario_step", {"scenario": "disk", "step": "upload_file", "status": "started"}),
        (3, "action_failed", {"module": "DISK", "object_type": "file", "http_status": 500,
                              "error_code": "server_error", "route": "/api/v1/disk/file/{id}/"}),
        (4, "client_error", {"screen": "disk.upload", "action": "upload_file",
                             "kind": "upload_failed"}),
    ]),
    ("petrov", "monolit", "mobile", 1.4, [
        (0, "user_login", {"method": "password", "app_version": "2.3.1",
                           "browser": None, "os": "android-15"}),
        (2, "screen_viewed", {"screen": "tasks.list"}),
        (5, "scenario_step", {"scenario": "tasks", "step": "create_task", "status": "started"}),
        (7, "scenario_step", {"scenario": "tasks", "step": "create_task", "status": "completed"}),
        (9, "user_logout", {}),
    ]),
    ("smirnova", "monolit", "web", 0.1, [
        (0, "user_login", {"method": "oidc", "app_version": "1.4.142",
                           "browser": "firefox-133", "os": "macos-15"}),
        (1, "screen_viewed", {"screen": "approvals.list"}),
        (2, "permission_denied", {"permission_alias": "approvals.process", "operation": "action",
                                  "action_name": "start", "module": "APPROVALS",
                                  "route": "/api/v1/approvals/process/{id}/start/"}),
    ]),
    # Ещё двое в «Монолите» завершают шаги за неделю: компания «Активирована» (этап 8).
    ("smirnova", "monolit", "web", 2.2, [
        (0, "user_login", {"method": "oidc", "app_version": "1.4.142",
                           "browser": "firefox-133", "os": "macos-15"}),
        (4, "scenario_step", {"scenario": "cde", "step": "upload_document",
                              "status": "completed"}),
    ]),
    ("volkova", "monolit", "web", 3.1, [
        (0, "user_login", {"method": "oidc", "app_version": "1.4.142",
                           "browser": "chrome-131", "os": "windows-11"}),
        (6, "scenario_step", {"scenario": "messenger", "step": "send_message",
                              "status": "completed"}),
    ]),
    # «Подряд Плюс»: двое вошли, первый шаг сделан вчера — «Первая ценность», в пределах порога.
    ("volkova", "podryad", "mobile", 1.0, [
        (0, "user_login", {"method": "password", "app_version": "2.3.1",
                           "browser": None, "os": "ios-18"}),
        (3, "scenario_step", {"scenario": "tasks", "step": "create_task", "status": "completed"}),
    ]),
    ("sokolov", "podryad", "web", 0.5, [
        (0, "user_login", {"method": "oidc", "app_version": "1.4.142",
                           "browser": "chrome-131", "os": "windows-11"}),
    ]),
    # «Стройнадзор Север»: администратор вошёл 2,5 дня назад и дальше не продвинулся — «застрял».
    ("orlov", "sever", "web", 2.5, [
        (0, "user_login", {"method": "oidc", "app_version": "1.4.142",
                           "browser": "chrome-131", "os": "windows-11"}),
        (3, "scenario_step", {"scenario": "employee_onboarding", "step": "invite_employee",
                              "status": "started"}),
        (4, "client_error", {"screen": "core.invite", "action": "invite_employee",
                             "kind": "validation"}),
    ]),
]  # fmt: skip

# Серверные события: без платформы, с request_id.
_SERVER: Final = {"permission_denied", "action_failed"}


def events(now: datetime) -> list[dict[str, Any]]:
    """Тела вебхуков всех событий стенда; время — относительно ``now``."""
    bodies = []
    for user, company, platform, days_ago, steps in SESSIONS:
        start = now - timedelta(days=days_ago)
        for n, (minute, kind, fields) in enumerate(steps):
            data: dict[str, Any] = {
                "schema_version": "1",
                "event_id": str(uid(f"event:{user}:{company}:{platform}:{days_ago}:{n}")),
                "occurred_at": (start + timedelta(minutes=minute)).isoformat(),
                "user_id": str(uid(f"user:{user}")),
                "company_id": str(uid(f"company:{company}")),
                **fields,
            }
            if kind not in _SERVER:
                data["platform"] = platform
            if kind == "user_login" and data.get("browser") is None:
                del data["browser"]
            if kind in _SERVER:
                data["request_id"] = str(uid(f"request:{data['event_id']}"))
            if kind == "action_failed":
                data["object_id"] = str(uid(f"file:{data['event_id']}"))
            if kind == "client_error":
                data["request_id"] = None
            bodies.append({"type": kind, "data": data})
    return bodies


def help_events() -> list[dict[str, Any]]:
    """События ``HELP_GUIDE_CHANGED`` по статьям заглушки (#255): консоль перечитает их из HELP."""
    return [
        {
            "type": "HELP_GUIDE_CHANGED",
            "data": {"event_id": str(uid(f"event:help:{g['id']}")), "guide_id": g["id"]},
        }
        for g in GUIDES
    ]


def send(bodies: list[dict[str, Any]], client: httpx.Client, token: str) -> int:
    """Отправить события в приём консоли; вернуть, сколько принято. Только на стенде."""
    ensure_stand()
    for body in bodies:
        client.post(INTAKE, json=body, headers={"Authorization": token}).raise_for_status()
    return len(bodies)


def main() -> int:  # pragma: no cover - запуск из stand/run.sh
    try:
        ensure_stand()
    except NotStand as error:
        print(str(error).replace("client_token", "send_events"), file=sys.stderr)
        return 1
    from asu_s_sdk.utils.crypto import encrypt

    key = os.environ["DJANGO_SECRET_KEY"]
    token = f"Token {encrypt(key, key)}"
    with httpx.Client(base_url=CONSOLE, timeout=10) as client:
        sent = send(events(datetime.now().astimezone()) + help_events(), client, token)
    print(f"События стенда: отправлено {sent} (повторы консоль пропустит)")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
