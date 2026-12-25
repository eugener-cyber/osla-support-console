"""Администрирование сотрудников консоли: заведение, правка, роль, блокировка (ADR-0002, #124).

Все операции идут в транзакции под общей блокировкой сотрудников (``STAFF_LOCK``). Под ней
автор перечитывается из БД, а проверки «последний администратор» и «логин уже занят» видят
результат предыдущей операции: два администратора не заблокируют друг друга одновременно и
не заведут одного человека дважды. Смена роли сначала берёт блокировку распределения заявок
(``ASSIGNMENT_LOCK``): порядок замков всегда «распределение → сотрудники».

Журнал пишет сама модель (``JournaledModel``): ``staff_changed`` с именами полей, без значений.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import connection, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from support.applications import ASSIGNMENT_LOCK, lock_open_tickets, move_tickets
from support.audit import acting_as
from support.deals import OWNER_ROLES, open_deals_of
from support.models import (
    Application,
    ClientCompany,
    CompanyAssignment,
    Escalation,
    StaffMember,
    Substitution,
)
from support.services.applications import OPEN_STATUSES
from support.services.staff_login import Login
from support.services.visibility import StaffRole

STAFF_LOCK = 0x05A11C48
_EDITABLE = ("full_name", "yandex_login", "role")


class StaffRuleError(ValueError):
    """Действие нарушает правила администрирования; текст — для администратора."""


class NotAdminError(PermissionError):
    """Автор не действующий администратор на момент операции."""


@dataclass(frozen=True)
class StaffChanges:
    """Что меняется в сотруднике; ``None`` — поле не меняется."""

    full_name: str | None = None
    yandex_login: str | None = None
    role: str | None = None


def _advisory(key: int) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key])


def lock_staff() -> None:
    """Транзакционная блокировка всех операций над сотрудниками."""
    _advisory(STAFF_LOCK)


def lock_assignment_and_staff() -> None:
    """Оба общих замка в порядке «распределение → сотрудники» (#285, П5)."""
    _advisory(ASSIGNMENT_LOCK)
    lock_staff()


def _admin(actor: StaffMember) -> StaffMember:
    """Автор, перечитанный под блокировкой: заблокированный после начала запроса не пройдёт."""
    fresh = StaffMember.objects.filter(pk=actor.pk, role=StaffRole.ADMIN, is_blocked=False).first()
    if fresh is None:
        raise NotAdminError("Действие доступно только действующему администратору")
    return fresh


def _name(value: str) -> str:
    name = value.strip()
    if not name:
        raise StaffRuleError("Укажите ФИО")
    return name


def _login(value: str, *, exclude: UUID | None = None) -> str:
    """Логин полным адресом в нижнем регистре; занят — если совпадает имя до «@».

    Имя сравнивается без домена: Яндекс может вернуть логин без домена, и при входе
    консоль не различила бы ``anna@osla.ru`` и ``anna@other.ru`` (ревью плана #124).
    """
    cleaned = value.strip().lower()
    try:
        login = Login.parse(cleaned)
    except ValueError:
        raise StaffRuleError("Логин — адрес в домене организации: имя@домен") from None
    if login.domain is None or "@" in login.domain or " " in cleaned:
        raise StaffRuleError("Логин — адрес в домене организации: имя@домен")
    taken = StaffMember.objects.filter(
        Q(yandex_login__iexact=login.name) | Q(yandex_login__istartswith=f"{login.name}@")
    )
    if exclude is not None:
        taken = taken.exclude(pk=exclude)
    if taken.exists():
        raise StaffRuleError("Сотрудник с таким логином уже есть")
    return cleaned


def _role(value: str) -> StaffRole:
    try:
        return StaffRole(value)
    except ValueError:
        raise StaffRuleError("Неизвестная роль") from None


def _last_admin(staff: StaffMember) -> bool:
    if staff.role != StaffRole.ADMIN or staff.is_blocked:
        return False
    others = StaffMember.objects.filter(role=StaffRole.ADMIN, is_blocked=False).exclude(pk=staff.pk)
    return not others.exists()


def _live(now: datetime) -> Q:
    return Q(ends_at__isnull=True) | Q(ends_at__gt=now)


def lock_companies(staff: StaffMember, now: datetime) -> set[UUID]:
    """Взять строки компаний действующих и запланированных закреплений сотрудника; вернуть
    удалённые в Core.

    Сверка с Core пишет строку компании, поэтому под этим замком она не восстановит компанию
    между проверкой блокеров и освобождением (ревью плана #135). Вызывать под ``STAFF_LOCK``.
    """
    assigned = CompanyAssignment.objects.filter(operator=staff).filter(_live(now))
    rows = (
        ClientCompany.objects.select_for_update(no_key=True)
        .filter(pk__in=assigned.values("company_id"))
        .order_by("pk")
        .values_list("pk", "removed_at")
    )
    return {pk for pk, removed_at in rows if removed_at is not None}


def role_blockers(
    staff: StaffMember, now: datetime, removed: Collection[UUID], new_role: str | None = None
) -> list[str]:
    """Что мешает сменить роль: действующие или запланированные клиенты сотрудника.

    Решение Архитектора 20.12.2026: сначала руководитель передаёт компании, заявки и
    замещения, потом администратор меняет роль. В тексте только виды и число, без компаний.
    Начавшееся закрепление удалённой в Core компании (``removed``) не мешает: смена роли его
    закрывает (#135). Открытые сделки не мешают переходу между менеджером продаж и
    руководителем: оба могут быть ответственными (#193).
    """
    keeps_deals = staff.role in OWNER_ROLES and new_role in OWNER_ROLES
    found: dict[str, QuerySet[Any]] = {
        "закрепления компаний": CompanyAssignment.objects.filter(operator=staff)
        .filter(_live(now))
        .exclude(company_id__in=removed, starts_at__lte=now),
        "замещения": Substitution.objects.live().filter(
            Q(absent=staff) | Q(substitute=staff), ends_at__gt=now
        ),
        "незакрытые эскалации": Escalation.objects.filter(engineer=staff, closed_at__isnull=True),
        "открытые заявки": Application.objects.filter(
            assignee=staff, status__in=[s.value for s in OPEN_STATUSES]
        ),
        "открытые сделки": open_deals_of(staff).none() if keeps_deals else open_deals_of(staff),
    }
    return [f"{kind}: {count}" for kind, rows in found.items() if (count := rows.count())]


def _release_removed(
    staff: StaffMember, now: datetime, removed: Collection[UUID], admin: StaffMember
) -> None:
    """Закрыть закрепления удалённых в Core компаний; их открытые обращения — без исполнителя.

    Решение Архитектора 20.12.2026 (#135): восстановленная в Core компания приходит свободной,
    руководитель видит её в «Закреплениях». Вызывать под ``acting_as`` автора смены роли.
    """
    released = list(
        CompanyAssignment.objects.select_for_update()
        .filter(operator=staff, company_id__in=removed, starts_at__lte=now)
        .filter(_live(now))
        .order_by("company_id")
    )
    tickets = lock_open_tickets(a.company_id for a in released)
    for assignment in released:
        assignment.ends_at = now
        assignment.save()
    move_tickets(tickets, staff, None, admin, reason="role_change")


def new_staff(full_name: str, yandex_login: str, role: str) -> StaffMember:
    """Несохранённый сотрудник по правилам консоли; вызывать под ``lock_staff``."""
    return StaffMember(
        full_name=_name(full_name), yandex_login=_login(yandex_login), role=_role(role)
    )


def create_staff(actor: StaffMember, full_name: str, yandex_login: str, role: str) -> StaffMember:
    """Завести сотрудника; вход привяжется к uid Яндекса при первом входе."""
    with transaction.atomic():
        lock_staff()
        admin = _admin(actor)
        staff = new_staff(full_name, yandex_login, role)
        with acting_as(admin):
            staff.save()
    return staff


def update_staff(actor: StaffMember, staff_id: UUID, changes: StaffChanges) -> StaffMember:
    """Изменить ФИО, логин (только до первого входа) или роль (если нет клиентов)."""
    with transaction.atomic():
        if changes.role is not None:
            _advisory(ASSIGNMENT_LOCK)
        lock_staff()
        admin = _admin(actor)
        # Строку цели держим до конца: её пишут ещё сверка с 360 и первый вход (ревью #125).
        staff = StaffMember.objects.select_for_update(no_key=True).get(pk=staff_id)
        before = {name: getattr(staff, name) for name in _EDITABLE}
        if changes.full_name is not None:
            staff.full_name = _name(changes.full_name)
        if changes.yandex_login is not None:
            login = _login(changes.yandex_login, exclude=staff.pk)
            if login != staff.yandex_login and staff.yandex_uid is not None:
                raise StaffRuleError(
                    "Логин меняется только до первого входа: дальше сотрудник узнаётся по "
                    "аккаунту Яндекса"
                )
            staff.yandex_login = login
        released: set[UUID] = set()
        now = timezone.now()
        if changes.role is not None:
            role = _role(changes.role)
            if role != staff.role:
                released = lock_companies(staff, now)
                _check_role_change(admin, staff, now, released, role)
            staff.role = role
        changed = [name for name in _EDITABLE if getattr(staff, name) != before[name]]
        if changed:
            with acting_as(admin):
                _release_removed(staff, now, released, admin)
                staff.save(update_fields=changed)
    return staff


def _check_role_change(
    admin: StaffMember,
    staff: StaffMember,
    now: datetime,
    removed: Collection[UUID],
    new_role: str,
) -> None:
    if staff.pk == admin.pk:
        raise StaffRuleError("Свою роль сменить нельзя")
    if _last_admin(staff):
        raise StaffRuleError("Это последний действующий администратор")
    # Консоль закрепляет только с текущего момента, так что это данные не из консоли: руководитель
    # такое закрепление не передаст (ревью плана #135).
    if CompanyAssignment.objects.filter(
        operator=staff, company_id__in=removed, starts_at__gt=now
    ).exists():
        raise StaffRuleError(
            "У сотрудника запланировано закрепление компании, удалённой в Core: смена роли "
            "невозможна, обратитесь к разработчикам"
        )
    blockers = role_blockers(staff, now, removed, new_role)
    if blockers:
        raise StaffRuleError(
            "Сначала руководитель передаёт клиентов сотрудника: " + ", ".join(blockers)
        )


def set_blocked(actor: StaffMember, staff_id: UUID, *, blocked: bool) -> StaffMember:
    """Заблокировать или разблокировать; повтор ничего не меняет и в журнал не пишется."""
    with transaction.atomic():
        lock_staff()
        admin = _admin(actor)
        staff = StaffMember.objects.select_for_update(no_key=True).get(pk=staff_id)
        if staff.is_blocked == blocked:
            return staff
        if blocked and staff.pk == admin.pk:
            raise StaffRuleError("Себя заблокировать нельзя")
        if blocked and _last_admin(staff):
            raise StaffRuleError("Это последний действующий администратор")
        staff.is_blocked = blocked
        staff.blocked_at = timezone.now() if blocked else None
        with acting_as(admin):
            staff.save(update_fields=["is_blocked", "blocked_at"])
    return staff
