"""Проверить цепочку журнала доступа целиком (ADR-0003)."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from support.audit import verify_log


class Command(BaseCommand):
    help = "Проверяет цепочку хешей журнала доступа; при разрыве — код выхода 1."

    def handle(self, *args: Any, **options: Any) -> None:
        state = verify_log()
        if not state.ok:
            assert state.reason is not None
            raise CommandError(
                f"Цепочка нарушена: запись seq={state.broken_seq}: {state.reason.value}"
            )
        if state.last_hash is None:
            self.stdout.write("Журнал пуст")
            return
        self.stdout.write(
            f"Цепочка цела: {state.entries} записей, последний hash={state.last_hash}"
        )
