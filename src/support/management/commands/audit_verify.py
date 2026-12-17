"""Проверить цепочку журнала доступа целиком (ADR-0003)."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from support.models import AuditEntry
from support.services.audit_chain import verify_chain


class Command(BaseCommand):
    help = "Проверяет цепочку хешей журнала доступа; при разрыве — код выхода 1."

    def handle(self, *args: Any, **options: Any) -> None:
        entries = AuditEntry.objects.order_by("seq")
        result = verify_chain(e.chain_entry() for e in entries.iterator(chunk_size=2000))
        if not result.ok:
            assert result.index is not None and result.reason is not None
            seq = entries.values_list("seq", flat=True)[result.index]
            raise CommandError(f"Цепочка нарушена: запись seq={seq}: {result.reason.value}")
        last = entries.only("seq", "hash").last()
        if last is None:
            self.stdout.write("Журнал пуст")
            return
        self.stdout.write(f"Цепочка цела: {last.seq} записей, последний hash={last.hash}")
