"""Закрепления компаний и замещения для руководителя (ADR-0002, #128).

Решения Архитектора 20.12.2026: закрепление и передача — только с текущего момента; снять
закрепление нельзя, только передать; при передаче открытые обращения прежнего аккаунт-менеджера
переходят новому; замещения можно назначать на будущие даты.

Все операции — под общей блокировкой сотрудников ``STAFF_LOCK`` (как в ``support.staff_admin``):
роль и блокировка участников проверяются под ней, а смена роли видит закрепления и замещения,
созданные до неё. Порядок блокировок (ADR-0002, полный — ADR-0003):

- передача компании — ``STAFF_LOCK``, затем строка компании и её обращения;
- связь заявки — ``ASSIGNMENT_LOCK``, затем они же;
- смена роли — ``ASSIGNMENT_LOCK``, затем ``STAFF_LOCK``;
- переназначение обращения (``support.reassign``) — они же, затем строка обращения.

Журнал: ``assignment_changed`` и ``substitution_changed`` пишут модели, ``ticket_changed`` —
``move_tickets`` на каждое переданное обращение.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from support.applications import lock_open_tickets, move_tickets
from support.audit import acting_as
from support.models import ClientCompany, CompanyAssignment, StaffMember, Substitution
from support.models.staff import NOT_SUBSTITUTABLE, SUBSTITUTABLE
from support.services.funnel import CLOCK_SKEW
from support.services.visibility import StaffRole
from support.staff_admin import StaffRuleError, lock_staff


class NotLeadError(PermissionError):
    """Автор не действующий руководитель на момент операции."""


@dataclass(frozen=True, slots=True)
class AssignResult:
    assignment: CompanyAssignment
    moved_tickets: int


def _lead(actor: StaffMember) -> StaffMember:
    fresh = StaffMember.objects.filter(pk=actor.pk, role=StaffRole.LEAD, is_blocked=False).first()
    if fresh is None:
        raise NotLeadError("Закрепления и замещения меняет руководитель")
    return fresh


def _manager(staff_id: UUID) -> StaffMember:
    """Действующий аккаунт-менеджер, перечитанный под ``STAFF_LOCK``."""
    member = StaffMember.objects.filter(
        pk=staff_id, role=StaffRole.OPERATOR, is_blocked=False
    ).first()
    if member is None:
        raise StaffRuleError("Нужен действующий аккаунт-менеджер")
    return member


def _substitutable(staff_id: UUID) -> StaffMember:
    """Действующий сотрудник роли из ``SUBSTITUTABLE`` (#285), перечитанный под ``STAFF_LOCK``."""
    member = StaffMember.objects.filter(pk=staff_id, is_blocked=False).first()
    if member is None:
        raise StaffRuleError("Нужен действующий сотрудник")
    if member.role not in SUBSTITUTABLE:
        raise StaffRuleError(NOT_SUBSTITUTABLE)
    return member


def assign_company(actor: StaffMember, company_id: UUID, operator_id: UUID) -> AssignResult:
    """Закрепить свободную компанию или передать её другому аккаунт-менеджеру с ``now``."""
    with transaction.atomic():
        lock_staff()
        lead = _lead(actor)
        operator = _manager(operator_id)
        # Удалённая в Core компания не закрепляется: портфель и дашборд её не показывают (ревью #130).
        if (
            not ClientCompany.objects.select_for_update(no_key=True)
            .filter(pk=company_id, removed_at=None)
            .exists()
        ):
            raise StaffRuleError("Компания не найдена")
        now = timezone.now()
        if CompanyAssignment.objects.filter(company_id=company_id, starts_at__gt=now).exists():
            raise StaffRuleError("У компании запланировано закрепление")
        current = (
            CompanyAssignment.objects.select_for_update(of=("self",))
            .filter(company_id=company_id, starts_at__lte=now)
            .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
            .select_related("operator")
            .first()
        )
        if current is not None and current.operator_id == operator.pk:
            raise StaffRuleError("Компания уже закреплена за этим аккаунт-менеджером")
        moved = 0
        with acting_as(lead):
            if current is not None:
                open_tickets = lock_open_tickets([company_id])
                current.ends_at = now
                current.save()
                moved = move_tickets(
                    open_tickets, current.operator, operator.pk, lead, reason="transfer"
                )
            assignment = CompanyAssignment(company_id=company_id, operator=operator, starts_at=now)
            assignment.save()
    return AssignResult(assignment, moved)


def _overlapping(start: datetime, end: datetime) -> Q:
    return Q(starts_at__lt=end, ends_at__gt=start)


def create_substitution(
    actor: StaffMember, absent_id: UUID, substitute_id: UUID, starts_at: datetime, ends_at: datetime
) -> Substitution:
    """Назначить замещение; клиенты не должны остаться без присмотра ни в каком порядке действий.

    Замещение не транзитивно (ADR-0002), поэтому в пересекающийся период замещающий не может
    сам отсутствовать, а отсутствующий — замещать кого-то (ревью плана #128). Замещают друг друга
    аккаунт-менеджеры и инженеры, только внутри своей роли (#285).
    """
    with transaction.atomic():
        lock_staff()
        lead = _lead(actor)
        absent = _substitutable(absent_id)
        substitute = _substitutable(substitute_id)
        if absent.role != substitute.role:
            raise StaffRuleError("Замещающий должен быть той же роли")
        now = timezone.now()
        if absent.pk == substitute.pk:
            raise StaffRuleError("Сотрудник не может замещать сам себя")
        if ends_at <= starts_at:
            raise StaffRuleError("Конец замещения должен быть позже начала")
        if starts_at < now - CLOCK_SKEW:
            raise StaffRuleError("Замещение не назначается задним числом")
        live = Substitution.objects.live().filter(_overlapping(starts_at, ends_at))
        if live.filter(absent=absent).exists():
            raise StaffRuleError("У сотрудника уже есть замещение на эти даты")
        if live.filter(absent=substitute).exists():
            raise StaffRuleError("Замещающий сам отсутствует в эти даты")
        if live.filter(substitute=absent).exists():
            raise StaffRuleError(
                "Отсутствующий в эти даты сам замещает другого: сначала назначьте замену ему"
            )
        substitution = Substitution(
            absent=absent, substitute=substitute, starts_at=starts_at, ends_at=ends_at
        )
        # Пересечения проверены под STAFF_LOCK; EXCLUDE в БД — страховка от обхода сервиса.
        with acting_as(lead):
            substitution.save()
    return substitution


def end_substitution(actor: StaffMember, substitution_id: UUID) -> Substitution:
    """Завершить идущее замещение сейчас или отменить ещё не начавшееся."""
    with transaction.atomic():
        lock_staff()
        lead = _lead(actor)
        substitution = Substitution.objects.select_for_update().get(pk=substitution_id)
        now = timezone.now()
        if substitution.cancelled_at is not None or substitution.ends_at <= now:
            raise StaffRuleError("Замещение уже закончилось или отменено")
        # Начинается ровно сейчас или позже — отмена: конец, равный началу, запрещён (ревью плана).
        if substitution.starts_at >= now:
            substitution.cancelled_at = now
            fields = ["cancelled_at"]
        else:
            substitution.ends_at = now
            fields = ["ends_at"]
        with acting_as(lead):
            substitution.save(update_fields=fields)
    return substitution
