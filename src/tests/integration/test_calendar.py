"""Копия производственного календаря CATALOG и срок первого ответа при создании (WP8b, #63)."""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, time
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from pytest_mock import MockerFixture

from support import tickets
from support.catalog.calendar import StoredCalendar
from support.catalog.gateway import CatalogContractError, CatalogGateway, CatalogUnavailable
from support.catalog.sync import sync_calendar
from support.models import CalendarDayCopy, CalendarYear, ClientCompany, ClientUser, TicketMessage
from support.services.business_time import CalendarDay
from support.services.tickets import TicketType
from support.tasks import sync_calendar_task

pytestmark = pytest.mark.django_db

MSK = ZoneInfo("Europe/Moscow")
T0 = datetime(2026, 12, 1, tzinfo=UTC)


class FakeCatalog:
    """CATALOG по схеме internal v1 1.6.6: календари и исключения, постранично."""

    def __init__(self) -> None:
        self.calendars: list[dict[str, Any]] = []
        self.exceptions: list[dict[str, Any]] = []
        self.fail: int | None = None
        self.requests: list[httpx.Request] = []

    def calendar(self, year: int, /, **over: Any) -> dict[str, Any]:
        item = {
            "id": str(uuid4()), "api_client_id": None, "company_id": None,
            "organization_id": None, "author_id": None, "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z", "name": f"РФ {year}", "country_code": "RU",
            "region_code": "", "year": year, "version": 1, "effective_from": None,
            "is_active": True,
        } | over  # fmt: skip
        self.calendars.append(item)
        return item

    def exception(self, calendar: dict[str, Any], day: date, minutes: int) -> None:
        self.exceptions.append(
            {"id": str(uuid4()), "calendar_id": calendar["id"], "on_date": day.isoformat(),
             "minutes": minutes, "reason": "праздник"}
        )  # fmt: skip

    def gateway(self) -> CatalogGateway:
        return CatalogGateway(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail:
            return httpx.Response(self.fail, json={})
        params = request.url.params
        if request.url.path.endswith("/production_calendar/"):
            items = self.calendars
        else:
            items = [e for e in self.exceptions if e["calendar_id"] == params["calendar_ids"]]
        offset, limit = int(params["offset"]), int(params["limit"])
        page = items[offset : offset + limit]
        more = offset + limit < len(items)
        body = {"count": len(items), "next": "n" if more else None, "previous": None,
                "results": page}  # fmt: skip
        return httpx.Response(200, content=json.dumps(body))


@pytest.fixture
def catalog() -> FakeCatalog:
    return FakeCatalog()


# --- шлюз ----------------------------------------------------------------------------------


def test_gateway_reads_pages(catalog: FakeCatalog, mocker: MockerFixture) -> None:
    mocker.patch("support.catalog.gateway.PAGE_SIZE", 2)
    cal = catalog.calendar(2027)
    for d in range(1, 6):
        catalog.exception(cal, date(2027, 1, d), 0)

    gateway = catalog.gateway()
    (parsed,) = gateway.calendars()

    assert gateway.exceptions(parsed) == {date(2027, 1, d): 0 for d in range(1, 6)}
    assert len(catalog.requests) == 1 + 3
    assert catalog.requests[0].url.host == "catalog.test"


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"year": "2027"}, "year: ожидалось целое"),
        ({"version": True}, "version: ожидалось целое"),
        ({"company_id": "x"}, "company_id: ожидался UUID"),
        ({"is_active": "yes"}, "is_active: ожидалось true/false"),
        ({"organization_id": 5}, "organization_id: ожидалась строка"),
    ],
)
def test_gateway_checks_calendar_fields(
    catalog: FakeCatalog, over: dict[str, Any], message: str
) -> None:
    catalog.calendar(2027, **over)

    with pytest.raises(CatalogContractError, match=message):
        catalog.gateway().calendars()


def test_gateway_checks_exceptions(catalog: FakeCatalog) -> None:
    cal = catalog.calendar(2027)
    catalog.exception(cal, date(2027, 1, 1), 0)
    catalog.exceptions[0]["on_date"] = "01.01.2027"
    gateway = catalog.gateway()
    (parsed,) = gateway.calendars()

    with pytest.raises(CatalogContractError, match="on_date: ожидалась дата"):
        gateway.exceptions(parsed)

    catalog.exceptions[0]["on_date"] = "2027-01-01"
    catalog.exception(cal, date(2027, 1, 1), 480)
    with pytest.raises(CatalogContractError, match="повторяется"):
        gateway.exceptions(parsed)


def test_bad_exception_is_a_contract_error(catalog: FakeCatalog) -> None:
    cal = catalog.calendar(2027)
    catalog.exception(cal, date(2026, 12, 31), 0)

    with pytest.raises(CatalogContractError, match="calendar_exception: исключение 2026-12-31"):
        sync_calendar(date(2027, 3, 1), catalog.gateway())


def test_gateway_failure(catalog: FakeCatalog) -> None:
    catalog.fail = 503

    with pytest.raises(CatalogUnavailable, match="CATALOG ответил 503"):
        catalog.gateway().calendars()


# --- копия ---------------------------------------------------------------------------------


def test_sync_copies_this_and_next_year(catalog: FakeCatalog) -> None:
    this, nxt = catalog.calendar(2026), catalog.calendar(2027, version=2)
    catalog.exception(this, date(2026, 12, 31), 420)
    catalog.exception(nxt, date(2027, 1, 1), 0)

    result = sync_calendar(date(2026, 12, 17), catalog.gateway())

    assert (result.saved, result.missing) == ([2026, 2027], [])
    assert CalendarDayCopy.objects.count() == 365 + 365
    assert CalendarYear.objects.get(year=2027).version == 2
    calendar = StoredCalendar()
    assert calendar.day(date(2026, 12, 31)) == CalendarDay(True, 60)
    assert calendar.day(date(2027, 1, 1)) == CalendarDay(False)
    assert calendar.day(date(2028, 1, 3)) is None
    assert str(CalendarYear.objects.get(year=2027)) == "2027 (версия 2)"
    assert str(CalendarDayCopy.objects.get(day=date(2027, 1, 1))) == "2027-01-01"


def test_resync_replaces_days_and_keeps_a_year_that_disappeared(catalog: FakeCatalog) -> None:
    this = catalog.calendar(2026)
    nxt = catalog.calendar(2027)
    sync_calendar(date(2026, 12, 17), catalog.gateway())

    catalog.exception(this, date(2026, 12, 30), 0)
    catalog.calendars.remove(nxt)
    result = sync_calendar(date(2026, 12, 17), catalog.gateway())

    assert result.missing == [2027]
    assert CalendarDayCopy.objects.get(day=date(2026, 12, 30)).is_working is False
    assert CalendarYear.objects.filter(year=2027).exists()


@pytest.mark.parametrize(
    ("today", "level"),
    [(date(2027, 11, 30), None), (date(2027, 12, 1), logging.WARNING)],
)
def test_missing_next_year_warns_from_december(
    catalog: FakeCatalog, caplog: pytest.LogCaptureFixture, today: date, level: int | None
) -> None:
    catalog.calendar(2027)

    with caplog.at_level(logging.WARNING, logger="support.catalog.sync"):
        sync_calendar(today, catalog.gateway())

    assert [r.levelno for r in caplog.records] == ([level] if level else [])


def test_missing_current_year_is_an_error(
    catalog: FakeCatalog, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="support.catalog.sync"):
        result = sync_calendar(date(2027, 3, 1), catalog.gateway())

    assert result.missing == [2027, 2028]
    assert [r.levelno for r in caplog.records] == [logging.ERROR]


def test_task_and_command(catalog: FakeCatalog, mocker: MockerFixture) -> None:
    catalog.calendar(date.today().year)
    mocker.patch("support.catalog.sync.CatalogGateway", side_effect=catalog.gateway)
    out = io.StringIO()

    task_result = sync_calendar_task()
    call_command("calendar_sync", stdout=out)

    assert task_result["saved"] == [date.today().year]
    assert out.getvalue().startswith(f"Скопированы годы: {date.today().year}. Нет в CATALOG:")


def test_calendar_sync_is_scheduled_and_retried() -> None:
    entry = settings.CELERY_BEAT_SCHEDULE["sync_calendar_task"]
    assert entry["task"] == "support.tasks.sync_calendar_task"
    assert sync_calendar_task.autoretry_for == (CatalogUnavailable,)


# --- создание обращения --------------------------------------------------------------------


@pytest.fixture
def open_ticket(catalog: FakeCatalog) -> Callable[..., Any]:
    company = ClientCompany.objects.create(
        id=uuid4(), name="СК Монолит", type="CUSTOMER", core_created_at=T0, core_updated_at=T0
    )
    author = ClientUser.objects.create(
        id=uuid4(), full_name="Петров Пётр", email="p@example.test", is_active=True,
        is_blocked=False, core_created_at=T0,
    )  # fmt: skip

    def make(at: datetime, ticket_type: TicketType = TicketType.BLOCKING) -> Any:
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("django.utils.timezone.now", lambda: at)
            return tickets.open_ticket(
                company=company, author=author, subject="Не открывается проект",
                ticket_type=ticket_type, text="Ошибка при входе", context={"device": "web"},
            )  # fmt: skip

    return make


def test_ticket_opened_in_working_hours(catalog: FakeCatalog, open_ticket: Any) -> None:
    catalog.calendar(2026)
    sync_calendar(date(2026, 12, 17), catalog.gateway())

    ticket = open_ticket(datetime(2026, 12, 17, 12, tzinfo=MSK))

    assert ticket.first_response_due_at == datetime(2026, 12, 17, 13, tzinfo=MSK)
    assert ticket.arrived_after_hours is False
    (message,) = ticket.messages.all()
    assert (message.sender, message.text) == (TicketMessage.Sender.USER, "Ошибка при входе")


def test_ticket_opened_at_night(catalog: FakeCatalog, open_ticket: Any) -> None:
    catalog.calendar(2026)
    sync_calendar(date(2026, 12, 17), catalog.gateway())

    ticket = open_ticket(datetime(2026, 12, 17, 23, tzinfo=MSK), TicketType.PROPOSAL)

    assert ticket.arrived_after_hours is True
    assert ticket.first_response_due_at == datetime(2026, 12, 22, 10, tzinfo=MSK)


def test_ticket_without_calendar_has_no_due(
    open_ticket: Any, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="support.tickets"):
        ticket = open_ticket(datetime(2026, 12, 17, 23, tzinfo=MSK))

    assert ticket.first_response_due_at is None and ticket.arrived_after_hours is False
    (record,) = caplog.records
    assert f"№{ticket.number}" in record.getMessage()
    assert "Не открывается" not in record.getMessage() and "Петров" not in record.getMessage()


def test_due_for_uses_the_stored_calendar(catalog: FakeCatalog) -> None:
    catalog.calendar(2026)
    sync_calendar(date(2026, 12, 17), catalog.gateway())

    due = tickets.due_for()(TicketType.TECHNICAL, datetime(2026, 12, 17, 12, tzinfo=MSK))

    assert due == datetime(2026, 12, 17, 16, tzinfo=MSK)


# --- настройки -----------------------------------------------------------------------------


def test_schedule_comes_from_settings() -> None:
    schedule = settings.SUPPORT_SCHEDULE
    assert (str(schedule.timezone), schedule.day_start, schedule.day_end) == (
        "Europe/Moscow",
        time(10),
        time(19),
    )


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"SUPPORT_TZ": "Moscow/Nowhere"}, "неизвестный часовой пояс"),
        ({"SUPPORT_DAY_START": "25:00"}, "Рабочие часы службы"),
        ({"SUPPORT_DAY_END": "09:00"}, "конец рабочего дня должен быть позже начала"),
        ({"SUPPORT_TZ": ""}, "Не задана переменная окружения SUPPORT_TZ"),
    ],
)
def test_bad_schedule_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], message: str
) -> None:
    from project import settings as project_settings

    for name, value in env.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(ImproperlyConfigured, match=message):
        project_settings._schedule()


def test_day_off_cannot_be_shortened() -> None:
    from django.db import IntegrityError

    with pytest.raises(IntegrityError):
        CalendarDayCopy.objects.create(day=date(2027, 1, 1), is_working=False, shortened_minutes=60)
