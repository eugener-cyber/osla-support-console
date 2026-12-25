"""Миграция 0046: очередь существующих обращений по типу, откат удаляет поле (#285)."""

from __future__ import annotations

from itertools import count

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from support.models import ClientCompany
from tests.integration.test_contacts import company, member

BEFORE = [("support", "0045_kb_module_order")]
AFTER = [("support", "0046_ticket_queue")]
NUMBERS = count(900_000)


def migrate(target: list[tuple[str, str]]) -> MigrationExecutor:
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # иначе ALTER TABLE ждёт отложенных FK
    executor = MigrationExecutor(connection)
    executor.migrate(target)
    executor.loader.build_graph()  # граф заново после каждого шага (ревью плана #285, N11)
    return executor


def columns() -> set[str]:
    with connection.cursor() as cursor:
        return {
            c.name for c in connection.introspection.get_table_description(cursor, "support_ticket")
        }


# Транзакционный DDL Postgres: откат теста возвращает схему; flush запрещён журналом (ADR-0003).
@pytest.mark.django_db
def test_queue_is_filled_by_type_and_rolled_back() -> None:
    at: ClientCompany = company()
    author = member(at)
    old = migrate(BEFORE).loader.project_state(BEFORE).apps.get_model("support", "Ticket")
    for kind in ("blocking", "technical", "consultation", "commercial", "proposal"):
        old.objects.create(
            number=next(NUMBERS), company_id=at.id, author_id=author.id, subject=kind, type=kind
        )

    new = migrate(AFTER).loader.project_state(AFTER).apps.get_model("support", "Ticket")
    queues = dict(new.objects.values_list("type", "queue"))

    assert queues == {
        "blocking": "technical", "technical": "technical",
        "consultation": "owner", "commercial": "owner", "proposal": "owner",
    }  # fmt: skip
    migrate(BEFORE)
    assert "queue" not in columns()
    migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
    assert "queue" in columns()
