"""Якорь журнала доступа вне БД (#55, ADR-0003, раздел «Якорь вне БД»).

Раз в сутки номер и хеш последней записи уходят из базы: строкой в журнал приложения (логи ASU,
запасная копия) и письмом аудиторам ИБ (основной носитель — у человека, вне базы и вне ASU).
Сверка — ``audit_verify --anchor SEQ:HASH``. Якорь защищает записи до своего номера; удаление
более поздних записей до следующего письма он не покажет (окно — до суток).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date

from support.audit import LogState
from support.models import AuditEntry

logger = logging.getLogger(__name__)

ANCHOR = re.compile(r"(?P<seq>[1-9][0-9]*):(?P<hash>[0-9a-f]{64})")


@dataclass(frozen=True, slots=True)
class Anchor:
    seq: int
    hash: str

    @classmethod
    def parse(cls, raw: str) -> Anchor:
        """``SEQ:HASH``; неверный формат — ``ValueError``."""
        found = ANCHOR.fullmatch(raw.strip())
        if found is None:
            raise ValueError(f"якорь {raw!r}: ожидалось НОМЕР:ХЕШ (64 шестнадцатеричных знака)")
        return cls(int(found["seq"]), found["hash"])


def check_anchor(anchor: Anchor) -> str | None:
    """Причина расхождения журнала с якорем или ``None``, если запись на месте."""
    current = AuditEntry.objects.filter(seq=anchor.seq).values_list("hash", flat=True).first()
    if current is None:
        return f"записи с номером {anchor.seq} нет: удалены записи с этого номера"
    if current != anchor.hash:
        return f"запись {anchor.seq}: хеш не совпадает — журнал пересчитан или запись заменена"
    return None


def anchor_message(state: LogState, day: date) -> tuple[str, str]:
    """Тема и текст письма; одна и та же строка уходит в журнал приложения."""
    if not state.ok:
        title = f"Журнал консоли: нарушена цепочка ({day:%d.%m.%Y})"
        head = (
            f"Проверка журнала доступа нашла разрыв цепочки: запись {state.broken_seq}, "
            f"причина: {state.reason.value if state.reason else 'неизвестна'}. Это инцидент: "
            "сообщите администратору консоли и руководителю."
        )
    else:
        title = f"Контрольная отметка журнала консоли за {day:%d.%m.%Y}"
        head = "Проверка журнала доступа: цепочка цела."
    if state.last_seq is None:
        anchor = "Журнал пуст: отметки нет."
    else:
        anchor = (
            f"Записей: {state.entries}. Последняя запись: {state.last_seq}.\n"
            f"Отметка: {state.last_seq}:{state.last_hash}\n\n"
            "Номер последней записи не должен уменьшаться от письма к письму. Если он уменьшился "
            "или письмо не пришло — это инцидент.\n"
            f"Сверка: audit_verify --anchor {state.last_seq}:{state.last_hash}"
        )
    return title, f"{head}\n\n{anchor}\n\nХраните это письмо: по нему сверяют журнал."


def log_anchor(state: LogState, day: date) -> None:
    """Строка якоря в журнал приложения; WARNING — чтобы не терялась при уровне выше INFO."""
    logger.warning(
        "Якорь журнала доступа %s: ok=%s записей=%d seq=%s hash=%s разрыв=%s",
        day.isoformat(),
        state.ok,
        state.entries,
        state.last_seq,
        state.last_hash,
        state.broken_seq,
    )
