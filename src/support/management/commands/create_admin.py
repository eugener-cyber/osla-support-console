"""Завести первого администратора консоли или восстановить доступ (ADR-0002, #124).

Работает, только когда в консоли нет ни одного действующего администратора: на новом
стенде и после того, как Яндекс 360 заблокировал последнего. Дальше сотрудников заводит
администратор в консоли. Запись — от имени системы, с той же блокировкой и правилами логина,
что и в консоли.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from support import staff_admin
from support.audit import SYSTEM, acting_as
from support.models import StaffMember
from support.services.visibility import StaffRole


class Command(BaseCommand):
    help = "Заводит администратора консоли, если действующих администраторов нет."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--login", required=True, help="Адрес в домене организации")
        parser.add_argument("--name", required=True, help="ФИО")

    def handle(self, *args: Any, login: str, name: str, **options: Any) -> None:
        with transaction.atomic():
            staff_admin.lock_staff()
            if StaffMember.objects.filter(role=StaffRole.ADMIN, is_blocked=False).exists():
                raise CommandError(
                    "Действующий администратор уже есть: сотрудников заводят в консоли"
                )
            try:
                staff = staff_admin.new_staff(name, login, StaffRole.ADMIN)
            except staff_admin.StaffRuleError as error:
                raise CommandError(str(error)) from None
            with acting_as(SYSTEM):
                staff.save()
        self.stdout.write(f"Администратор заведён: {staff.yandex_login}")
