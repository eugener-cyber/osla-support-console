"""Проверить цепочку журнала доступа целиком и сверить с якорями из писем (ADR-0003, #55)."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from support.audit import verify_log
from support.audit_anchor import Anchor, check_anchor


class Command(BaseCommand):
    help = (
        "Проверяет цепочку хешей журнала доступа и, с --anchor, совпадение с якорями из писем "
        "аудитору; при разрыве или расхождении — код выхода 1."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--anchor",
            action="append",
            default=[],
            metavar="SEQ:HASH",
            help="Якорь из письма аудитору; можно указать несколько раз.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            anchors = [Anchor.parse(raw) for raw in options["anchor"]]
        except ValueError as error:
            raise CommandError(str(error)) from None
        state = verify_log()
        if not state.ok:
            assert state.reason is not None
            raise CommandError(
                f"Цепочка нарушена: запись seq={state.broken_seq}: {state.reason.value}"
            )
        problems = [p for p in (check_anchor(a) for a in anchors) if p is not None]
        if problems:
            raise CommandError("Журнал не сходится с якорем: " + "; ".join(problems))
        if state.last_hash is None:
            self.stdout.write("Журнал пуст")
            return
        self.stdout.write(
            f"Цепочка цела: {state.entries} записей, последний hash={state.last_hash}"
        )
        for anchor in anchors:
            self.stdout.write(f"Якорь {anchor.seq} сходится")
