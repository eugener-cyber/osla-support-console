"""Рабочие часы службы с историей изменений (#139, ADR-0009).

Решения Архитектора 20.12.2026:
- часы меняют руководитель и администратор;
- новые часы применяются к обращениям и заявкам, поступившим после изменения, — сохранённые
  сроки не пересчитываются;
- метрики считаются по часам, действовавшим в каждый день: история передаётся в расчёт
  рабочего времени (``WorkSchedule.changes``).

До первого изменения действуют часы из окружения (``SUPPORT_DAY_START``/``SUPPORT_DAY_END``).
Часовой пояс — всегда ``SUPPORT_TZ``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, time

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from support.audit import acting_as
from support.models import StaffMember, WorkHoursChange
from support.services.business_time import HoursChange, WorkSchedule
from support.services.visibility import StaffRole

WORK_HOURS_LOCK = 0x05A11C49
STEP_MINUTES = 15


class WorkHoursError(ValueError):
    """Часы нельзя сохранить: текст объясняет почему."""


class NotAllowedError(PermissionError):
    """Автор уже не руководитель и не администратор или заблокирован."""


@dataclass(frozen=True, slots=True)
class CurrentHours:
    """Часы, действующие сегодня, и последнее изменение (``None`` — часы из окружения)."""

    day_start: time
    day_end: time
    timezone: str
    last: WorkHoursChange | None


def current_schedule() -> WorkSchedule:
    """График службы со всей историей изменений — один запрос к БД.

    Вызывать один раз на запрос или задачу и передавать дальше.
    """
    base: WorkSchedule = settings.SUPPORT_SCHEDULE
    changes: list[HoursChange] = []
    for change in WorkHoursChange.objects.order_by("version"):
        effective = timezone.localdate(change.changed_at, base.timezone)
        if changes and effective < changes[-1].effective_from:
            # Часы подов могут расходиться: дата не идёт назад, иначе график не построить и
            # встанут вход, обращения и дашборд (ревью #157). Действует старшая версия.
            effective = changes[-1].effective_from
        changes.append(HoursChange(effective, change.day_start, change.day_end))
    return replace(base, changes=tuple(changes))


def current_hours() -> CurrentHours:
    base: WorkSchedule = settings.SUPPORT_SCHEDULE
    last = WorkHoursChange.objects.select_related("changed_by").order_by("-version").first()
    start, end = (last.day_start, last.day_end) if last else (base.day_start, base.day_end)
    return CurrentHours(start, end, str(base.timezone), last)


def _check(day_start: time, day_end: time) -> None:
    for value in (day_start, day_end):
        if value.second or value.microsecond or value.minute % STEP_MINUTES:
            raise WorkHoursError(f"Время задаётся с шагом {STEP_MINUTES} минут")
    if day_end <= day_start:
        raise WorkHoursError("Конец рабочего дня должен быть позже начала")


def change_hours(
    actor: StaffMember, day_start: time, day_end: time, now: datetime | None = None
) -> WorkHoursChange | None:
    """Сохранить новые часы. Те же часы, что сейчас, — ``None``, без записи."""
    _check(day_start, day_end)
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [WORK_HOURS_LOCK])
        # Роль и блокировка — по базе под замком, а не по объекту запроса (как в #125).
        fresh = StaffMember.objects.filter(
            pk=actor.pk, role__in=(StaffRole.LEAD, StaffRole.ADMIN), is_blocked=False
        ).first()
        if fresh is None:
            raise NotAllowedError("Рабочие часы службы меняют руководитель и администратор")
        current = current_hours()
        if (current.day_start, current.day_end) == (day_start, day_end):
            return None
        version = current.last.version + 1 if current.last else 1
        change = WorkHoursChange(
            version=version,
            day_start=day_start,
            day_end=day_end,
            changed_at=now or timezone.now(),
            changed_by=fresh,
        )
        with acting_as(fresh):
            change.save()
        return change
