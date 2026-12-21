"""Аналитика продаж (#193, ADR-0018): когорта сделок, созданных за период.

Считается по истории переходов (``DealEvent``), а не по снимку доски: сделка, прошедшая
стадию, учитывается в ней, даже если уже ушла дальше. Сделки двигаются только вперёд, поэтому
каждая стадия у сделки бывает не больше одного раза. Медиана пустой выборки — ``None``
(в интерфейсе «—», а не 0). Ни контактов, ни ИНН, ни сумм отдельных сделок в ответе нет.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from statistics import median
from typing import Any, Final
from uuid import UUID

from django.conf import settings

from support.models import Deal, DealEvent
from support.services.deals import FINAL_STAGES, LOST, WON, Pipeline, stage_keys

STALE_DAYS: Final = 7
DAY: Final = 86400


class Period(StrEnum):
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"


def period_bounds(period: Period, day: date) -> tuple[date, date]:
    """Период, в который попадает ``day``: [начало, конец). Неделя — с понедельника."""
    if period is Period.WEEK:
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=7)
    months = 1 if period is Period.MONTH else 3
    first = (day.month - 1) // months * months + 1
    start = day.replace(month=first, day=1)
    shift = start.month - 1 + months
    return start, start.replace(year=start.year + shift // 12, month=shift % 12 + 1)


def _days(values: list[float]) -> float | None:
    return round(median(values) / DAY, 1) if values else None


def _share(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


@dataclass
class _Stage:
    entered: int = 0
    advanced: int = 0
    lost: int = 0
    open: int = 0
    seconds: list[float] = field(default_factory=list)


def _paths(deals: list[Deal]) -> dict[UUID, list[tuple[str, datetime]]]:
    """Путь каждой сделки: (стадия, когда вошла), начиная с первой стадии воронки."""
    paths = {deal.pk: [(stage_keys(Pipeline(deal.pipeline))[0], deal.created_at)] for deal in deals}
    events = DealEvent.objects.filter(
        deal_id__in=paths, kind__in=[DealEvent.Kind.STAGE, DealEvent.Kind.LOST]
    ).order_by("created_at")
    for event in events:
        stage = LOST if event.kind == DealEvent.Kind.LOST else event.details["to"]
        paths[event.deal_id].append((stage, event.created_at))
    return paths


def sales_analytics(pipeline: Pipeline, period: Period, day: date, now: datetime) -> dict[str, Any]:
    """Итоги, стадии, причины отказа и менеджеры по сделкам, созданным за период по Москве."""
    start, end = period_bounds(period, day)
    tz = settings.SUPPORT_SCHEDULE.timezone
    deals = list(
        Deal.objects.filter(
            pipeline=pipeline,
            created_at__gte=datetime.combine(start, time.min, tzinfo=tz),
            created_at__lt=datetime.combine(end, time.min, tzinfo=tz),
        ).select_related("owner")
    )
    paths = _paths(deals)
    stages = {key: _Stage() for key in stage_keys(pipeline) if key not in FINAL_STAGES}
    for path in paths.values():
        for (stage, since), (after, until) in zip(path, path[1:]):
            row = stages[stage]
            row.entered += 1
            row.lost += after == LOST
            row.advanced += after != LOST
            row.seconds.append((until - since).total_seconds())
        if path[-1][0] not in FINAL_STAGES:
            stages[path[-1][0]].entered += 1
            stages[path[-1][0]].open += 1

    won = [deal for deal in deals if deal.stage == WON]
    cycles = [(deal.closed_at - deal.created_at).total_seconds() for deal in won if deal.closed_at]
    stale_before = now - timedelta(days=STALE_DAYS)
    managers: dict[UUID, dict[str, Any]] = defaultdict(
        lambda: {"deals": 0, "won": 0, "lost": 0, "open": 0, "stale": 0}
    )
    for deal in deals:
        manager = managers[deal.owner_id]
        manager["name"] = deal.owner.full_name
        manager["deals"] += 1
        manager["won"] += deal.stage == WON
        manager["lost"] += deal.stage == LOST
        if deal.stage not in FINAL_STAGES:
            manager["open"] += 1
            manager["stale"] += paths[deal.pk][-1][1] < stale_before
    return {
        "period": {"start": start, "end": end - timedelta(days=1)},
        "total": {
            "deals": len(deals),
            "won": len(won),
            "wonAmount": str(sum((deal.amount or Decimal(0) for deal in won), Decimal(0))),
            "conversion": _share(len(won), len(deals)),
            "medianCycleDays": _days(cycles),
        },
        "stages": [
            {"stage": key, "entered": row.entered, "advanced": row.advanced, "lost": row.lost,
             "conversion": _share(row.advanced, row.entered),
             "medianDays": _days(row.seconds), "open": row.open}
            for key, row in stages.items()
        ],  # fmt: skip
        "lossReasons": [
            {"reason": reason, "count": count}
            for reason, count in Counter(
                deal.loss_reason for deal in deals if deal.stage == LOST
            ).most_common()
        ],
        "managers": sorted(
            ({"id": str(pk)} | row for pk, row in managers.items()),
            key=lambda row: (-row["deals"], row["name"]),
        ),
    }
