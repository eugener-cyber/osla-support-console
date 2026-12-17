"""Шлюз к внутреннему API ASU-S-CATALOG: производственные календари и их исключения."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import Any

from asu_s_sdk.connectors.asu_s.catalog import AsuCatalogConnector

from support.asu_gateway import AsuGateway, ContractError, Fields, ServiceUnavailable
from support.services.production_calendar import CatalogCalendar

PAGE_SIZE = 500
CALENDARS = "/api/internal/v1/planning/production_calendar/"
EXCEPTIONS = "/api/internal/v1/planning/calendar_exception/"


class CatalogUnavailable(ServiceUnavailable):
    """CATALOG не ответил или ответил ошибкой: копию календаря не менять, повторить позже."""


class CatalogContractError(ContractError):
    """Ответ CATALOG не совпал с ожидаемой схемой."""


def _fields(raw: object, where: str) -> Fields:
    return Fields(CatalogContractError, raw, where)


def _integer(fields: Fields, name: str) -> int:
    value = fields.raw.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise CatalogContractError(f"{fields.where}.{name}: ожидалось целое число")
    return value


def _calendar(raw: object) -> CatalogCalendar:
    f = _fields(raw, "production_calendar")
    return CatalogCalendar(
        id=f.uuid("id"),
        year=_integer(f, "year"),
        version=_integer(f, "version"),
        country_code=f.text("country_code"),
        region_code=f.text("region_code"),
        company_id=f.optional_uuid("company_id"),
        organization_id=f.optional_uuid("organization_id"),
        is_active=f.flag("is_active"),
    )


def _exception(raw: object) -> tuple[date, int]:
    f = _fields(raw, "calendar_exception")
    try:
        day = date.fromisoformat(f.text("on_date"))
    except ValueError:
        raise CatalogContractError("calendar_exception.on_date: ожидалась дата") from None
    return day, _integer(f, "minutes")


class CatalogGateway(AsuGateway):
    """Чтение производственных календарей CATALOG."""

    service = "CATALOG"
    host_setting = "ASU_S_CATALOG_HOST"
    unavailable = CatalogUnavailable

    def _pages(self, endpoint: str, params: dict[str, Any]) -> Iterator[object]:
        c = self._connector(AsuCatalogConnector)
        offset = 0
        while True:
            page = _fields(
                self._call(c, endpoint, {**params, "limit": PAGE_SIZE, "offset": offset}), endpoint
            )
            results = page.items("results")
            yield from results
            offset += len(results)
            if not results or page.raw.get("next") is None:
                return

    def calendars(self) -> list[CatalogCalendar]:
        """Все календари CATALOG (их единицы): выбор нужного — ``pick_calendar``."""
        return [_calendar(item) for item in self._pages(CALENDARS, {"ordering": "created_at"})]

    def exceptions(self, calendar: CatalogCalendar) -> dict[date, int]:
        """Исключения календаря: дата → рабочих минут."""
        days: dict[date, int] = {}
        for item in self._pages(EXCEPTIONS, {"calendar_ids": str(calendar.id)}):
            day, minutes = _exception(item)
            if day in days:
                raise CatalogContractError(f"calendar_exception: дата {day} повторяется")
            days[day] = minutes
        return days
