"""Загрузка пакета статей базы знаний: ``manage.py import_kb <архив.zip>`` (ADR-0017)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from support.kb import ARCHIVE_MAX, KbError, PackagesDisabled, import_pack


class Command(BaseCommand):
    help = "Загрузить статьи базы знаний из zip; ошибка в любом файле — не загружается ничего"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("archive", type=Path)

    def handle(self, *args: Any, **options: Any) -> None:
        archive: Path = options["archive"]
        if not archive.is_file():
            raise CommandError(f"Нет файла {archive}")
        if archive.stat().st_size > ARCHIVE_MAX:
            raise CommandError(f"Архив больше {ARCHIVE_MAX // (1024 * 1024)} МБ")
        try:
            result = import_pack(archive.read_bytes(), timezone.now())
        except KbError as error:
            raise CommandError(f"Пакет не загружен: {error}") from None
        except PackagesDisabled:
            raise CommandError(
                "Пакет не загружен: база знаний берётся из справочного центра (KB_SOURCE=help)"
            ) from None
        self.stdout.write(
            f"Добавлено {result.added}, обновлено {result.updated}, всего статей {result.total}, "
            f"из них заменено {result.replaced}, снимков {result.images}"
            + (f", порядок разделов: {result.sections}" if result.sections else "")
        )
        if result.missing_sections:
            # Не ошибка: пакет бывает частичным, но чаще это опечатка в sections.json (#298).
            self.stderr.write(
                "Внимание: в sections.json есть разделы без статей: "
                + ", ".join(result.missing_sections)
            )
