"""Задачи по сделкам и напоминания (#193, PR 5). Данные придуманные."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from django.conf import settings
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from support import staff_admin
from support.api.deals import _today
from support.audit import SYSTEM, acting_as
from support.deals import (
    NewDeal,
    add_task,
    anonymize_expired,
    create_deal,
    due_reminders,
    lose,
    move,
    set_task_done,
)
from support.models import AuditEntry, Deal, DealTask, ModuleKey, StaffMember
from support.modules import toggle
from support.notifications import tasks as notices
from support.services.deals import DealClosedError, DealRuleError, Pipeline
from support.services.visibility import StaffRole
from support.tasks import remind_deal_tasks_task
from tests.integration.test_application_notices import Fake

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 15)
NOW = datetime(2026, 12, 15, 5, 0, tzinfo=UTC)
SECRET = "Позвонить Ивану +7 900 111-22-33"


def staff(role: StaffRole = StaffRole.SALES) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role}", role=role, yandex_login=f"{uuid4().hex[:8]}@osla.example"
    )


def deal(owner: StaffMember) -> Deal:
    fields = {"inn": "7701234567", "contact_name": "Иван Петров"}
    return create_deal(owner, NewDeal(Pipeline.WORKSPACE, "ООО «Пример»", fields))


def task(owner: StaffMember, on: Deal, due: date = TODAY, text: str = SECRET) -> DealTask:
    return add_task(owner, on.id, text, due, TODAY)


def crm_on() -> None:
    toggle(staff(StaffRole.ADMIN), ModuleKey.CRM, True)


# --- операции ---


def test_task_text_stays_out_of_history_and_journal() -> None:
    sales = staff()
    item = task(sales, deal(sales), TODAY + timedelta(days=3))
    event = item.deal.events.last()
    assert event is not None and event.details == {
        "task": str(item.pk), "action": "added", "due": "2026-12-18",
    }  # fmt: skip
    journal = str(list(AuditEntry.objects.values_list("details", flat=True)))
    assert "Ивану" not in journal and "111-22-33" not in journal and "1112233" not in journal
    assert str(item) == f"Задача по сделке D-{item.deal.number}"


@pytest.mark.parametrize(
    ("text", "due", "message"),
    [(" ", TODAY, "Текст задачи"), ("x" * 501, TODAY, "Текст задачи"),
     ("Звонок", TODAY - timedelta(days=1), "в прошлом")],
)  # fmt: skip
def test_task_rules(text: str, due: date, message: str) -> None:
    sales = staff()
    with pytest.raises(DealRuleError, match=message):
        task(sales, deal(sales), due, text)


def test_done_and_reopen_once_and_not_on_closed_deal() -> None:
    sales = staff()
    on = deal(sales)
    item = task(sales, on)
    assert set_task_done(sales, item.pk, True, NOW).done_at == NOW
    assert set_task_done(sales, item.pk, True, NOW + timedelta(hours=1)).done_at == NOW
    assert set_task_done(sales, item.pk, False, NOW).done_at is None
    actions = [e.details["action"] for e in on.events.filter(kind="task")]
    assert actions == ["added", "done", "reopened"]
    move(sales, on.id, "won")
    with pytest.raises(DealClosedError):
        set_task_done(sales, item.pk, True, NOW)
    with pytest.raises(DealClosedError):
        task(sales, on)


def test_lost_deal_task_text_is_erased_with_contact(settings: Any) -> None:
    settings.DEAL_LOST_RETENTION_DAYS = 365
    sales = staff()
    on = deal(sales)
    item = task(sales, on)
    lose(sales, on.id, "timing", "позже", now=NOW - timedelta(days=400))
    assert anonymize_expired(NOW) == 1
    item.refresh_from_db()
    assert item.text == ""


# --- напоминания ---


def test_reminders_day_before_and_on_the_day_once() -> None:
    sales = staff()
    on, closed = deal(sales), deal(sales)
    tomorrow, today = task(sales, on, TODAY + timedelta(days=1)), task(sales, on)
    later = task(sales, on, TODAY + timedelta(days=2))
    done = task(sales, on)
    set_task_done(sales, done.pk, True, NOW)
    task(sales, closed)
    move(sales, closed.id, "won")
    assert sorted(due_reminders(TODAY, NOW)) == sorted([(tomorrow.pk, "before"), (today.pk, "due")])
    assert due_reminders(TODAY, NOW) == []
    # Назавтра вчерашняя «завтра» — уже «сегодня»; просроченная не напоминается.
    assert sorted(due_reminders(TODAY + timedelta(days=1), NOW)) == sorted(
        [(tomorrow.pk, "due"), (later.pk, "before")]
    )


def test_reminders_lock_only_tasks_in_one_order() -> None:
    """Два запуска берут задачи по возрастанию id, а сделки не блокируют (#328)."""
    with CaptureQueriesContext(connection) as queries:
        due_reminders(TODAY, NOW)
    [sql] = [q["sql"] for q in queries.captured_queries if "FOR UPDATE" in q["sql"]]
    table = f'"{DealTask._meta.db_table}"'
    assert sql.endswith(f'ORDER BY {table}."id" ASC FOR UPDATE OF {table}')


def test_daily_task_queues_letters_only_with_module_on(mocker: MockerFixture) -> None:
    delay: MagicMock = mocker.patch.object(notices.send_deal_task_reminder, "delay")
    sales = staff()
    item = task(sales, deal(sales))
    mocker.patch("django.utils.timezone.now", return_value=NOW)
    assert remind_deal_tasks_task() == 0
    crm_on()
    assert remind_deal_tasks_task() == 1
    delay.assert_called_once_with(str(item.pk), "due")


@pytest.fixture
def fake(mocker: MockerFixture) -> Fake:
    stub = Fake()
    mocker.patch("support.notifications.tasks.NotificationsGateway", side_effect=stub.gateway)
    return stub


def test_letter_has_only_number_due_and_link(fake: Fake) -> None:
    crm_on()
    sales = staff()
    item = task(sales, deal(sales), TODAY + timedelta(days=1))
    with override_settings(CONSOLE_PUBLIC_URL="https://console.test"):
        notices.send_deal_task_reminder(str(item.pk), "before")
    [request] = fake.requests
    body = json.loads(request.content)
    number = item.deal.number
    assert (body["email"], body["title"]) == (
        sales.yandex_login, f"Задача по сделке D-{number}: срок завтра",
    )  # fmt: skip
    title, text = notices.deal_task_notice(item, "due", "")
    assert text == f"Срок задачи по сделке D-{number} — сегодня, 16.12.2026."
    for secret in ("Пример", "7701234567", "Иван", "111-22-33"):
        assert secret not in json.dumps(body, ensure_ascii=False) + title + text
    assert f"https://console.test/sales/deals/{item.deal_id}" in body["message"]


def test_no_letter_when_off_done_closed_or_blocked(fake: Fake) -> None:
    sales, other = staff(), staff()
    first, second = deal(sales), deal(other)
    item, done, owned = task(sales, first), task(sales, first), task(other, second)
    notices.send_deal_task_reminder(str(item.pk), "due")  # модуль выключен
    crm_on()
    with override_settings(DEAL_REMINDER_EMAIL_ENABLED=False):
        notices.send_deal_task_reminder(str(item.pk), "due")
    set_task_done(sales, done.pk, True, NOW)
    notices.send_deal_task_reminder(str(done.pk), "due")
    notices.send_deal_task_reminder(str(uuid4()), "due")
    staff_admin.set_blocked(staff(StaffRole.ADMIN), other.pk, blocked=True)
    notices.send_deal_task_reminder(str(owned.pk), "due")
    move(sales, first.id, "won")
    notices.send_deal_task_reminder(str(item.pk), "due")
    third = staff()
    moved = task(third, deal(third))
    third.role = StaffRole.OPERATOR
    with acting_as(SYSTEM):
        third.save()
    notices.send_deal_task_reminder(str(moved.pk), "due")
    assert fake.requests == []


def test_rejected_letter_is_logged_without_address(
    fake: Fake, caplog: pytest.LogCaptureFixture
) -> None:
    fake.code = 400
    crm_on()
    sales = staff()
    item = task(sales, deal(sales))
    notices.send_deal_task_reminder(str(item.pk), "due")
    assert f"по сделке D-{item.deal.number} сотруднику {sales.pk}: NotificationsRejected" in (
        caplog.text
    )
    assert sales.yandex_login not in caplog.text


# --- API ---


def client_for(member: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=member)  # type: ignore[arg-type]
    return api


def test_api_tasks_of_a_deal_and_my_tasks(mocker: MockerFixture) -> None:
    mocker.patch("support.api.deals._today", return_value=TODAY)
    assert _today() == timezone.localdate(timezone=settings.SUPPORT_SCHEDULE.timezone)
    crm_on()
    sales, other = staff(), staff()
    mine, theirs = deal(sales), deal(other)
    api = client_for(sales)
    url = f"/api/v1/deals/{mine.id}/tasks/"
    created = api.post(url, {"text": "Звонок", "dueDate": "2026-12-16"}, format="json")
    assert created.status_code == 201, created.content
    assert created.json()["dueDate"] == "2026-12-16"
    assert (
        api.post(url, {"text": "Звонок", "dueDate": "2026-12-14"}, format="json").status_code == 400
    )
    assert api.post(url, {"dueDate": "2026-12-16"}, format="json").status_code == 400
    missing = f"/api/v1/deals/{uuid4()}/tasks/"
    assert (
        api.post(missing, {"text": "Т", "dueDate": "2026-12-16"}, format="json").status_code == 404
    )
    assert api.get(missing).status_code == 404
    task(other, theirs)
    assert [t["text"] for t in api.get(url).json()] == ["Звонок"]
    my = api.get("/api/v1/deals/tasks/").json()
    assert [(t["text"], t["deal"]["number"]) for t in my] == [("Звонок", mine.number)]
    done_url = f"/api/v1/deals/tasks/{created.json()['id']}/done/"
    assert api.post(done_url, {"done": True}, format="json").json()["doneAt"] is not None
    assert api.get("/api/v1/deals/tasks/").json() == []
    seen = AuditEntry.objects.filter(action__in=["deal_viewed", "deals_viewed"])
    assert {"part": "tasks", "count": 1} in [e.details for e in seen]
    assert {"view": "tasks", "count": 0} in [e.details for e in seen]
    assert api.post(done_url, {}, format="json").status_code == 400
    assert (
        api.post(f"/api/v1/deals/tasks/{uuid4()}/done/", {"done": True}, format="json").status_code
        == 404
    )
    move(sales, mine.id, "won")
    assert api.post(done_url, {"done": False}, format="json").status_code == 409
    assert api.post(url, {"text": "Т", "dueDate": "2026-12-16"}, format="json").status_code == 409
