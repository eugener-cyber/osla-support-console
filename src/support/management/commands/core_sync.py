"""Первичная загрузка и сверка копии Core (WP4). Ручная команда, не опрос по расписанию."""

from __future__ import annotations

from collections import Counter
from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from support.core.gateway import CoreGateway
from support.core.sync import store_company, store_user


class Command(BaseCommand):
    help = (
        "Загружает компании и пользователей из Core. Повторный запуск сверяет копию. "
        "Пользователи читаются полным проходом, пока у Core нет фильтра по компании (C2, WP4b)."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--companies", action="store_true", help="только компании")
        parser.add_argument("--users", action="store_true", help="только пользователи")

    def handle(self, *args: Any, **options: Any) -> None:
        both = not options["companies"] and not options["users"]
        gateway = CoreGateway()
        if both or options["companies"]:
            done = Counter(store_company(c, gateway).result for c in gateway.companies())
            self.stdout.write(f"Компании: сохранено {done['saved']}")
        if both or options["users"]:
            done = Counter(store_user(u).result for u in gateway.users())
            self.stdout.write(
                f"Пользователи: сохранено {done['saved']}, вне компаний пропущено "
                f"{done['unchanged']}, помечено удалёнными {done['removed']}"
            )
