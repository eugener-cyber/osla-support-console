"""Сверка базы знаний со справочным центром ASU (#255). Ручная команда, не опрос по расписанию."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from support.asu_gateway import ContractError, ServiceUnavailable
from support.help.gateway import HelpGateway
from support.help.sync import HelpNotConfigured, Result, sync_all


class Command(BaseCommand):
    help = (
        "Перечитывает все статьи HELP и сверяет с ними копию консоли. Статьи копии, которых нет "
        "в списке HELP, перечитываются по одной: скрываются только удалённые и черновики. "
        "Если список получен не целиком, ничего не скрывается."
    )

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            done = sync_all(HelpGateway())
        except HelpNotConfigured as error:
            raise CommandError(str(error)) from error
        except (ServiceUnavailable, ContractError) as error:
            raise CommandError(
                f"Сверка прервана, журнал не записан; часть статей могла обновиться: {error}"
            ) from error
        self.stdout.write(
            f"Статьи HELP: сохранено {done[Result.SAVED]}, скрыто {done[Result.REMOVED]}, "
            f"черновиков вне копии {done[Result.ABSENT]}"
        )
