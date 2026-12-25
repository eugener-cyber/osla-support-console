"""Выдать роли приложения права на таблицы консоли (ADR-0003).

Запускает владелец таблиц после ``migrate`` при каждом развёртывании; повторный запуск
безопасен. Роль приложения получает чтение и запись без TRUNCATE, журнал — только
чтение и добавление, таблицы сотрудников — без удаления. Роль, которая может снять эту
защиту (суперпользователь, владелец таблиц, право CREATE на схеме), отвергается.
"""

from __future__ import annotations

from typing import Any

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection, transaction

from support.models import AuditEntry, JournaledModel


def _q(name: str) -> str:
    return connection.ops.quote_name(name)


def _journaled_tables() -> list[str]:
    return sorted(
        m._meta.db_table
        for m in apps.get_app_config("support").get_models()
        if issubclass(m, JournaledModel)
    )


class Command(BaseCommand):
    help = "Выдаёт роли приложения права на таблицы SupDesk и закрывает изменение журнала."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("role", help="Роль БД, под которой работают API и worker")

    def handle(self, *args: Any, role: str, **options: Any) -> None:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_schema(), tableowner FROM pg_tables "
                "WHERE schemaname = current_schema() AND tablename = %s",
                [AuditEntry._meta.db_table],
            )
            row = cursor.fetchone()
            if row is None:
                raise CommandError("Нет таблицы журнала: сначала выполните migrate")
            schema, owner = row
            self._check_role(cursor, role, schema, owner)

            app, sch, own = _q(role), _q(schema), _q(owner)
            statements = [
                f"GRANT USAGE ON SCHEMA {sch} TO {app}",
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {sch} TO {app}",
                f"REVOKE TRUNCATE ON ALL TABLES IN SCHEMA {sch} FROM {app}",
                f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {sch} TO {app}",
                # FOR ROLE: правило для таблиц, которые создаст владелец будущими миграциями.
                f"ALTER DEFAULT PRIVILEGES FOR ROLE {own} IN SCHEMA {sch} "
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {app}",
                f"ALTER DEFAULT PRIVILEGES FOR ROLE {own} IN SCHEMA {sch} "
                f"GRANT USAGE, SELECT ON SEQUENCES TO {app}",
                f"REVOKE UPDATE, DELETE, TRUNCATE ON {_q(AuditEntry._meta.db_table)} FROM {app}",
                *(f"REVOKE DELETE, TRUNCATE ON {_q(t)} FROM {app}" for t in _journaled_tables()),
            ]
            for statement in statements:
                cursor.execute(statement)
        self.stdout.write(f"Права выданы роли {role}: журнал — только чтение и добавление")

    @staticmethod
    def _check_role(cursor: Any, role: str, schema: str, owner: str) -> None:
        cursor.execute("SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = %s", [role])
        found = cursor.fetchone()
        if found is None:
            raise CommandError(f"Роли {role} нет в БД")
        cursor.execute("SELECT pg_has_role(%s, %s, 'MEMBER')", [role, owner])
        if role == owner or found[0] or cursor.fetchone()[0]:
            raise CommandError(
                f"Роль {role} — владелец таблиц, член его роли, суперпользователь или может создавать роли: она может снять триггеры журнала"
            )
        cursor.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname = %s AND tableowner = %s",
            [schema, role],
        )
        if cursor.fetchone()[0]:
            raise CommandError(f"Роль {role} владеет таблицами схемы {schema}")
        cursor.execute("SELECT has_schema_privilege(%s, %s, 'CREATE')", [role, schema])
        if cursor.fetchone()[0]:
            raise CommandError(f"У роли {role} есть CREATE на схеме {schema}")
