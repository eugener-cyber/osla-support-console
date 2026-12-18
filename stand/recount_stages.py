"""Пересчёт этапов воронки сразу после событий стенда (#84).

    poetry run python -m stand.recount_stages

На сервере этапы пересчитывает задача раз в 10 минут (ADR-0012). На стенде их нужно увидеть
сразу после ``stand-up``: скрипт ждёт, пока worker разберёт вебхуки, и запускает тот же
пересчёт. Работает только при ``ENVIRONMENT=stand``.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from typing import Final

from stand.client_token import NotStand, ensure_stand

WAIT_SECONDS: Final = 30.0
PAUSE: Final = 0.5


def wait_for_webhooks(
    timeout: float = WAIT_SECONDS, sleep: Callable[[float], None] = time.sleep
) -> bool:
    """Дождаться, пока все вебхуки разобраны; ``False`` — не дождались за ``timeout``."""
    ensure_stand()
    from asu_s_sdk.django.webhooks.enums import WebhookEventStatus
    from asu_s_sdk.django.webhooks.models import WebhookEvent

    pending = (WebhookEventStatus.NEW, WebhookEventStatus.IN_PROGRESS)
    waited = 0.0
    while WebhookEvent.objects.filter(status__in=pending).exists():
        if waited >= timeout:
            return False
        sleep(PAUSE)
        waited += PAUSE
    return True


def recount(wait: Callable[[], bool] = wait_for_webhooks) -> int | None:
    """Дождаться вебхуков и пересчитать этапы; вернуть, сколько компаний пересчитано."""
    from support.funnel.stages import update_stages

    if not wait():
        print("Не все события разобраны: этапы пересчитает задача через 10 минут", file=sys.stderr)
    return update_stages()


def main() -> int:  # pragma: no cover - запуск из stand/run.sh
    try:
        ensure_stand()
    except NotStand as error:
        print(str(error).replace("client_token", "recount_stages"), file=sys.stderr)
        return 1
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project.settings")
    sys.path.insert(0, "src")
    import django

    django.setup()
    print(f"Этапы воронки пересчитаны: компаний — {recount()}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
