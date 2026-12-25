"""Правила обращения: статусы, тип и норматив, причина закрытия, оценка, порядок очереди (WP8).

Чистые функции без ORM (решение О5). Решения Архитектора 16.12.2026: пять статусов, пять типов
с нормативами первого ответа, шесть причин закрытия.

Переходы статусов:

- оператор: из «Новое» — в любой другой; из «В работе» и «Ждёт пользователя» — в любой, кроме
  «Новое» и текущего; из «Решено» — только в «Закрыто»;
- ответ оператора: «Новое» → «В работе», остальные не меняются; в «Закрыто» ответить нельзя;
- ответ пользователя: «Ждёт пользователя» → «В работе»; «Решено» → «В работе» с отметкой
  повторного открытия; «Новое» и «В работе» не меняются; в «Закрыто» ответить нельзя.

В «Решено» и «Закрыто» — только с причиной из :data:`CLOSE_REASONS`. В «Новое» не возвращается
ничто. «Закрыто» — конечный статус: новый вопрос — новое обращение.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final

from support.services.business_time import (
    CalendarGapError,
    Norm,
    ProductionCalendar,
    WorkingDays,
    WorkingMinutes,
    WorkSchedule,
    deadline,
    elapsed_working_minutes,
)


class TicketStatus(StrEnum):
    """Статус обращения."""

    NEW = "new"
    IN_PROGRESS = "in_progress"
    WAITING_USER = "waiting_user"
    WAITING_STAFF = "waiting_staff"  # ждём смежного специалиста: L3 или исправления (#225)
    RESOLVED = "resolved"
    CLOSED = "closed"


# Клиент не видит внутренний маршрут (#225): «ждём специалиста» для него — «в работе».
CLIENT_STATUSES: Final = ("new", "in_progress", "waiting_user", "resolved", "closed")
WAITING_NOTE_MAX: Final = 300
TRANSFER_NOTE_MAX: Final = 300
ASSIGNEE_NOTE_MAX: Final = 300


def client_status(status: str) -> str:
    """Статус для пользователя: служебное ожидание специалиста показывается как «в работе»."""
    return TicketStatus.IN_PROGRESS.value if status == TicketStatus.WAITING_STAFF else status


class TicketType(StrEnum):
    """Тип обращения."""

    BLOCKING = "blocking"
    TECHNICAL = "technical"
    CONSULTATION = "consultation"
    COMMERCIAL = "commercial"
    PROPOSAL = "proposal"


FIRST_RESPONSE_NORMS: Final[dict[TicketType, Norm]] = {
    TicketType.BLOCKING: WorkingMinutes(60),
    TicketType.TECHNICAL: WorkingMinutes(240),
    TicketType.CONSULTATION: WorkingMinutes(240),
    TicketType.COMMERCIAL: WorkingMinutes(240),
    TicketType.PROPOSAL: WorkingDays(2),
}

DUPLICATE_REASON: Final = "Дубликат"
"""Причина закрытия дубля; объединённый дубль (#277) закрывается только с ней."""

CLOSE_REASONS: Final = (
    "Дана инструкция",
    "Исправлено",
    "Дефект передан в разработку",
    "Не воспроизводится",
    "Пользователь не ответил",
    DUPLICATE_REASON,
)

FINAL_STATUSES: Final = frozenset({TicketStatus.RESOLVED, TicketStatus.CLOSED})

_OPERATOR_TARGETS: Final[dict[TicketStatus, frozenset[TicketStatus]]] = {
    TicketStatus.NEW: frozenset(TicketStatus) - {TicketStatus.NEW},
    TicketStatus.IN_PROGRESS: frozenset(TicketStatus)
    - {TicketStatus.NEW, TicketStatus.IN_PROGRESS},
    TicketStatus.WAITING_USER: frozenset(TicketStatus)
    - {TicketStatus.NEW, TicketStatus.WAITING_USER},
    TicketStatus.WAITING_STAFF: frozenset(
        {TicketStatus.IN_PROGRESS, TicketStatus.RESOLVED, TicketStatus.CLOSED}
    ),
    TicketStatus.RESOLVED: frozenset({TicketStatus.CLOSED}),
    TicketStatus.CLOSED: frozenset(),
}


class TicketRuleError(ValueError):
    """Действие с обращением нарушает правила; текст — для сотрудника или пользователя."""


def is_blocking(ticket_type: TicketType) -> bool:
    """Блокирующее ли обращение: вычисляется из типа, отдельно не хранится."""
    return ticket_type is TicketType.BLOCKING


def check_operator_transition(
    current: TicketStatus, target: TicketStatus, reason: str | None, note: str = ""
) -> None:
    """Проверить, что оператор может перевести обращение из ``current`` в ``target``.

    Причина закрытия — только у «Решено» и «Закрыто»; заметка, кого ждём, — только у
    «Ждём специалиста» и там обязательна (#225). Это разные поля: заметка в причину закрытия
    не попадает.
    """
    if target not in _OPERATOR_TARGETS[current]:
        raise TicketRuleError(f"Нельзя перевести обращение из «{current}» в «{target}»")
    check_status_fields(target, reason, note)


def check_status_fields(target: TicketStatus, reason: str | None, note: str = "") -> None:
    """Причина и заметка подходят к целевому статусу — без проверки текущего.

    Групповая смена статуса (#267) проверяет так форму целиком, до перебора обращений.
    """
    if target in FINAL_STATUSES:
        if reason not in CLOSE_REASONS:
            raise TicketRuleError("Укажите причину закрытия из списка")
    elif reason is not None:
        raise TicketRuleError("Причина указывается только при решении или закрытии")
    if target is TicketStatus.WAITING_STAFF:
        if not note.strip():
            raise TicketRuleError("Укажите, кого или чего ждём")
        if len(note) > WAITING_NOTE_MAX:
            raise TicketRuleError(f"Заметка — не длиннее {WAITING_NOTE_MAX} символов")
    elif note:
        raise TicketRuleError("Заметка указывается только для «Ждём специалиста»")


@dataclass(frozen=True, slots=True)
class UserReplyOutcome:
    """Что делает ответ пользователя со статусом: новый статус и было ли повторное открытие."""

    status: TicketStatus
    reopened: bool


def user_reply_outcome(current: TicketStatus) -> UserReplyOutcome:
    """Статус после ответа пользователя; в закрытое обращение ответить нельзя."""
    match current:
        case TicketStatus.CLOSED:
            raise TicketRuleError("Обращение закрыто: задайте вопрос в новом обращении")
        case TicketStatus.RESOLVED:
            return UserReplyOutcome(TicketStatus.IN_PROGRESS, reopened=True)
        case TicketStatus.WAITING_USER:
            return UserReplyOutcome(TicketStatus.IN_PROGRESS, reopened=False)
        case _:
            return UserReplyOutcome(current, reopened=False)


def operator_reply_status(current: TicketStatus) -> TicketStatus:
    """Статус после ответа оператора: новое берётся в работу; в закрытое ответить нельзя."""
    if current is TicketStatus.CLOSED:
        raise TicketRuleError("Обращение закрыто: напишите пользователю через контакт")
    return TicketStatus.IN_PROGRESS if current is TicketStatus.NEW else current


def check_rating(status: TicketStatus, value: int) -> None:
    """Оценку 1–5 можно поставить только решённому или закрытому обращению."""
    if status not in FINAL_STATUSES:
        raise TicketRuleError("Оценить можно только решённое или закрытое обращение")
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
        raise TicketRuleError("Оценка — целое число от 1 до 5")


def first_response_due(
    ticket_type: TicketType,
    created_at: datetime,
    schedule: WorkSchedule,
    calendar: ProductionCalendar,
) -> datetime | None:
    """Срок первого ответа по типу; ``None``, если календарь не знает нужных дат.

    Без календаря срок не угадывается: обращение создаётся, срок показывается как «не рассчитан».
    """
    try:
        return deadline(created_at, FIRST_RESPONSE_NORMS[ticket_type], schedule, calendar)
    except CalendarGapError:
        return None


def due_after_type_change(
    new_type: TicketType,
    created_at: datetime,
    responded_at: datetime | None,
    current_due: datetime | None,
    due: Callable[[TicketType, datetime], datetime | None],
) -> datetime | None:
    """Срок после смены типа: до первого ответа — заново от создания, после — прежний."""
    if responded_at is not None:
        return current_due
    return due(new_type, created_at)


@dataclass(frozen=True, slots=True)
class NormProgress:
    """Ход норматива первого ответа в рабочих минутах (#265).

    ``left`` — сколько осталось до срока, после срока — отрицательное (просрочка тоже
    в рабочих минутах: ночь и выходные не тикают). ``total`` — рабочих минут от создания
    до срока. ``spent`` — за сколько рабочих минут дан первый ответ. ``None`` — не применимо
    или календарь не знает нужных дат.
    """

    left: int | None
    total: int | None
    spent: int | None


def norm_progress(
    created_at: datetime,
    due_at: datetime | None,
    responded_at: datetime | None,
    now: datetime,
    schedule: WorkSchedule,
    calendar: ProductionCalendar,
) -> NormProgress:
    """Остаток, длина и затраченное время норматива первого ответа (#265).

    Считается по тому же графику и календарю, что и срок. Длина берётся как рабочие минуты
    от создания до срока, а не из нормы: у нормы в рабочих днях нет фиксированного числа
    минут, а срок по #139 не пересчитывается при смене часов.
    """

    def minutes(start: datetime, end: datetime) -> int | None:
        try:
            return elapsed_working_minutes(start, end, schedule, calendar)
        except CalendarGapError:
            return None

    if responded_at is not None:
        return NormProgress(left=None, total=None, spent=minutes(created_at, responded_at))
    if due_at is None:
        return NormProgress(left=None, total=None, spent=None)
    total = minutes(created_at, due_at)
    if now < due_at:
        left = minutes(now, due_at)
    else:
        late = minutes(due_at, now)
        left = None if late is None else -late
    return NormProgress(left=left, total=None if left is None else total, spent=None)


@dataclass(frozen=True, slots=True)
class QueueEntry:
    """Что нужно знать об обращении, чтобы поставить его в очередь."""

    arrived_after_hours: bool
    created_at: datetime
    due_at: datetime | None
    responded_at: datetime | None
    done: bool = False


def queue_key(entry: QueueEntry, now: datetime) -> tuple[int, int, int, int, datetime, datetime]:
    """Ключ сортировки очереди.

    Решённые и закрытые — после открытых (как в интерфейсе на фикстурах). Среди открытых
    сначала ночные без первого ответа, затем просроченные, затем по сроку; срок «не рассчитан» —
    после обращений со сроком; при равенстве — по времени создания.
    """
    waiting = entry.responded_at is None
    night = 0 if entry.arrived_after_hours and waiting else 1
    overdue = 0 if waiting and entry.due_at is not None and entry.due_at <= now else 1
    no_due = 1 if entry.due_at is None else 0
    return (
        int(entry.done),
        night,
        overdue,
        no_due,
        entry.due_at or entry.created_at,
        entry.created_at,
    )


def after_hours_reply(answer_from: datetime | None) -> str:
    """Автоответ на обращение вне рабочего времени (пилот без бота, решение О1)."""
    if answer_from is None:
        return (
            "Мы получили ваше обращение. Сейчас нерабочее время службы поддержки: "
            "ответим в ближайшее рабочее время."
        )
    return (
        "Мы получили ваше обращение. Сейчас нерабочее время службы поддержки: "
        f"ответим {answer_from:%d.%m.%Y} с {answer_from:%H:%M} ({answer_from.tzname()})."
    )


class ProblemStatus(StrEnum):
    """Статус проблемы продукта (#226): дефекта, к которому относятся несколько обращений."""

    OPEN = "open"
    IN_DEVELOPMENT = "in_development"
    FIXED = "fixed"
    CLOSED = "closed"


# Положительный список переходов проблемы; двигает руководитель (#226, ADR-0020).
PROBLEM_TARGETS: Final[dict[ProblemStatus, frozenset[ProblemStatus]]] = {
    ProblemStatus.OPEN: frozenset(
        {ProblemStatus.IN_DEVELOPMENT, ProblemStatus.FIXED, ProblemStatus.CLOSED}
    ),
    ProblemStatus.IN_DEVELOPMENT: frozenset({ProblemStatus.FIXED, ProblemStatus.CLOSED}),
    ProblemStatus.FIXED: frozenset({ProblemStatus.IN_DEVELOPMENT, ProblemStatus.CLOSED}),
    ProblemStatus.CLOSED: frozenset(),
}

# К проблеме привязывают только незавершённые обращения.
LINKABLE_STATUSES: Final = frozenset(TicketStatus) - FINAL_STATUSES


def check_problem_transition(current: ProblemStatus, target: ProblemStatus) -> None:
    """Проверить переход проблемы по положительному списку."""
    if target not in PROBLEM_TARGETS[current]:
        raise TicketRuleError(f"Нельзя перевести проблему из «{current}» в «{target}»")


def problem_note(number: int) -> str:
    """Заметка «кого ждём» при привязке обращения к проблеме."""
    return f"Проблема P-{number}"


class IncidentStatus(StrEnum):
    """Статус инцидента SEV (#249, ADR-0021). ``resolved`` и ``cancelled`` — итоговые."""

    INVESTIGATING = "investigating"
    IDENTIFIED = "identified"
    MONITORING = "monitoring"
    RESOLVED = "resolved"
    CANCELLED = "cancelled"


# Итоговые статусы ставят только «Закрыть» (из ``monitoring``) и «Отменить»; правкой — нет.
INCIDENT_ENDED: Final = frozenset({IncidentStatus.RESOLVED, IncidentStatus.CANCELLED})

# Положительный список переходов правкой; ``monitoring → identified`` — сбой вернулся.
INCIDENT_TARGETS: Final[dict[IncidentStatus, frozenset[IncidentStatus]]] = {
    IncidentStatus.INVESTIGATING: frozenset({IncidentStatus.IDENTIFIED, IncidentStatus.MONITORING}),
    IncidentStatus.IDENTIFIED: frozenset({IncidentStatus.MONITORING}),
    IncidentStatus.MONITORING: frozenset({IncidentStatus.IDENTIFIED}),
    IncidentStatus.RESOLVED: frozenset(),
    IncidentStatus.CANCELLED: frozenset(),
}

# Классы SEV: 1 — массовая недоступность или потеря данных, 4 — локальный некритичный дефект.
SEVERITIES: Final = (1, 2, 3, 4)


def check_incident_transition(current: IncidentStatus, target: IncidentStatus) -> None:
    """Проверить переход инцидента правкой по положительному списку."""
    if target not in INCIDENT_TARGETS[current]:
        raise TicketRuleError(f"Нельзя перевести инцидент из «{current}» в «{target}»")


def incident_note(number: int) -> str:
    """Заметка «кого ждём» при привязке обращения к инциденту."""
    return f"Инцидент INC-{number}"


_LINK_NOTE: Final = re.compile(r"(?:Проблема P|Инцидент INC)-\d+")


def is_link_note(note: str) -> bool:
    """Заметку поставила привязка (``problem_note``, ``incident_note``), а не сотрудник."""
    return _LINK_NOTE.fullmatch(note) is not None
