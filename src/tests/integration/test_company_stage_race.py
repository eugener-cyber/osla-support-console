"""Два первых PUT одной отметки этапа идут по очереди (ревью #86).

Отдельный модуль без ``pytestmark``: тесту с потоками нужна база через ``allow_test_flush``.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from uuid import uuid4

from django.db import connection
from rest_framework.test import APIClient

from support.models import AuditEntry, ClientCompany, CompanyStage, StaffMember
from support.services.visibility import StaffRole


def test_first_marks_wait_for_each_other_instead_of_failing(
    restore_truncate_guard: None, allow_test_flush: None
) -> None:
    created = datetime(2026, 12, 1, tzinfo=UTC)
    company = ClientCompany.objects.create(
        id=uuid4(), name="Монолит", type="CUSTOMER", core_created_at=created,
        core_updated_at=created,
    )  # fmt: skip
    lead = StaffMember.objects.create(
        full_name="Руководитель", yandex_login="lead@osla.example", role=StaffRole.LEAD
    )
    url = f"/api/v1/companies/{company.id}/stages/1/"
    started = threading.Event()

    def mark(day: str) -> int:
        api = APIClient()
        api.force_authenticate(user=lead)  # type: ignore[arg-type]
        try:
            started.set()
            return api.put(url, {"reachedAt": day}, format="json").status_code
        finally:
            connection.close()

    # При ошибке соединение закрывается раньше, чем пул ждёт потоки: замок свободен, тест падает.
    with ThreadPoolExecutor(max_workers=2) as pool, closing(connection.copy()) as holder:
        db = holder.cursor()
        # Держим строку компании, пока оба запроса не встанут в очередь за ней.
        db.execute("BEGIN")
        db.execute("SELECT 1 FROM support_clientcompany WHERE id = %s FOR UPDATE", [company.id])
        first = pool.submit(mark, "2026-11-20T10:00:00+03:00")
        second = pool.submit(mark, "2026-11-21T10:00:00+03:00")
        assert started.wait(5)
        time.sleep(0.3)
        assert not first.done() and not second.done()
        db.execute("COMMIT")
        assert (first.result(10), second.result(10)) == (200, 200)

    assert CompanyStage.objects.filter(company_id=company.id).count() == 1
    assert AuditEntry.objects.filter(action="company_stage_changed").count() == 2
