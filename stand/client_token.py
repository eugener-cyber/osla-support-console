"""Пропуск пользователя заглушки Core: JWT, как его выдаёт Core, для роли клиента на стенде.

    poetry run python -m stand.client_token <user_id> <company_id> [--role ROLE]

Защита двойная (docs/stand.md): токен подписан ключом стенда из ``stand/.env.local``, который с
ключом ASU не совпадает, поэтому вне стенда он бесполезен; кроме того, скрипт отказывается
работать, если ``ENVIRONMENT`` не ``stand``. В образ консоли каталог ``stand/`` не входит.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import timedelta
from typing import Final
from uuid import UUID

LIFETIME: Final = timedelta(hours=8)
STAND: Final = "stand"


class NotStand(RuntimeError):
    """Скрипт запущен не на стенде."""


def ensure_stand() -> None:
    """Отказ вне стенда: скрипты stand/ выдают пропуска и заводят сотрудников."""
    if os.environ.get("ENVIRONMENT", "").lower() != STAND:
        raise NotStand("client_token работает только на стенде: ENVIRONMENT=stand")


def issue(user_id: UUID, company_id: UUID, role: str | None = None) -> str:
    """Подписанный ключом стенда access-токен с утверждениями, которые читает SDK."""
    ensure_stand()
    from rest_framework_simplejwt.tokens import AccessToken

    token = AccessToken()
    token.set_exp(lifetime=LIFETIME)
    token["user_id"] = str(user_id)
    token["company_id"] = str(company_id)
    if role:
        token["role"] = role
    return str(token)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - разбор аргументов
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("user_id", type=UUID)
    parser.add_argument("company_id", type=UUID)
    parser.add_argument("--role")
    args = parser.parse_args(argv)
    try:
        ensure_stand()
    except NotStand as error:
        print(error, file=sys.stderr)
        return 1
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project.settings")
    sys.path.insert(0, "src")
    import django

    django.setup()
    print(issue(args.user_id, args.company_id, args.role))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
