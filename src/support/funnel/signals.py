"""Сигнал компании по сохранённым датам этапов — общий для портфеля и дашборда (ADR-0012)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from django.conf import settings

from support.catalog.calendar import StoredCalendar
from support.services.funnel import (
    DEFAULT_THRESHOLDS,
    CompanyInputs,
    CompanySignal,
    Stage,
    company_signal,
)


def assess(dates: Mapping[Stage, datetime], now: datetime) -> CompanySignal:
    """Сигнал компании. Этап 3 есть у каждой компании (дата создания в Core), поэтому текущий
    этап не раньше третьего: пороги в рабочем времени (этапы 1–2) и календарь не нужны.

    Сигналы «попытка не удалась» и «нет прав» ждут разбора «где остановился» (WP6b): их входы
    ``false``.
    """
    # Часы Core могут спешить: дата «из будущего» не должна ронять весь портфель.
    known = {stage: min(moment, now) for stage, moment in dates.items()}
    inputs = CompanyInputs(stage_dates=known, has_failed_user=False, has_permission_user=False)
    return company_signal(
        inputs, now, DEFAULT_THRESHOLDS, settings.SUPPORT_SCHEDULE, StoredCalendar()
    )
