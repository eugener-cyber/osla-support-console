"""Тесты цепочки хешей журнала доступа (support.services.audit_chain)."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from datetime import UTC, datetime

import pytest

from support.services.audit_chain import (
    GENESIS_HASH,
    ChainEntry,
    JsonValue,
    VerifyResult,
    canonical_bytes,
    chain_hash,
    verify_chain,
)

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
    "value",
    [1.5, float("nan"), True, datetime(2026, 12, 16, tzinfo=UTC), {1, 2}, b"bytes"],
    ids=["float", "nan", "bool", "datetime", "set", "bytes"],
)
def test_non_json_values_are_rejected(value: object) -> None:
    with pytest.raises(TypeError):
        canonical_bytes({"nested": [{"value": value}]})  # type: ignore[dict-item]  # нарочно не-JSON тип: проверяем отказ


def test_non_string_key_is_rejected() -> None:
    with pytest.raises(TypeError):
        canonical_bytes({"nested": {1: "x"}})  # type: ignore[dict-item]  # нарочно не-JSON тип: проверяем отказ


@pytest.mark.parametrize(
    ("prev_hash", "seq"),
    [("0" * 63, 1), ("A" * 64, 1), (GENESIS_HASH, 0), (GENESIS_HASH, True)],
    ids=["short-hash", "upper-hash", "seq-zero", "seq-bool"],
)
def test_chain_hash_rejects_bad_arguments(prev_hash: str, seq: int) -> None:
    with pytest.raises(ValueError):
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
    assert verify_chain(entries) == VerifyResult(False, 1, "хеш не сходится")


def test_deleted_middle_entry_is_detected() -> None:
    entries = build_chain(records(3))
    del entries[1]
    assert verify_chain(entries) == VerifyResult(False, 1, "разрыв нумерации")


def test_deleted_beginning_is_detected() -> None:
    entries = build_chain(records(4))[2:]
    assert verify_chain(entries) == VerifyResult(False, 0, "нет начала цепочки")


def test_first_entry_must_reference_genesis() -> None:
    record = records(1)[0]
    other_prev = "f" * 64
    entry = ChainEntry(1, other_prev, chain_hash(other_prev, 1, record), record)
    assert verify_chain([entry]) == VerifyResult(False, 0, "нет начала цепочки")


def test_changed_seq_breaks_hash() -> None:
    entries = build_chain(records(3))
    entries[2] = dataclasses.replace(entries[2], seq=7)
    assert verify_chain(entries) == VerifyResult(False, 2, "хеш не сходится")


def test_renumbering_after_deletion_is_detected() -> None:
    entries = build_chain(records(3))
    del entries[1]
    entries[1] = dataclasses.replace(entries[1], seq=2)
    assert verify_chain(entries) == VerifyResult(False, 1, "хеш не сходится")


def test_swapped_entries_are_detected() -> None:
    entries = build_chain(records(3))
    entries[1], entries[2] = entries[2], entries[1]
    assert verify_chain(entries) == VerifyResult(False, 1, "разрыв нумерации")


def test_rebuilt_entry_with_wrong_link_is_detected() -> None:
    entries = build_chain(records(3))
    forged_prev = "a" * 64
    forged = ChainEntry(
        2, forged_prev, chain_hash(forged_prev, 2, entries[1].record), entries[1].record
    )
    entries[1] = forged
    assert verify_chain(entries) == VerifyResult(
        False, 1, "ссылка на предыдущую запись не сходится"
    )


def test_malformed_hash_is_reported() -> None:
    entries = build_chain(records(2))
    entries[1] = dataclasses.replace(entries[1], hash="not-a-hash")
    assert verify_chain(entries) == VerifyResult(False, 1, "некорректный формат хеша")


def test_unserializable_record_is_reported() -> None:
    entries = build_chain(records(2))
    entries[1] = dataclasses.replace(entries[1], record={"amount": 1.5})  # type: ignore[dict-item]  # нарочно не-JSON тип: проверяем отказ
    result = verify_chain(entries)
    assert (result.ok, result.index) == (False, 1)
    assert result.reason is not None and result.reason.startswith("запись не сериализуется")


def test_truncated_tail_is_not_detected() -> None:
    """Задокументированное ограничение: удаление последних записей ловит выгрузка (ADR-003)."""
    assert verify_chain(build_chain(records(3))[:2]) == VerifyResult(ok=True)
