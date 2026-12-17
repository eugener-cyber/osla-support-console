"""Правила входа сотрудника (ADR-0002): срок сессии и сопоставление логина. Чистые функции."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Final

from support.services.business_time import (
    CalendarDay,
    CalendarGapError,
    ProductionCalendar,
    WorkSchedule,
    current_window_end,
)

# Вне рабочего окна сессия живёт не дольше этого и не позже конца суток по поясу службы.
OUTSIDE_HOURS_CAP: Final = timedelta(hours=8)
WEEKEND: Final = (5, 6)


class WeekdayCalendar:
    """Запасной календарь «пн–пт рабочие»: когда производственного календаря нет."""

    def day(self, value: date) -> CalendarDay:
        return CalendarDay(is_working=value.weekday() not in WEEKEND)


class _Fallback:
    """Производственный календарь, а на неизвестных ему датах — будни."""

    def __init__(self, calendar: ProductionCalendar) -> None:
        self._calendar = calendar

    def day(self, value: date) -> CalendarDay:
        return self._calendar.day(value) or WeekdayCalendar().day(value)


def session_expiry(
    now: datetime,
    schedule: WorkSchedule,
    calendar: ProductionCalendar,
    *,
    allow_outside_hours: bool,
) -> datetime | None:
    """До какого момента живёт сессия, начатая в ``now``; ``None`` — вход сейчас запрещён.

    В рабочем окне — до его конца (сокращённый день учитывается). Вне окна — только если
    разрешено переключателем: не дольше ``OUTSIDE_HOURS_CAP`` и не позже полуночи по поясу
    службы. Если календарь не знает дату, день считается по будням (вход не должен ломаться
    из-за пропущенной синхронизации календаря).
    """
    try:
        end = current_window_end(now, schedule, calendar)
    except CalendarGapError:
        end = current_window_end(now, schedule, _Fallback(calendar))
    if end is not None:
        return end
    if not allow_outside_hours:
        return None
    local = now.astimezone(schedule.timezone)
    midnight = datetime.combine(local.date() + timedelta(days=1), time(), schedule.timezone)
    return min(local + OUTSIDE_HOURS_CAP, midnight)


@dataclass(frozen=True, slots=True)
class Login:
    """Логин в нормальной форме: имя без регистра и пробелов, домен — если указан."""

    name: str
    domain: str | None

    @classmethod
    def parse(cls, value: str) -> Login:
        cleaned = value.strip().lower()
        name, at, domain = cleaned.partition("@")
        if not name or (at and not domain):
            raise ValueError(f"логин без имени или домена: {value!r}")
        return cls(name, domain if at else None)

    def matches(self, other: Login) -> bool:
        """Одно имя, а домены совпадают либо у одной из сторон не указаны."""
        return self.name == other.name and (
            self.domain is None or other.domain is None or self.domain == other.domain
        )


def login_matches(stored: str, *candidates: str | None) -> bool:
    """Совпадает ли логин сотрудника консоли с логином или почтой из профиля Яндекса.

    Консоль хранит логин полным адресом в домене организации в нижнем регистре (ADR-0002).
    Пустые и битые кандидаты не совпадают ни с чем.
    """
    own = Login.parse(stored)
    for candidate in candidates:
        try:
            if candidate and own.matches(Login.parse(candidate)):
                return True
        except ValueError:
            continue
    return False
