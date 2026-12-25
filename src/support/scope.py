"""Область видимости сотрудника над БД: загрузка записей и применение к запросам (ADR-0002).

Решение принимает чистая функция ``support.services.visibility.visible_access``; здесь
только выборка нужных записей и фильтрация.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from django.db.models import Model, Q, QuerySet
from django.http import Http404

from support.models import CompanyAssignment, Escalation, StaffMember, Substitution, Ticket
from support.services.audit_chain import JsonValue
from support.services.tickets import FINAL_STATUSES, TicketStatus
from support.services.visibility import (
    ALL_COMPANIES,
    NOTHING,
    Access,
    Assignment,
)
from support.services.visibility import Escalation as EscalationRecord
from support.services.visibility import (
    OpenTicket,
    Scope,
    Staff,
    StaffRole,
)
from support.services.visibility import Substitution as SubstitutionRecord
from support.services.visibility import (
    can_see,
    own_tickets,
    visible_access,
)


def _active(now: datetime, open_end: bool) -> Q:
    ends = Q(ends_at__gt=now) | Q(ends_at__isnull=True) if open_end else Q(ends_at__gt=now)
    return Q(starts_at__lte=now) & ends


def scope_for(staff: object, now: datetime) -> Scope:
    """Область видимости; всё, что не ``StaffMember``, не видит ничего."""
    return access_for(staff, now).scope


def access_for(staff: object, now: datetime) -> Access:
    """Область видимости и основание «по обращению» одной загрузкой (#285): точки просмотра
    берут проверку и запись в журнал из одного результата."""
    if not isinstance(staff, StaffMember):
        return Access(NOTHING, {})
    record = Staff(id=staff.id, role=StaffRole(staff.role), is_blocked=staff.is_blocked)
    substitutions = [
        SubstitutionRecord(s.absent_id, s.substitute_id, s.starts_at, s.ends_at)
        for s in Substitution.objects.live().filter(_active(now, open_end=False), substitute=staff)
    ]
    operators = {staff.id} | {s.absent_id for s in substitutions}
    assignments = [
        Assignment(a.company_id, a.operator_id, a.starts_at, a.ends_at)
        for a in CompanyAssignment.objects.filter(
            _active(now, open_end=True), operator__in=operators
        )
    ]
    escalations = [
        EscalationRecord(e.company_id, e.engineer_id, e.opened_at, e.due_at, e.closed_at)
        for e in Escalation.objects.filter(engineer=staff, opened_at__lte=now, due_at__gt=now)
    ]
    open_tickets = (
        [
            OpenTicket(
                id=pk,
                company_id=company_id,
                assignee_id=staff.id,
                number=number,
                status=TicketStatus(status),
            )  # fmt: skip
            for pk, company_id, number, status in Ticket.objects.filter(assignee=staff)
            .exclude(status__in=FINAL_STATUSES)
            .values_list("pk", "company_id", "number", "status")
        ]
        if record.role is StaffRole.ENGINEER and not record.is_blocked
        else []
    )
    return visible_access(record, now, assignments, substitutions, escalations, open_tickets)


def ticket_ids_for(staff: object) -> frozenset[UUID]:
    """Обращения, видимые сверх области компаний (``own_tickets``, #285). Загрузка из базы —
    только для коммерческого специалиста."""
    if not isinstance(staff, StaffMember) or staff.role != StaffRole.COMMERCIAL:
        return frozenset()
    record = Staff(id=staff.id, role=StaffRole(staff.role), is_blocked=staff.is_blocked)
    rows = (
        Ticket.objects.filter(assignee=staff)
        .exclude(status__in=FINAL_STATUSES)
        .values_list("pk", "company_id", "number", "status")
    )
    return own_tickets(
        record,
        [
            OpenTicket(id=pk, company_id=c, assignee_id=staff.id, number=n, status=TicketStatus(s))
            for pk, c, n, s in rows
        ],
    )


def substituting_companies(staff: object, now: datetime) -> frozenset[UUID]:
    """Компании, которые сотрудник видит только потому, что сейчас замещает их аккаунт-менеджера
    (#180, отбор «На замещении»). У компании один аккаунт-менеджер, поэтому свои сюда не
    попадают. Те же замещения и закрепления, что в ``scope_for``."""
    # Как в ``application_filter``: замещает только незаблокированный аккаунт-менеджер (#184).
    if not isinstance(staff, StaffMember) or staff.is_blocked or staff.role != StaffRole.OPERATOR:
        return frozenset()
    absent = [
        s.absent_id
        for s in Substitution.objects.live().filter(_active(now, open_end=False), substitute=staff)
    ]
    if not absent:
        return frozenset()
    return frozenset(
        CompanyAssignment.objects.filter(
            _active(now, open_end=True), operator__in=absent
        ).values_list("company_id", flat=True)
    )


def substituted_ids(staff: StaffMember, now: datetime) -> frozenset[UUID]:
    """Кого сотрудник сейчас замещает."""
    return frozenset(
        Substitution.objects.live()
        .filter(_active(now, open_end=False), substitute=staff)
        .values_list("absent_id", flat=True)
    )


def application_filter(staff: object, now: datetime) -> Q | None:
    """Какие заявки видит сотрудник (ADR-0015); ``None`` — никакие.

    Руководитель — все, включая очередь без ответственного. Аккаунт-менеджер — свои и заявки
    тех, кого сейчас замещает. Заблокированный и остальные роли — никакие.
    """
    if not isinstance(staff, StaffMember) or staff.is_blocked:
        return None
    if staff.role == StaffRole.LEAD:
        return Q()
    if staff.role != StaffRole.OPERATOR:
        return None
    return Q(assignee_id__in={staff.id, *substituted_ids(staff, now)})


def filter_by_scope[M: Model](
    queryset: QuerySet[M], scope: Scope, field: str = "company_id"
) -> QuerySet[M]:
    """Оставить только записи видимых компаний."""
    if scope is ALL_COMPANIES:
        return queryset
    if isinstance(scope, frozenset) and scope:
        return queryset.filter(**{f"{field}__in": scope})
    return queryset.none()


def ensure_visible(scope: Scope, company_id: UUID) -> None:
    """404 для чужой компании — так же, как для несуществующей."""
    if not can_see(scope, company_id):
        raise Http404


def visible_basis(staff: object, company_id: UUID, now: datetime) -> dict[str, JsonValue]:
    """404 для чужой компании и детали журнала просмотра: ``byTickets`` — номера обращений,
    если компания видна только по ним (#285). Иначе пусто."""
    access = access_for(staff, now)
    ensure_visible(access.scope, company_id)
    numbers = access.by_tickets.get(company_id)
    return {"byTickets": [*numbers]} if numbers else {}
