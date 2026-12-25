"""Правила заявки на подключение (ADR-0015): ИНН, статусы, выбор ответственного.

Чистые функции без БД: операции над моделями — в ``support.applications``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from support.services.business_time import WorkingMinutes

FIRST_CONTACT_NORM = WorkingMinutes(120)
"""Срок первого контакта — 2 рабочих часа от поступления (ADR-0015)."""


class ApplicationStatus(StrEnum):
    NEW = "new"
    IN_WORK = "in_work"
    LINKED = "linked"
    REJECTED = "rejected"
    DUPLICATE = "duplicate"
    SPAM = "spam"


class ApplicationSource(StrEnum):
    SITE = "site"
    PHONE = "phone"
    EMAIL = "email"
    OTHER = "other"


class RejectReason(StrEnum):
    NOT_TARGET = "not_target"
    CHANGED_MIND = "changed_mind"
    NO_ANSWER = "no_answer"


OPEN_STATUSES = frozenset({ApplicationStatus.NEW, ApplicationStatus.IN_WORK})
CLOSING_STATUSES = frozenset(
    {ApplicationStatus.REJECTED, ApplicationStatus.DUPLICATE, ApplicationStatus.SPAM}
)
_TRANSITIONS = {
    ApplicationStatus.NEW: frozenset({ApplicationStatus.IN_WORK, ApplicationStatus.LINKED})
    | CLOSING_STATUSES,
    ApplicationStatus.IN_WORK: frozenset({ApplicationStatus.LINKED}) | CLOSING_STATUSES,
}


class ApplicationRuleError(ValueError):
    """Действие с заявкой нарушает правила; текст — для сотрудника, без персональных данных."""


def check_transition(current: ApplicationStatus, target: ApplicationStatus) -> None:
    """Проверить переход статуса; из закрытой или связанной заявки переходов нет."""
    if target not in _TRANSITIONS.get(current, frozenset()):
        check_open(current)
        raise ApplicationRuleError("Такой переход статуса недопустим")


def check_open(current: ApplicationStatus) -> None:
    """Контакт и переназначение — только по открытой заявке."""
    if current not in OPEN_STATUSES:
        raise ApplicationRuleError("Заявка уже закрыта")


_INN10 = (2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN11 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN12 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)


def _check_digit(digits: Sequence[int], weights: Sequence[int]) -> int:
    return sum(d * w for d, w in zip(digits, weights, strict=False)) % 11 % 10


def valid_inn(value: str) -> bool:
    """ИНН юрлица (10 цифр) или ИП и физлица (12 цифр) с верными контрольными цифрами."""
    if not value.isascii() or not value.isdigit() or len(value) not in (10, 12):
        return False
    d = [int(c) for c in value]
    if len(d) == 10:
        return _check_digit(d, _INN10) == d[9]
    return _check_digit(d, _INN11) == d[10] and _check_digit(d, _INN12) == d[11]


def normalize_inn(value: str | None) -> str | None:
    """ИНН к одному виду для сравнения: без пробелов; неверный или пустой — ``None``.

    ИНН из копии Core формат не проверяет (ревью плана #105), поэтому сравниваем только
    нормализованные значения.
    """
    if value is None:
        return None
    compact = "".join(value.split())
    return compact if valid_inn(compact) else None


@dataclass(frozen=True, slots=True)
class Candidate:
    """Сотрудник, который сейчас может получить заявку или обращение (#285)."""

    id: UUID
    load: int
    last_assigned_at: datetime | None


def pick_assignee(candidates: Sequence[Candidate]) -> UUID | None:
    """Меньшая нагрузка; при равенстве — кто дольше не получал заявок или обращений (никогда —
    первым); затем id.

    ``None`` — кандидатов нет: заявка или обращение ждёт у руководителя.
    """
    if not candidates:
        return None
    best = min(
        candidates,
        key=lambda c: (
            c.load,
            c.last_assigned_at is not None,
            c.last_assigned_at.timestamp() if c.last_assigned_at else 0.0,
            str(c.id),
        ),
    )
    return best.id
