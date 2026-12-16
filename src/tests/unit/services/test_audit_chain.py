"""Тесты цепочки хешей журнала доступа (support.services.audit_chain)."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from datetime import UTC, datetime

import pytest

from support.services.audit_chain import (
    GENESIS_HASH,
    BrokenReason,
    ChainEntry,
    JsonValue,
    VerifyResult,
    canonical_bytes,
    chain_hash,
    verify_chain,
)
from tests.unit.services.helpers import exactly

FIRST_RECORD: dict[str, JsonValue] = {
    "action": "view",
    "actor": "operator-1",
    "at": "2026-12-16T10:00:00+03:00",
    "object": {"company": "c-1"},
}
# sha256("0"*64 + "\n1\n" + канонический JSON FIRST_RECORD), посчитан отдельно от модуля.
FIRST_HASH = "90d3ecbcd146b1ecf69851e052ed03650e6b5205fbb74c88999caaf862fc15e5"


def build_chain(records: list[Mapping[str, JsonValue]]) -> list[ChainEntry]:
    entries: list[ChainEntry] = []
    prev_hash = GENESIS_HASH
    for seq, record in enumerate(records, start=1):
        entry_hash = chain_hash(prev_hash, seq, record)
        entries.append(ChainEntry(seq=seq, prev_hash=prev_hash, hash=entry_hash, record=record))
        prev_hash = entry_hash
    return entries


def records(count: int) -> list[Mapping[str, JsonValue]]:
    return [{"action": "view", "actor": f"operator-{n}", "n": n} for n in range(1, count + 1)]


def test_known_vector() -> None:
    assert chain_hash(GENESIS_HASH, 1, FIRST_RECORD) == FIRST_HASH


def test_canonical_bytes_ignore_key_order() -> None:
    reordered = dict(reversed(list(FIRST_RECORD.items())))
    assert canonical_bytes(reordered) == canonical_bytes(FIRST_RECORD)
    assert canonical_bytes({"b": 1, "a": None}) == b'{"a":null,"b":1}'


def test_canonical_bytes_keep_unicode() -> None:
    record: dict[str, JsonValue] = {"note": "Выгрузка 📄", "tags": ["а", 1, None]}
    assert canonical_bytes(record) == '{"note":"Выгрузка 📄","tags":["а",1,null]}'.encode()


@pytest.mark.parametrize(
    ("value", "type_name"),
    [
        (1.5, "float"),
        (float("nan"), "float"),
        (True, "bool"),
        (datetime(2026, 12, 16, tzinfo=UTC), "datetime"),
        ({1, 2}, "set"),
        (b"bytes", "bytes"),
    ],
    ids=["float", "nan", "bool", "datetime", "set", "bytes"],
)
def test_non_json_values_are_rejected(value: object, type_name: str) -> None:
    # Ошибка называет путь до значения: в журнале запись большая, иначе не найти.
    message = f"record.nested[0].value: {type_name} не допускается в записи журнала"
    with pytest.raises(TypeError, match=exactly(message)):
        canonical_bytes({"nested": [{"value": value}]})  # type: ignore[dict-item]  # нарочно не-JSON тип: проверяем отказ


def test_non_string_key_is_rejected() -> None:
    with pytest.raises(TypeError, match=exactly("record.nested: ключ 1 не строка")):
        canonical_bytes({"nested": {1: "x"}})  # type: ignore[dict-item]  # нарочно не-JSON тип: проверяем отказ


_BAD_HASH = "prev_hash: ожидается sha256 в нижнем регистре (64 hex-символа)"
_BAD_SEQ = "seq: ожидается целое число ≥ 1"


@pytest.mark.parametrize(
    ("prev_hash", "seq", "message"),
    [
        ("0" * 63, 1, _BAD_HASH),
        ("A" * 64, 1, _BAD_HASH),
        (GENESIS_HASH, 0, _BAD_SEQ),
        (GENESIS_HASH, True, _BAD_SEQ),
    ],
    ids=["short-hash", "upper-hash", "seq-zero", "seq-bool"],
)
def test_chain_hash_rejects_bad_arguments(prev_hash: str, seq: int, message: str) -> None:
    with pytest.raises(ValueError, match=exactly(message)):
        chain_hash(prev_hash, seq, FIRST_RECORD)


def test_seq_is_part_of_hash() -> None:
    assert chain_hash(GENESIS_HASH, 1, FIRST_RECORD) != chain_hash(GENESIS_HASH, 2, FIRST_RECORD)


def test_valid_chain_passes() -> None:
    assert verify_chain(build_chain(records(3))) == VerifyResult(ok=True)


def test_empty_journal_passes() -> None:
    assert verify_chain([]) == VerifyResult(ok=True)


def test_changed_field_points_to_entry() -> None:
    entries = build_chain(records(3))
    entries[1] = dataclasses.replace(entries[1], record={**entries[1].record, "actor": "x"})
    assert verify_chain(entries) == VerifyResult(False, 1, BrokenReason.HASH_MISMATCH)


def test_deleted_middle_entry_is_detected() -> None:
    entries = build_chain(records(3))
    del entries[1]
    assert verify_chain(entries) == VerifyResult(False, 1, BrokenReason.SEQ_GAP)


def test_deleted_beginning_is_detected() -> None:
    entries = build_chain(records(4))[2:]
    assert verify_chain(entries) == VerifyResult(False, 0, BrokenReason.NO_GENESIS)


def test_first_entry_must_reference_genesis() -> None:
    record = records(1)[0]
    other_prev = "f" * 64
    entry = ChainEntry(1, other_prev, chain_hash(other_prev, 1, record), record)
    assert verify_chain([entry]) == VerifyResult(False, 0, BrokenReason.NO_GENESIS)


def test_changed_seq_breaks_hash() -> None:
    entries = build_chain(records(3))
    entries[2] = dataclasses.replace(entries[2], seq=7)
    assert verify_chain(entries) == VerifyResult(False, 2, BrokenReason.HASH_MISMATCH)


def test_renumbering_after_deletion_is_detected() -> None:
    entries = build_chain(records(3))
    del entries[1]
    entries[1] = dataclasses.replace(entries[1], seq=2)
    assert verify_chain(entries) == VerifyResult(False, 1, BrokenReason.HASH_MISMATCH)


def test_swapped_entries_are_detected() -> None:
    entries = build_chain(records(3))
    entries[1], entries[2] = entries[2], entries[1]
    assert verify_chain(entries) == VerifyResult(False, 1, BrokenReason.SEQ_GAP)


def test_rebuilt_entry_with_wrong_link_is_detected() -> None:
    entries = build_chain(records(3))
    forged_prev = "a" * 64
    forged = ChainEntry(
        2, forged_prev, chain_hash(forged_prev, 2, entries[1].record), entries[1].record
    )
    entries[1] = forged
    assert verify_chain(entries) == VerifyResult(False, 1, BrokenReason.LINK_MISMATCH)


def test_malformed_hash_is_reported() -> None:
    entries = build_chain(records(2))
    entries[1] = dataclasses.replace(entries[1], hash="not-a-hash")
    assert verify_chain(entries) == VerifyResult(False, 1, BrokenReason.BAD_HASH_FORMAT)


def test_unserializable_record_is_reported() -> None:
    entries = build_chain(records(2))
    entries[1] = dataclasses.replace(entries[1], record={"amount": 1.5})  # type: ignore[dict-item]  # нарочно не-JSON тип: проверяем отказ
    assert verify_chain(entries) == VerifyResult(False, 1, BrokenReason.NOT_SERIALIZABLE)


def test_truncated_tail_is_not_detected() -> None:
    """Задокументированное ограничение: удаление последних записей ловит выгрузка (ADR-003)."""
    assert verify_chain(build_chain(records(3))[:2]) == VerifyResult(ok=True)
