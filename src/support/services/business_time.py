"""Нормативы в рабочем времени службы поддержки.

Рабочие часы службы задаёт :class:`WorkSchedule` (часовой пояс, начало и конец дня, история
изменений часов по датам — :class:`HoursChange`, #139), а какой
день рабочий и насколько он сокращён — производственный календарь (:class:`ProductionCalendar`).
Если календарь не знает дату, расчёт останавливается с :class:`CalendarGapError`: подставлять
обычную неделю нельзя, иначе праздники посчитаются рабочими днями.

Нормативы:

- :class:`WorkingMinutes` — N минут рабочего времени;
- :class:`WorkingDays` — «тот же час через N рабочих дней» (решение Архитектора 16.12.2026).
  Старт вне рабочего времени отсчитывается от начала следующего рабочего дня; если «тот же час»
  позже конца сокращённого целевого дня, срок — конец этого дня.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Final, Protocol
from zoneinfo import ZoneInfo

# Предел поиска рабочего дня: защищает от бесконечного цикла при календаре без рабочих дней.
MAX_DAYS_WITHOUT_WORK: Final = 366


class CalendarGapError(LookupError):
    """Производственный календарь не знает дату ``day``."""

    def __init__(self, day: date) -> None:
        super().__init__(f"производственный календарь не содержит {day.isoformat()}")
        self.day = day


@dataclass(frozen=True, slots=True)
class CalendarDay:
    """День производственного календаря: рабочий ли и на сколько минут сокращён."""

    is_working: bool
    shortened_minutes: int = 0

    def __post_init__(self) -> None:
        if self.shortened_minutes < 0:
            raise ValueError("shortened_minutes: ожидается число ≥ 0")


class ProductionCalendar(Protocol):
    """Источник производственного календаря (адаптер к ASU-S-CATALOG — WP8)."""

    def day(self, value: date) -> CalendarDay | None:
        """Вернуть день календаря или ``None``, если дата календарю неизвестна."""
        ...


def _check_hours(day_start: time, day_end: time) -> None:
    if day_start.tzinfo is not None or day_end.tzinfo is not None:
        raise ValueError("day_start, day_end: время без часового пояса, пояс задаёт timezone")
    if day_end <= day_start:
        raise ValueError("day_end: конец рабочего дня должен быть позже начала")


@dataclass(frozen=True, slots=True)
class HoursChange:
    """Рабочие часы, действующие с даты ``effective_from`` (весь день, в поясе службы)."""

    effective_from: date
    day_start: time
    day_end: time

    def __post_init__(self) -> None:
        _check_hours(self.day_start, self.day_end)


@dataclass(frozen=True, slots=True)
class WorkSchedule:
    """Рабочие часы службы: часовой пояс, начало и конец обычного рабочего дня.

    ``changes`` — изменения часов по возрастанию даты (#139). День считается по часам
    последнего изменения не позже этого дня, а до первого изменения — по ``day_start`` и
    ``day_end``. Так сроки и метрики за прошлые дни не пересчитываются по новым часам
    (решения Архитектора 20.12.2026); точность — календарный день (ADR-0009).
    """

    timezone: ZoneInfo
    day_start: time
    day_end: time
    changes: tuple[HoursChange, ...] = ()

    def __post_init__(self) -> None:
        _check_hours(self.day_start, self.day_end)
        dates = [change.effective_from for change in self.changes]
        if dates != sorted(dates):
            raise ValueError("changes: изменения часов должны идти по возрастанию даты")

    def hours_on(self, day: date) -> tuple[time, time]:
        """Начало и конец обычного рабочего дня ``day`` с учётом истории изменений."""
        hours = (self.day_start, self.day_end)
        for change in self.changes:
            if change.effective_from > day:
                break
            hours = (change.day_start, change.day_end)
        return hours


@dataclass(frozen=True, slots=True)
class WorkingMinutes:
    """Норматив в минутах рабочего времени."""

    minutes: int

    def __post_init__(self) -> None:
        _check_positive(self.minutes, "minutes")


@dataclass(frozen=True, slots=True)
class WorkingDays:
    """Норматив «тот же час через N рабочих дней»."""

    days: int

    def __post_init__(self) -> None:
        _check_positive(self.days, "days")


type Norm = WorkingMinutes | WorkingDays


def _check_positive(value: int, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name}: ожидается целое число > 0")


def _check_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name}: ожидается дата со временем и часовым поясом")


@dataclass(frozen=True, slots=True)
class _Window:
    start: datetime
    end: datetime


class _Clock:
    """Рабочие окна по дням для пары «график + календарь»."""

    def __init__(self, schedule: WorkSchedule, calendar: ProductionCalendar) -> None:
        self._schedule = schedule
        self._calendar = calendar

    def local(self, value: datetime) -> datetime:
        return value.astimezone(self._schedule.timezone)

    def window(self, day: date) -> _Window | None:
        calendar_day = self._calendar.day(day)
        if calendar_day is None:
            raise CalendarGapError(day)
        if not calendar_day.is_working:
            return None
        tz = self._schedule.timezone
        day_start, day_end = self._schedule.hours_on(day)
        start = datetime.combine(day, day_start, tz)
        end = datetime.combine(day, day_end, tz) - timedelta(minutes=calendar_day.shortened_minutes)
        return _Window(start, end) if end > start else None

    def windows_from(self, day: date) -> Iterator[_Window]:
        """Рабочие окна, начиная с ``day``; бросает ValueError, если их долго нет."""
        idle_days = 0
        while True:
            window = self.window(day)
            if window is None:
                idle_days += 1
                if idle_days > MAX_DAYS_WITHOUT_WORK:
                    raise ValueError("в календаре нет рабочих дней больше года подряд")
            else:
                idle_days = 0
                yield window
            day += timedelta(days=1)

    def next_work_moment(self, value: datetime) -> tuple[datetime, _Window]:
        """Ближайший рабочий момент не раньше ``value`` и его рабочее окно."""
        local = self.local(value)
        for window in self.windows_from(local.date()):
            if local < window.end:
                return max(local, window.start), window
        raise AssertionError("unreachable")  # pragma: no cover


def deadline(
    start: datetime, norm: Norm, schedule: WorkSchedule, calendar: ProductionCalendar
) -> datetime:
    """Момент, когда норматив ``norm``, отсчитанный от ``start``, истекает.

    Результат — в часовом поясе графика. ``start`` должен быть с часовым поясом.
    """
    _check_aware(start, "start")
    clock = _Clock(schedule, calendar)
    if isinstance(norm, WorkingMinutes):
        return _minutes_deadline(clock, start, norm.minutes)
    return _days_deadline(clock, start, norm.days)


def _minutes_deadline(clock: _Clock, start: datetime, minutes: int) -> datetime:
    moment, first = clock.next_work_moment(start)
    remaining = timedelta(minutes=minutes)
    for window in clock.windows_from(first.start.date()):
        moment = max(moment, window.start)
        available = window.end - moment
        if remaining <= available:
            return moment + remaining
        remaining -= available
    raise AssertionError("unreachable")  # pragma: no cover


def _days_deadline(clock: _Clock, start: datetime, days: int) -> datetime:
    anchor, first = clock.next_work_moment(start)
    windows = clock.windows_from(first.start.date() + timedelta(days=1))
    target = first
    for _ in range(days):
        target = next(windows)
    same_hour = datetime.combine(target.start.date(), anchor.timetz())
    return min(max(same_hour, target.start), target.end)


def next_working_moment(
    value: datetime, schedule: WorkSchedule, calendar: ProductionCalendar
) -> datetime:
    """Ближайший момент рабочего времени не раньше ``value`` (в поясе графика)."""
    _check_aware(value, "value")
    return _Clock(schedule, calendar).next_work_moment(value)[0]


def is_working_moment(
    value: datetime, schedule: WorkSchedule, calendar: ProductionCalendar
) -> bool:
    """Идёт ли рабочее время службы в момент ``value`` (конец рабочего окна — уже нерабочее)."""
    _check_aware(value, "value")
    clock = _Clock(schedule, calendar)
    local = clock.local(value)
    window = clock.window(local.date())
    return window is not None and window.start <= local < window.end


def current_window_end(
    value: datetime, schedule: WorkSchedule, calendar: ProductionCalendar
) -> datetime | None:
    """Конец рабочего окна, в котором лежит ``value``; ``None`` — сейчас нерабочее время."""
    _check_aware(value, "value")
    clock = _Clock(schedule, calendar)
    local = clock.local(value)
    window = clock.window(local.date())
    if window is not None and window.start <= local < window.end:
        return window.end
    return None


def elapsed_working_minutes(
    start: datetime, end: datetime, schedule: WorkSchedule, calendar: ProductionCalendar
) -> int:
    """Сколько целых минут рабочего времени прошло между ``start`` и ``end`` (0, если end ≤ start)."""
    _check_aware(start, "start")
    _check_aware(end, "end")
    if end <= start:
        return 0
    clock = _Clock(schedule, calendar)
    local_start, local_end = clock.local(start), clock.local(end)
    total = timedelta()
    day = local_start.date()
    while day <= local_end.date():
        window = clock.window(day)
        if window is not None:
            overlap = min(window.end, local_end) - max(window.start, local_start)
            total += max(overlap, timedelta())
        day += timedelta(days=1)
    return int(total.total_seconds() // 60)
