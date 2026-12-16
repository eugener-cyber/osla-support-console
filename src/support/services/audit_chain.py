"""Цепочка хешей журнала доступа консоли.

Каждая запись журнала хранит свой номер ``seq``, хеш предыдущей записи ``prev_hash`` и
собственный хеш ``hash = sha256(prev_hash + "\\n" + seq + "\\n" + canonical_bytes(record))``.
У первой записи ``seq == 1`` и ``prev_hash == GENESIS_HASH``.

Что цепочка обнаруживает: правку записи (содержимого или номера), удаление, вставку или
перестановку записей в середине и удаление начала журнала.

Чего цепочка **не** обнаруживает:

- удаление последних записей — остаток остаётся корректной цепочкой. Это закрывает выгрузка
  последнего хеша за пределы БД (ADR-003);
- пересчёт всей цепочки тем, у кого есть доступ на запись в БД. Это закрывают права роли БД
  без UPDATE и DELETE и та же выгрузка (ADR-003).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

type JsonValue = None | str | int | Sequence[JsonValue] | Mapping[str, JsonValue]

GENESIS_HASH: Final = "0" * 64
_HASH_RE: Final = re.compile(r"^[0-9a-f]{64}$")


def _check_value(value: object, path: str) -> None:
    if value is None or isinstance(value, str):
        return
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{path}: {type(value).__name__} не допускается в записи журнала")
    if isinstance(value, int):
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"{path}: ключ {key!r} не строка")
            _check_value(item, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _check_value(item, f"{path}[{index}]")
        return
    raise TypeError(f"{path}: {type(value).__name__} не допускается в записи журнала")


def canonical_bytes(record: Mapping[str, JsonValue]) -> bytes:
    """Каноническая сериализация записи: JSON с сортировкой ключей, без пробелов, UTF-8.

    Допустимы только ``None``, ``str``, ``int``, списки и словари со строковыми ключами.
    ``float``, ``bool``, даты и прочие типы — ``TypeError``: даты передаются строкой ISO 8601.
    Строки хешируются как есть, без нормализации Юникода: даты и строки (NFC) нормализует
    вызывающий при записи в журнал (WP3), иначе одинаковый на вид текст даст разный хеш.
    """
    _check_value(record, "record")
    text = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8")


def _check_hash(value: str, name: str) -> None:
    if not _HASH_RE.fullmatch(value):
        raise ValueError(f"{name}: ожидается sha256 в нижнем регистре (64 hex-символа)")


def _check_seq(seq: int) -> None:
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
        raise ValueError("seq: ожидается целое число ≥ 1")


def chain_hash(prev_hash: str, seq: int, record: Mapping[str, JsonValue]) -> str:
    """Хеш записи номер ``seq``, следующей за записью с хешем ``prev_hash``."""
    _check_hash(prev_hash, "prev_hash")
    _check_seq(seq)
    payload = b"\n".join(
        [prev_hash.encode("ascii"), str(seq).encode("ascii"), canonical_bytes(record)]
    )
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True, slots=True)
class ChainEntry:
    """Запись журнала в том виде, в каком она хранится."""

    seq: int
    prev_hash: str
    hash: str
    record: Mapping[str, JsonValue]


class BrokenReason(StrEnum):
    """Почему запись цепочки признана испорченной."""

    BAD_HASH_FORMAT = "некорректный формат хеша"
    NOT_SERIALIZABLE = "запись не сериализуется"
    HASH_MISMATCH = "хеш не сходится"
    NO_GENESIS = "нет начала цепочки"
    SEQ_GAP = "разрыв нумерации"
    LINK_MISMATCH = "ссылка на предыдущую запись не сходится"


@dataclass(frozen=True, slots=True)
class VerifyResult:
    """Итог проверки: ``ok`` или позиция первой испорченной записи (с 0) и причина."""

    ok: bool
    index: int | None = None
    reason: BrokenReason | None = None


def _broken_reason(entry: ChainEntry, previous: ChainEntry | None) -> BrokenReason | None:
    if not _HASH_RE.fullmatch(entry.prev_hash) or not _HASH_RE.fullmatch(entry.hash):
        return BrokenReason.BAD_HASH_FORMAT
    try:
        expected = chain_hash(entry.prev_hash, entry.seq, entry.record)
    except (TypeError, ValueError):
        return BrokenReason.NOT_SERIALIZABLE
    if entry.hash != expected:
        return BrokenReason.HASH_MISMATCH
    if previous is None:
        if entry.seq != 1 or entry.prev_hash != GENESIS_HASH:
            return BrokenReason.NO_GENESIS
        return None
    if entry.seq != previous.seq + 1:
        return BrokenReason.SEQ_GAP
    if entry.prev_hash != previous.hash:
        return BrokenReason.LINK_MISMATCH
    return None


def verify_chain(entries: Iterable[ChainEntry]) -> VerifyResult:
    """Проверить журнал целиком, от первой записи, в порядке номеров.

    Пустой журнал корректен. Проверка части журнала от контрольной точки — ADR-003.
    """
    previous: ChainEntry | None = None
    for index, entry in enumerate(entries):
        reason = _broken_reason(entry, previous)
        if reason is not None:
            return VerifyResult(ok=False, index=index, reason=reason)
        previous = entry
    return VerifyResult(ok=True)
