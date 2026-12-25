"""Какие компании сотрудник консоли видит в данный момент (ТЗ «Кто работает в консоли»).

- Оператор (L2) — компании, закреплённые за ним, и компании тех, кого он сейчас замещает.
  Замещение не транзитивно: замещающий замещающего компаний не получает.
- Технический специалист (L3) — компании своих эскалаций, пока эскалация открыта и срок не вышел,
  и компании незакрытых обращений, где он исполнитель (#285, ADR-0025). Аккаунт-менеджеру
  обращение компанию не открывает: иначе видимость пережила бы конец замещения.
- Руководитель — все компании. Это единственная роль с «всеми» (ADR-0002).
- Коммерческий специалист компаний не видит: только свои незакрытые обращения (``own_tickets``)
  и краткую карточку их компаний в самом обращении (#285, ADR-0025).
- Администратор и аудитор ИБ данных компаний не видят.
- Заблокированный сотрудник не видит ничего, какой бы ни была роль.

Периоды полуоткрытые: начало входит, конец нет. Время — только с часовым поясом.
Функция не проверяет согласованность записей (роль у закрепления, пересечения периодов):
это делают ограничения моделей. Записи о других сотрудниках просто не влияют на результат.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final, final
from uuid import UUID

from support.services.tickets import FINAL_STATUSES, TicketStatus


class StaffRole(StrEnum):
    """Роли сотрудников консоли."""

    OPERATOR = "operator"
    ENGINEER = "engineer"
    LEAD = "lead"
    ADMIN = "admin"
    AUDITOR = "auditor"
    SALES = "sales"  # Менеджер продаж: только сделки CRM (#193, ADR-0018)
    COMMERCIAL = "commercial"  # Коммерческий специалист: только свои обращения (#285)


@final
class AllCompanies:
    """Маркер «все компании». Отдельный тип, чтобы пустая область не читалась как «все»."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "ALL_COMPANIES"


ALL_COMPANIES: Final = AllCompanies()

type Scope = AllCompanies | frozenset[UUID]

NOTHING: Final[frozenset[UUID]] = frozenset()


@dataclass(frozen=True, slots=True)
class Staff:
    id: UUID
    role: StaffRole
    is_blocked: bool


@dataclass(frozen=True, slots=True)
class Assignment:
    """Закрепление компании за оператором; ``ends_at=None`` — бессрочно."""

    company_id: UUID
    operator_id: UUID
    starts_at: datetime
    ends_at: datetime | None


@dataclass(frozen=True, slots=True)
class Substitution:
    """Замещение отсутствующего оператора на период."""

    absent_id: UUID
    substitute_id: UUID
    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True, slots=True)
class Escalation:
    """Эскалация компании на L3 со сроком; ``closed_at`` — когда закрыта."""

    company_id: UUID
    engineer_id: UUID
    opened_at: datetime
    due_at: datetime
    closed_at: datetime | None


@dataclass(frozen=True, slots=True)
class OpenTicket:
    """Обращение, где сотрудник — исполнитель; ``status`` — код статуса обращения."""

    id: UUID
    company_id: UUID
    assignee_id: UUID
    number: int
    status: TicketStatus


@dataclass(frozen=True, slots=True)
class Access:
    """Область видимости и компании, видимые только по обращениям, с номерами этих обращений."""

    scope: Scope
    by_tickets: Mapping[UUID, tuple[int, ...]]


def _check_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name}: ожидается время с часовым поясом")


def _active(starts_at: datetime, ends_at: datetime | None, now: datetime) -> bool:
    _check_aware(starts_at, "starts_at")
    if ends_at is not None:
        _check_aware(ends_at, "ends_at")
    return starts_at <= now and (ends_at is None or now < ends_at)


def _operator_companies(
    operator_id: UUID,
    now: datetime,
    assignments: Iterable[Assignment],
    substitutions: Iterable[Substitution],
) -> frozenset[UUID]:
    covered = {operator_id} | {
        s.absent_id
        for s in substitutions
        if s.substitute_id == operator_id and _active(s.starts_at, s.ends_at, now)
    }
    return frozenset(
        a.company_id
        for a in assignments
        if a.operator_id in covered and _active(a.starts_at, a.ends_at, now)
    )


def _engineer_companies(
    engineer_id: UUID, now: datetime, escalations: Iterable[Escalation]
) -> frozenset[UUID]:
    return frozenset(
        e.company_id
        for e in escalations
        if e.engineer_id == engineer_id
        and _active(e.opened_at, e.due_at, now)
        and _not_closed(e.closed_at, now)
    )


def _not_closed(closed_at: datetime | None, now: datetime) -> bool:
    if closed_at is None:
        return True
    _check_aware(closed_at, "closed_at")
    return now < closed_at


def visible_companies(
    staff: Staff,
    now: datetime,
    assignments: Iterable[Assignment] = (),
    substitutions: Iterable[Substitution] = (),
    escalations: Iterable[Escalation] = (),
) -> Scope:
    """Область видимости сотрудника на момент ``now``."""
    return visible_access(staff, now, assignments, substitutions, escalations).scope


def visible_access(
    staff: Staff,
    now: datetime,
    assignments: Iterable[Assignment] = (),
    substitutions: Iterable[Substitution] = (),
    escalations: Iterable[Escalation] = (),
    open_tickets: Iterable[OpenTicket] = (),
) -> Access:
    """Область видимости и основание «по обращению» для журнала (#285)."""
    base = _base_scope(staff, now, assignments, substitutions, escalations)
    if staff.is_blocked or staff.role is not StaffRole.ENGINEER or not isinstance(base, frozenset):
        return Access(base, {})
    numbers: dict[UUID, list[int]] = {}
    for t in open_tickets:
        if t.assignee_id == staff.id and t.status not in FINAL_STATUSES:
            numbers.setdefault(t.company_id, []).append(t.number)
    only = {c: tuple(sorted(n)) for c, n in numbers.items() if c not in base}
    return Access(base | frozenset(numbers), only)


def own_tickets(staff: Staff, open_tickets: Iterable[OpenTicket]) -> frozenset[UUID]:
    """Обращения, видимые сверх области компаний (#285): незаблокированному коммерческому
    специалисту — свои незакрытые. Остальным и заблокированному — пусто: «дополнительно ничего»."""
    if staff.is_blocked or staff.role is not StaffRole.COMMERCIAL:
        return frozenset()
    return frozenset(
        t.id for t in open_tickets if t.assignee_id == staff.id and t.status not in FINAL_STATUSES
    )


def _base_scope(
    staff: Staff,
    now: datetime,
    assignments: Iterable[Assignment],
    substitutions: Iterable[Substitution],
    escalations: Iterable[Escalation],
) -> Scope:
    _check_aware(now, "now")
    if staff.is_blocked:
        return NOTHING
    match staff.role:
        case StaffRole.LEAD:
            return ALL_COMPANIES
        case StaffRole.OPERATOR:
            return _operator_companies(staff.id, now, assignments, substitutions)
        case StaffRole.ENGINEER:
            return _engineer_companies(staff.id, now, escalations)
    # Администратор, аудитор, менеджер продаж (#193) и любая роль, добавленная позже без
    # правила, — без доступа к компаниям.
    return NOTHING


def can_see(scope: Scope, company_id: UUID) -> bool:
    """Видна ли компания в этой области."""
    return scope is ALL_COMPANIES or (isinstance(scope, frozenset) and company_id in scope)
