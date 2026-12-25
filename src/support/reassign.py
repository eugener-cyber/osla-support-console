"""Ручное переназначение обращения руководителем (#285, П5, ADR-0025).

Порядок замков: ``ASSIGNMENT_LOCK`` → ``STAFF_LOCK`` → строки обращений → журнал. Первые два берут
смена роли, передача компании и связь заявки, поэтому сотрудник не потеряет роль или компанию
между проверкой и записью. Брать их надо до любой строки обращения — это делает ``prepare``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final
from uuid import UUID

from django.db.models import Q
from django.utils import timezone

from support.models import CompanyAssignment, StaffMember, Substitution, Ticket, TicketEvent
from support.services.tickets import TicketRuleError, TicketStatus
from support.services.visibility import StaffRole
from support.staff_admin import lock_assignment_and_staff
from support.staffing import NotLeadError
from support.tickets import _event, _locked, _staff_code

ASSIGNABLE: Final = frozenset({StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.COMMERCIAL})
"""Кому можно передать обращение; руководителя среди них нет (ТЗ §3.5)."""


def prepare(actor: StaffMember, assignee_id: UUID) -> tuple[StaffMember, StaffMember]:
    """Взять общие замки и перечитать под ними руководителя и нового исполнителя."""
    lock_assignment_and_staff()
    lead = StaffMember.objects.filter(pk=actor.pk, role=StaffRole.LEAD, is_blocked=False).first()
    if lead is None:
        raise NotLeadError("Исполнителя меняет руководитель")
    member = StaffMember.objects.filter(
        pk=assignee_id, role__in=ASSIGNABLE, is_blocked=False
    ).first()
    if member is None:
        raise TicketRuleError(
            "Нужен действующий аккаунт-менеджер, инженер или коммерческий специалист"
        )
    return lead, member


def managers_of(company_id: UUID, now: datetime) -> frozenset[UUID]:
    """Кто видит компанию как аккаунт-менеджер: закреплённый и его замещающие — то же правило,
    что в ``visible_companies``, но от компании к людям."""
    owners = CompanyAssignment.objects.filter(
        Q(ends_at__gt=now) | Q(ends_at__isnull=True), company_id=company_id, starts_at__lte=now
    ).values_list("operator_id", flat=True)
    substitutes = (
        Substitution.objects.live()
        .filter(absent__in=owners, starts_at__lte=now, ends_at__gt=now)
        .values_list("substitute_id", flat=True)
    )
    return frozenset(owners.union(substitutes))


def refusal(ticket: Ticket, member: StaffMember, managers: frozenset[UUID]) -> str | None:
    """Почему обращение нельзя передать сотруднику; ``None`` — можно. Одно правило для списка и
    для сохранения."""
    if TicketStatus(ticket.status) is TicketStatus.CLOSED:
        return "Обращение закрыто: исполнитель не меняется"
    linked = ticket.problem_id is not None or ticket.incident_id is not None
    if member.role == StaffRole.COMMERCIAL and linked:
        # Коммерческий специалист проблем и инцидентов не видит.
        return "Сначала отвяжите обращение от проблемы или инцидента"
    if member.role == StaffRole.OPERATOR and member.pk not in managers:
        # Аккаунт-менеджеру обращение компанию не открывает (ADR-0002).
        return "Компания за этим сотрудником не закреплена: передайте компанию"
    return None


def candidates(ticket: Ticket) -> list[StaffMember]:
    """Кому можно передать это обращение, по имени."""
    managers = managers_of(ticket.company_id, timezone.now())
    staff = StaffMember.objects.filter(role__in=ASSIGNABLE, is_blocked=False)
    return [m for m in staff.order_by("full_name", "id") if refusal(ticket, m, managers) is None]


def reassign(
    ticket_id: UUID, member: StaffMember, lead: StaffMember, note: str = ""
) -> dict[str, str | None] | None:
    """Передать обращение; вызывать в транзакции после ``prepare``.

    Тип, очередь, статус и срок не меняются. Возвращает исполнителя до и после для журнала,
    ``None`` — обращение уже у этого сотрудника: ни события, ни записи."""
    ticket = _locked(ticket_id)
    reason = refusal(ticket, member, managers_of(ticket.company_id, timezone.now()))
    if reason is not None:
        raise TicketRuleError(reason)
    previous = ticket.assignee_id
    if previous == member.pk:
        return None
    ticket.assignee = member
    ticket.save(update_fields=["assignee", "updated_at"])
    _event(
        ticket, TicketEvent.Kind.ASSIGNEE, _staff_code(previous), _staff_code(member.pk),
        lead, note.strip(),
    )  # fmt: skip
    return {"from": str(previous) if previous else None, "to": str(member.pk)}
