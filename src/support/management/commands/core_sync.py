"""Первичная загрузка и сверка копии Core (WP4). Ручная команда, не опрос по расписанию."""

from __future__ import annotations

from collections import Counter
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandParser

from support.core.gateway import CoreGateway
from support.core.sync import refresh_company, refresh_user, store_company, store_user
from support.models import ClientCompany, ClientUser


class Command(BaseCommand):
    help = (
        "Загружает компании и пользователей из Core. Повторный запуск сверяет копию. "
        "Пользователи читаются полным проходом, пока у Core нет фильтра по компании (C2, WP4b). "
        "Записи копии, которых нет в ответе Core, перечитываются по одной: пропавшие в Core "
        "получают removed_at, а пропущенные проходом на стыке страниц — обновляются."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--companies", action="store_true", help="только компании")
        parser.add_argument("--users", action="store_true", help="только пользователи")

    def handle(self, *args: Any, **options: Any) -> None:
        both = not options["companies"] and not options["users"]
        gateway = CoreGateway()
        if both or options["companies"]:
            listed = gateway.companies()
            done = Counter(store_company(c, gateway).result for c in listed)
            missing = _active(ClientCompany) - {c.id for c in listed}
            gone = Counter(refresh_company(i, gateway).result for i in missing)
            self.stdout.write(
                f"Компании: сохранено {done['saved']}, пропавших в Core {gone['removed']}"
            )
        if both or options["users"]:
            seen: set[UUID] = set()
            done = Counter()
            for found in gateway.users():
                seen.add(found.id)
                done[store_user(found).result] += 1
            # Проход постраничный: строка на стыке страниц может выпасть, поэтому каждого
            # невстреченного пользователя копии перечитываем, а не помечаем удалённым сразу.
            gone = Counter(refresh_user(i, gateway).result for i in _active(ClientUser) - seen)
            self.stdout.write(
                f"Пользователи: сохранено {done['saved'] + gone['saved']}, вне компаний пропущено "
                f"{done['unchanged']}, помечено удалёнными {done['removed'] + gone['removed']}"
            )


def _active(model: type[ClientCompany] | type[ClientUser]) -> set[UUID]:
    return set(model.objects.filter(removed_at=None).values_list("id", flat=True))
