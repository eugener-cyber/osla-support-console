"""Инциденты SEV (#249, ADR-0021): объявление, правка и отмена.

Права по роли проверяет API: объявляют, правят, закрывают и отменяют руководитель и инженер
L3. Привязка обращений — в ``support.tickets`` (``link_incident``, ``unlink_incident``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from support.models import Incident, IncidentUpdate, Problem, StaffMember, Ticket, TicketMessage
from support.problems import section_by_code
from support.services.tickets import (
    INCIDENT_ENDED,
    LINKABLE_STATUSES,
    IncidentStatus,
    TicketRuleError,
    TicketStatus,
    check_incident_transition,
)
from support.tickets import FIXED_REASON, change_status, operator_reply

_TEXT = {"title": "title", "description": "description", "template": "template", "notice": "notice"}


def _problem(problem_id: UUID | None) -> Problem | None:
    if problem_id is None:
        return None
    problem = Problem.objects.filter(id=problem_id).first()
    if problem is None:
        raise TicketRuleError("Такой проблемы нет")
    return problem


def declare_incident(staff: StaffMember, data: dict[str, Any]) -> Incident:
    """Объявить инцидент. ``data`` — ``severity``, ``title``, ``notice`` и необязательные
    ``description``, ``template``, ``section``, ``problem``. Тексты — без данных клиентов."""
    with transaction.atomic():
        incident = Incident(
            severity=data["severity"],
            title=data["title"],
            notice=data["notice"],
            description=data.get("description", ""),
            template=data.get("template", ""),
            section=section_by_code(data.get("section")),
            problem=_problem(data.get("problem")),
            declared_by=staff,
        )
        incident.save()
        return incident


def change_incident(incident_id: UUID, changes: dict[str, Any]) -> Incident:
    """Правка: класс, тексты, раздел, проблема, статус по положительному списку.

    Итоговые статусы правкой не ставятся. Правка без изменений не сохраняется и в журнал не
    пишется; тот же статус — не переход.
    """
    with transaction.atomic():
        incident = Incident.objects.select_for_update().get(id=incident_id)
        if incident.status in INCIDENT_ENDED:
            raise TicketRuleError("Инцидент завершён: правок нет")
        before = _snapshot(incident)
        if "status" in changes and changes["status"] != incident.status:
            check_incident_transition(
                IncidentStatus(incident.status), IncidentStatus(changes["status"])
            )
            incident.status = changes["status"]
        if "severity" in changes:
            incident.severity = changes["severity"]
        for key, field in _TEXT.items():
            if key in changes:
                setattr(incident, field, changes[key])
        if "section" in changes:
            incident.section = section_by_code(changes["section"], incident.section)
        if "problem" in changes:
            incident.problem = _problem(changes["problem"])
        if _snapshot(incident) != before:
            incident.save()
        return incident


def cancel_incident(incident_id: UUID, staff: StaffMember, reason: str) -> Incident:
    """Отменить ошибочный инцидент: клиентам ничего не уходит, плашка исчезает.

    Только если открытых привязанных обращений нет: иначе их статус остался бы «Ждём
    специалиста» без причины. Блокировки — сначала обращения, затем инцидент.
    """
    with transaction.atomic():
        open_linked = (
            Ticket.objects.select_for_update(of=("self",))
            .filter(incident_id=incident_id, status__in=[s.value for s in LINKABLE_STATUSES])
            .order_by("id")
        )
        has_open = bool(list(open_linked))
        incident = Incident.objects.select_for_update().get(id=incident_id)
        if incident.status in INCIDENT_ENDED:
            raise TicketRuleError("Инцидент уже завершён")
        if has_open:
            raise TicketRuleError("Сначала отвяжите открытые обращения")
        incident.status = IncidentStatus.CANCELLED.value
        incident.ended_by = staff
        incident.ended_at = timezone.now()
        incident.save()
        IncidentUpdate.objects.create(
            incident=incident, author=staff, kind=IncidentUpdate.Kind.CANCEL, text=reason
        )
        return incident


@dataclass(frozen=True, slots=True)
class IncidentNotice:
    """Итог рассылки: ответы, ушедшие клиентам, и сколько обращений пропущено."""

    messages: list[TicketMessage]
    skipped: int


def _deliver(
    incident_id: UUID, staff: StaffMember, text: str, kind: IncidentUpdate.Kind
) -> tuple[Incident, IncidentNotice]:
    """Ответ во все открытые привязанные обращения; итог ещё и переводит их в «Решено».

    Блокировки — сначала обращения, затем инцидент, как при привязке и в ``notify_problem``.
    Обращения удалённых компаний и заблокированных или удалённых авторов пропускаются. Это
    обычный ответ оператора: у обращения без первого ответа он засчитывается первым; статус
    хода работ не меняет — привязанное обращение не бывает «Новым». Обращения видны отправителю
    или нет — не важно (ADR-0021): он получает только числа.
    """
    linked = list(
        Ticket.objects.select_for_update(of=("self",))
        .filter(incident_id=incident_id, status__in=[s.value for s in LINKABLE_STATUSES])
        .select_related("company", "author")
        .order_by("id")
    )
    incident = Incident.objects.select_for_update().get(id=incident_id)
    if incident.status in INCIDENT_ENDED:
        raise TicketRuleError("Инцидент завершён: сообщений больше нет")
    if kind == IncidentUpdate.Kind.RESOLUTION and incident.status != IncidentStatus.MONITORING:
        raise TicketRuleError(
            "Закрыть можно после проверки восстановления: статус «Восстановлено, проверяем»"
        )
    messages: list[TicketMessage] = []
    skipped = 0
    for ticket in linked:
        author = ticket.author
        if (
            ticket.company.removed_at is not None
            or author.removed_at is not None
            or author.is_blocked
            or not author.is_active
        ):
            skipped += 1
            continue
        messages.append(operator_reply(ticket.id, staff, text))
        if kind == IncidentUpdate.Kind.RESOLUTION:
            change_status(ticket.id, TicketStatus.RESOLVED, FIXED_REASON, staff)
    IncidentUpdate.objects.create(
        incident=incident, author=staff, kind=kind, text=text, sent=len(messages), skipped=skipped
    )
    return incident, IncidentNotice(messages, skipped)


def post_update(incident_id: UUID, staff: StaffMember, text: str) -> IncidentNotice:
    """Сообщение о ходе работ во все открытые привязанные обращения; статусы не меняются."""
    with transaction.atomic():
        return _deliver(incident_id, staff, text, IncidentUpdate.Kind.UPDATE)[1]


def resolve_incident(incident_id: UUID, staff: StaffMember, text: str) -> IncidentNotice:
    """Закрыть инцидент: итог во все открытые обращения, они — «Решено» («Исправлено»).

    Только из «Восстановлено, проверяем»: восстановление подтверждено отметкой в API.
    """
    with transaction.atomic():
        incident, notice = _deliver(incident_id, staff, text, IncidentUpdate.Kind.RESOLUTION)
        incident.status = IncidentStatus.RESOLVED.value
        incident.ended_by = staff
        incident.ended_at = timezone.now()
        incident.save()
        return notice


def _snapshot(incident: Incident) -> tuple[Any, ...]:
    return (
        incident.status, incident.severity, incident.title, incident.description,
        incident.template, incident.notice, incident.section_id, incident.problem_id,
    )  # fmt: skip
