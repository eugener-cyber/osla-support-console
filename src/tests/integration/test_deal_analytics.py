"""Аналитика продаж (#193, PR 6). Данные придуманные."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from pytest_mock import MockerFixture
from rest_framework.test import APIClient

from support.deal_analytics import Period, period_bounds, sales_analytics
from support.deals import NewDeal, create_deal, lose, move
from support.models import Deal, DealEvent, ModuleKey, StaffMember
from support.modules import toggle
from support.services.deals import Pipeline
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
W = Pipeline.WORKSPACE


def staff(name: str, role: StaffRole = StaffRole.SALES) -> StaffMember:
    return StaffMember.objects.create(
        full_name=name, role=role, yandex_login=f"{uuid4().hex[:8]}@osla.example"
    )


def deal(owner: StaffMember, created: datetime = T0, pipeline: Pipeline = W) -> Deal:
    made = create_deal(owner, NewDeal(pipeline, "ООО «Пример»", {"amount": "1000.50"}))
    Deal.objects.filter(pk=made.pk).update(created_at=created)
    made.refresh_from_db()
    return made


def at(item: Deal, when: datetime) -> None:
    """Последнее событие сделки — в момент ``when`` (события пишутся с текущим временем)."""
    last = item.events.order_by("-created_at").first()
    assert last is not None
    DealEvent.objects.filter(pk=last.pk).update(created_at=when)


@pytest.mark.parametrize(
    ("period", "day", "bounds"),
    [
        (Period.WEEK, date(2026, 12, 17), (date(2026, 12, 14), date(2026, 12, 21))),
        (Period.MONTH, date(2026, 12, 17), (date(2026, 12, 1), date(2027, 1, 1))),
        (Period.QUARTER, date(2026, 11, 2), (date(2026, 10, 1), date(2027, 1, 1))),
        (Period.QUARTER, date(2026, 2, 28), (date(2026, 1, 1), date(2026, 4, 1))),
    ],
)
def test_period_bounds(period: Period, day: date, bounds: tuple[date, date]) -> None:
    assert period_bounds(period, day) == bounds


def test_empty_cohort_has_no_zeros_for_unknowns() -> None:
    result = sales_analytics(W, Period.MONTH, date(2026, 12, 5), NOW)
    assert result["total"] == {
        "deals": 0, "won": 0, "wonAmount": "0", "conversion": None, "medianCycleDays": None,
    }  # fmt: skip
    assert result["stages"][0] == {
        "stage": "new", "entered": 0, "advanced": 0, "lost": 0, "conversion": None,
        "medianDays": None, "open": 0,
    }  # fmt: skip
    assert result["lossReasons"] == [] and result["managers"] == []
    assert result["period"] == {"start": date(2026, 12, 1), "end": date(2026, 12, 31)}


def test_cohort_counts_by_history_not_by_board() -> None:
    anna, boris = staff("Анна"), staff("Борис")
    won = deal(anna)
    move(anna, won.id, "qualification")
    at(won, T0 + timedelta(days=2))
    move(anna, won.id, "won", now=T0 + timedelta(days=6))
    at(won, T0 + timedelta(days=6))
    lost = deal(anna)
    move(anna, lost.id, "qualification")
    at(lost, T0 + timedelta(days=4))
    lose(anna, lost.id, "timing", "позже", now=T0 + timedelta(days=5))
    at(lost, T0 + timedelta(days=5))
    stale = deal(boris)  # стоит на «новой» с 1 декабря — дольше 7 дней
    fresh = deal(boris)
    move(boris, fresh.id, "verification")  # через стадию
    at(fresh, NOW - timedelta(days=1))
    deal(boris, created=datetime(2026, 11, 30, 20, 59, tzinfo=UTC))  # 23:59 МСК — ноябрь
    deal(boris, pipeline=Pipeline.SALES)

    result = sales_analytics(W, Period.MONTH, date(2026, 12, 5), NOW)

    assert result["total"] == {
        "deals": 4, "won": 1, "wonAmount": "1000.50", "conversion": 25.0, "medianCycleDays": 6.0,
    }  # fmt: skip
    stages = {row["stage"]: row for row in result["stages"]}
    assert stages["new"] == {
        "stage": "new", "entered": 4, "advanced": 3, "lost": 0, "conversion": 75.0,
        "medianDays": 4.0, "open": 1,  # 2, 4 и 18 дней
    }  # fmt: skip
    assert stages["qualification"] == {
        "stage": "qualification", "entered": 2, "advanced": 1, "lost": 1, "conversion": 50.0,
        "medianDays": 2.5, "open": 0,
    }  # fmt: skip
    assert stages["verification"]["entered"] == 1 and stages["verification"]["open"] == 1
    assert "won" not in stages and "lost" not in stages
    assert result["lossReasons"] == [{"reason": "timing", "count": 1}]
    assert [
        (row["name"], row["deals"], row["won"], row["lost"], row["open"], row["stale"])
        for row in result["managers"]
    ] == [("Анна", 2, 1, 1, 0, 0), ("Борис", 2, 0, 0, 2, 1)]
    assert str(stale.pk) not in str(result)


def test_api_analytics(mocker: MockerFixture) -> None:
    mocker.patch("support.api.deals._today", return_value=date(2026, 12, 5))
    toggle(staff("Админ", StaffRole.ADMIN), ModuleKey.CRM, True)
    lead = staff("Руководитель", StaffRole.LEAD)
    deal(lead)
    api = APIClient()
    api.force_authenticate(user=lead)  # type: ignore[arg-type]

    body = api.get("/api/v1/deals/analytics/", {"pipeline": "workspace"}).json()
    assert body["total"]["deals"] == 1 and body["period"]["start"] == "2026-12-01"
    week = api.get(
        "/api/v1/deals/analytics/",
        {"pipeline": "workspace", "period": "week", "date": "2026-11-20"},
    ).json()
    assert week["total"]["deals"] == 0 and week["period"]["start"] == "2026-11-16"
    assert api.get("/api/v1/deals/analytics/", {"pipeline": "x"}).status_code == 400
    assert api.get("/api/v1/deals/analytics/").status_code == 400
    assert Decimal(body["total"]["wonAmount"]) == 0
