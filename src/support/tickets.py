"""Действия с обращением в базе (WP8, план #63).

Каждое действие — одна транзакция: строка обращения блокируется (``select_for_update``), правило
из ``support.services.tickets`` проверяется на заблокированном состоянии, затем пишется итог.
Два одновременных действия не проверят правило на одном и том же устаревшем статусе.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from django.db import connection, transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from support.catalog.calendar import StoredCalendar
from support.models import (
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    Incident,
    Problem,
    ProductSection,
    StaffMember,
    Substitution,
    Ticket,
    TicketEvent,
    TicketMessage,
)
from support.routing_rules import current_routes
from support.services.applications import Candidate, pick_assignee
from support.services.business_time import (
    CalendarGapError,
    ProductionCalendar,
    WorkSchedule,
    is_working_moment,
    next_working_moment,
)
from support.services.routing import QUEUE_ROLES, TicketQueue
from support.services.tickets import (
    DUPLICATE_REASON,
    FINAL_STATUSES,
    INCIDENT_ENDED,
    LINKABLE_STATUSES,
    ProblemStatus,
    TicketRuleError,
    TicketStatus,
    TicketType,
    after_hours_reply,
    check_operator_transition,
    check_rating,
    due_after_type_change,
    first_response_due,
    incident_note,
    operator_reply_status,
    problem_note,
    user_reply_outcome,
)
from support.work_hours import current_schedule

logger = logging.getLogger(__name__)

# Причина закрытия при ответе всем затронутым исправленной проблемой (#226).
FIXED_REASON = "Исправлено"

BULK_LIMIT: Final = 100
"""Сколько обращений можно выбрать для одного группового действия (#267)."""

NOT_FOUND: Final = "Обращение не найдено"
"""Отказ для несуществующего и чужого обращения — одинаковый, без номера (ADR-0003)."""

type DueFor = Callable[[TicketType, datetime], datetime | None]


def due_for(
    schedule: WorkSchedule | None = None, calendar: ProductionCalendar | None = None
) -> DueFor:
    """Срок первого ответа по графику службы и копии производственного календаря."""
    schedule = schedule or current_schedule()
    calendar = calendar or StoredCalendar()
    return lambda ticket_type, created_at: first_response_due(
        ticket_type, created_at, schedule, calendar
    )


def open_ticket(
    *,
    company: ClientCompany,
    author: ClientUser,
    subject: str,
    ticket_type: TicketType,
    text: str,
    context: dict[str, Any],
    schedule: WorkSchedule | None = None,
    calendar: ProductionCalendar | None = None,
) -> Ticket:
    """Создать обращение: первое сообщение автора, срок первого ответа, ночная отметка,
    очередь и исполнитель (``route``) и автоответ вне рабочего времени.

    Нет календаря на нужные даты — обращение всё равно создаётся: срок пустой («не рассчитан»),
    в журнал приложения — номер обращения, без текста и персональных данных.
    """
    schedule = schedule or current_schedule()
    calendar = calendar or StoredCalendar()
    with transaction.atomic():
        ticket = Ticket.objects.create(
            company=company, author=author, subject=subject, type=ticket_type, context=context
        )
        TicketMessage.objects.create(
            ticket=ticket, sender=TicketMessage.Sender.USER, user=author, text=text
        )
        ticket.first_response_due_at = first_response_due(
            ticket_type, ticket.created_at, schedule, calendar
        )
        try:
            ticket.arrived_after_hours = not is_working_moment(
                ticket.created_at, schedule, calendar
            )
        except CalendarGapError:
            ticket.arrived_after_hours = False
        ticket.queue, ticket.assignee = route(ticket_type, company.id, ticket.created_at)
        _event(ticket, TicketEvent.Kind.ASSIGNEE, "", _staff_code(ticket.assignee_id))
        if ticket.arrived_after_hours:
            TicketMessage.objects.create(
                ticket=ticket,
                sender=TicketMessage.Sender.SYSTEM,
                text=after_hours_reply(_answer_from(ticket.created_at, schedule, calendar)),
            )
        if ticket.first_response_due_at is None:
            logger.error(
                "Срок первого ответа не рассчитан: нет производственного календаря "
                "(обращение №%s)",
                ticket.number,
            )
        ticket.save(
            update_fields=[
                "first_response_due_at", "arrived_after_hours", "queue", "assignee", "updated_at"
            ]  # fmt: skip
        )
        return ticket


def _answer_from(
    created_at: datetime, schedule: WorkSchedule, calendar: ProductionCalendar
) -> datetime | None:
    """Когда служба начнёт работать; ``None``, если календарь не знает следующих дней."""
    try:
        return next_working_moment(created_at, schedule, calendar)
    except CalendarGapError:
        return None


def current_assignment(company_id: UUID, now: datetime) -> CompanyAssignment | None:
    """Действующее закрепление компании с аккаунт-менеджером; одно на компанию (ограничение БД)."""
    return (
        CompanyAssignment.objects.filter(company_id=company_id, starts_at__lte=now)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
        .select_related("operator")
        .first()
    )


def assignee_for(company_id: UUID, now: datetime) -> StaffMember | None:
    """Исполнитель нового обращения: закреплённый оператор, а на время его отсутствия —
    замещающий. Нет закрепления или исполнитель заблокирован — без исполнителя: такое
    обращение видит руководитель (фильтр «без исполнителя»)."""
    assignment = current_assignment(company_id, now)
    if assignment is None:
        return None
    operator = assignment.operator
    substitution = (
        Substitution.objects.live()
        .filter(absent=operator, starts_at__lte=now, ends_at__gt=now)
        .select_related("substitute")
        .first()
    )
    chosen = substitution.substitute if substitution else operator
    return None if chosen.is_blocked else chosen


ROUTING_LOCK = 0x05A11C4A
"""Ключ ``pg_advisory_xact_lock`` выбора исполнителя в очереди (#285)."""


def route(
    ticket_type: TicketType, company_id: UUID, now: datetime
) -> tuple[TicketQueue, StaffMember | None]:
    """Очередь и исполнитель нового обращения (#285, ADR-0025).

    ``owner`` — аккаунт-менеджер компании (``assignee_for``). Иначе — сотрудник роли очереди,
    не заблокированный и не отсутствующий, с наименьшей нагрузкой (``pick_assignee``). Нет
    кандидатов — без исполнителя: обращение видит руководитель в «Не назначен». Вызывать
    внутри транзакции.
    """
    queue = current_routes()[ticket_type]
    return queue, _assign(queue, company_id, now)


def _assign(queue: TicketQueue, company_id: UUID, now: datetime) -> StaffMember | None:
    """Выбрать исполнителя для назначения; вызывать внутри транзакции."""
    if queue is not TicketQueue.OWNER:
        with connection.cursor() as cursor:
            # Два обращения подряд не уходят одному по устаревшей нагрузке (ревью #285, N1).
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [ROUTING_LOCK])
    return _candidate(queue, company_id, now)


def _candidate(queue: TicketQueue, company_id: UUID, now: datetime) -> StaffMember | None:
    """Кому очередь отдала бы обращение сейчас; без замка — годится и для предпросмотра."""
    if queue is TicketQueue.OWNER:
        return assignee_for(company_id, now)
    absent = Substitution.objects.live().filter(starts_at__lte=now, ends_at__gt=now)
    unfinished = ~Q(tickets__status__in=[s.value for s in FINAL_STATUSES])
    rows = list(
        StaffMember.objects.filter(role=QUEUE_ROLES[queue], is_blocked=False)
        .exclude(pk__in=absent.values("absent_id"))
        .annotate(load=Count("tickets", filter=unfinished), last=Max("tickets__created_at"))
    )
    chosen = pick_assignee([Candidate(r.pk, r.load, r.last) for r in rows])
    return next((r for r in rows if r.pk == chosen), None)


def _locked(ticket_id: UUID) -> Ticket:
    return Ticket.objects.select_for_update().get(id=ticket_id)


def _event(
    ticket: Ticket,
    kind: TicketEvent.Kind,
    before: str,
    after: str,
    staff: StaffMember | None = None,
    note: str = "",
) -> None:
    """Дописать историю обращения (#224), только если значение действительно сменилось."""
    if before != after:
        TicketEvent.objects.create(
            ticket=ticket, kind=kind, before=before, after=after, staff=staff, note=note
        )


def _staff_code(staff_id: UUID | None) -> str:
    """Сотрудник в истории: 32 знака без дефисов — ровно длина ``before`` и ``after``."""
    return staff_id.hex if staff_id else ""


def _queue_for(ticket: Ticket, new_type: TicketType) -> TicketQueue:
    """Очередь обращения после смены типа (#285, П4) или отказ. Тип прежний — очередь прежняя,
    даже если правила с тех пор сменились."""
    if TicketStatus(ticket.status) is TicketStatus.CLOSED:
        raise TicketRuleError("Обращение закрыто: тип не меняется")
    current = TicketQueue(ticket.queue)
    if new_type == ticket.type:
        return current
    queue = current_routes()[new_type]
    linked = ticket.problem_id is not None or ticket.incident_id is not None
    if queue is TicketQueue.COMMERCIAL and queue is not current and linked:
        # Коммерческий специалист проблем и инцидентов не видит.
        raise TicketRuleError("Сначала отвяжите обращение от проблемы или инцидента")
    return queue


@dataclass(frozen=True, slots=True)
class Transfer:
    """Куда уйдёт обращение при смене типа; ``moves`` — очередь другая."""

    moves: bool
    queue: TicketQueue
    assignee: StaffMember | None


def preview_transfer(ticket: Ticket, new_type: TicketType) -> Transfer:
    """Предпросмотр смены типа: те же отказы, что при сохранении, без записи и замков.

    Исполнитель окончательно выбирается при сохранении: нагрузка могла измениться."""
    queue = _queue_for(ticket, new_type)
    if queue == ticket.queue:
        return Transfer(False, queue, ticket.assignee)
    return Transfer(True, queue, _candidate(queue, ticket.company_id, timezone.now()))


def change_status(
    ticket_id: UUID,
    target: TicketStatus,
    reason: str | None,
    staff: StaffMember | None = None,
    note: str = "",
) -> Ticket:
    """Оператор меняет статус; в «Решено» и «Закрыто» — с причиной, в «Ждём специалиста» —
    с заметкой, кого ждём: она хранится только в истории обращения (#225)."""
    with transaction.atomic():
        ticket = _locked(ticket_id)
        current = TicketStatus(ticket.status)
        check_operator_transition(current, target, reason, note)
        if target in FINAL_STATUSES and current not in FINAL_STATUSES:
            ticket.resolved_at = timezone.now()
        ticket.status = target.value
        ticket.close_reason = reason
        ticket.save(update_fields=["status", "close_reason", "resolved_at", "updated_at"])
        _event(ticket, TicketEvent.Kind.STATUS, current.value, target.value, staff, note.strip())
        return ticket


def change_type(
    ticket_id: UUID,
    new_type: TicketType,
    due_for: DueFor,
    staff: StaffMember | None = None,
    note: str = "",
    expected: TicketQueue | None = None,
) -> Ticket:
    """Сотрудник меняет тип; до первого ответа срок пересчитывается от создания.

    Новый тип другой очереди — перевод (#285, П4): очередь и исполнитель выбираются заново на
    текущий момент, ``note`` обязательна. ``expected`` — очередь, которую сотрудник видел в
    предпросмотре: правила успели смениться — отказ. Очередь прежняя — исполнитель прежний,
    заметка остаётся в событии «Тип».
    """
    note = note.strip()
    with transaction.atomic():
        ticket = _locked(ticket_id)
        queue = _queue_for(ticket, new_type)
        if new_type == ticket.type and note:
            raise TicketRuleError("Обращение уже этого типа")
        if expected is not None and expected is not queue:
            raise TicketRuleError("Правила очередей изменились: проверьте, куда уйдёт обращение")
        moves = queue != ticket.queue
        if moves and not note:
            raise TicketRuleError("Укажите, почему обращение передаётся")
        _event(
            ticket, TicketEvent.Kind.TYPE, ticket.type, new_type.value, staff,
            "" if moves else note,
        )  # fmt: skip
        ticket.type = new_type.value
        ticket.first_response_due_at = due_after_type_change(
            new_type,
            ticket.created_at,
            ticket.first_responded_at,
            ticket.first_response_due_at,
            due_for,
        )
        if moves:
            _transfer(ticket, queue, staff, note)
        ticket.save(
            update_fields=["type", "first_response_due_at", "queue", "assignee", "updated_at"]
        )
        return ticket


def _transfer(ticket: Ticket, queue: TicketQueue, staff: StaffMember | None, note: str) -> None:
    """Сменить очередь и исполнителя заблокированного обращения; сохраняет вызывающий."""
    _event(ticket, TicketEvent.Kind.QUEUE, ticket.queue, queue.value, staff)
    before = _staff_code(ticket.assignee_id)
    ticket.queue, ticket.assignee = queue, _assign(queue, ticket.company_id, timezone.now())
    # Пишется, даже если исполнитель не сменился или его нет с обеих сторон: в нём заметка.
    TicketEvent.objects.create(
        ticket=ticket, kind=TicketEvent.Kind.ASSIGNEE, before=before,
        after=_staff_code(ticket.assignee_id), staff=staff, note=note,
    )  # fmt: skip


def operator_reply(ticket_id: UUID, staff: StaffMember, text: str) -> TicketMessage:
    """Ответ оператора; первый ответ фиксирует время для норматива."""
    with transaction.atomic():
        ticket = _locked(ticket_id)
        before = ticket.status
        ticket.status = operator_reply_status(TicketStatus(before)).value
        _event(ticket, TicketEvent.Kind.STATUS, before, ticket.status, staff)
        message = TicketMessage.objects.create(
            ticket=ticket, sender=TicketMessage.Sender.OPERATOR, staff=staff, text=text
        )
        if ticket.first_responded_at is None:
            ticket.first_responded_at = message.created_at
        ticket.save(update_fields=["status", "first_responded_at", "updated_at"])
        return message


def user_reply(ticket_id: UUID, user: ClientUser, text: str) -> TicketMessage:
    """Ответ автора: снимает ожидание, повторно открывает решённое; в закрытое — отказ.

    В объединённый дубль (#277) — отказ с номером основного: писать нужно туда.
    """
    with transaction.atomic():
        ticket = _locked(ticket_id)
        _check_author(ticket, user)
        _check_not_merged(ticket, "напишите в нём")
        outcome = user_reply_outcome(TicketStatus(ticket.status))
        _event(ticket, TicketEvent.Kind.STATUS, ticket.status, outcome.status.value)
        if outcome.reopened:
            ticket.reopened += 1
            ticket.close_reason = None
            ticket.rating = None
            ticket.resolved_at = None
        ticket.status = outcome.status.value
        ticket.save(
            update_fields=[
                "status",
                "reopened",
                "close_reason",
                "rating",
                "resolved_at",
                "updated_at",
            ]
        )
        return TicketMessage.objects.create(
            ticket=ticket, sender=TicketMessage.Sender.USER, user=user, text=text
        )


def set_section(ticket_id: UUID, code: str | None, staff: StaffMember) -> bool:
    """Раздел продукта у обращения (#224); ``None`` — снять. Скрытый раздел не выбирается,
    но у обращения, где он уже стоит, остаётся. Возвращает, сменился ли раздел."""
    with transaction.atomic():
        ticket = _locked(ticket_id)
        section = None
        if code is not None:
            section = ProductSection.objects.filter(code=code).first()
            if section is None or (not section.active and section.pk != ticket.section_id):
                raise TicketRuleError("Такого раздела нет или он скрыт")
        before = ticket.section.code if ticket.section else ""
        if before == (code or ""):
            return False
        _event(ticket, TicketEvent.Kind.SECTION, before, code or "", staff)
        ticket.section = section
        ticket.save(update_fields=["section", "updated_at"])
        return True


def link_problem(ticket_id: UUID, problem_id: UUID, staff: StaffMember) -> bool:
    """Привязать обращение к проблеме (#226); ``False`` — уже привязано к ней же.

    Обращение переходит в «Ждём специалиста» с заметкой «Проблема P-N» в истории.
    """
    with transaction.atomic():
        ticket = _locked(ticket_id)
        problem = Problem.objects.select_for_update(no_key=True).get(id=problem_id)
        if ticket.problem_id == problem.id:
            return False
        if ticket.problem_id is not None:
            raise TicketRuleError("Обращение уже относится к другой проблеме: сначала отвяжите")
        if ticket.incident_id is not None:
            raise TicketRuleError("Обращение привязано к инциденту: сначала отвяжите")
        if problem.status == ProblemStatus.CLOSED:
            raise TicketRuleError("Проблема закрыта: привязать нельзя")
        current = TicketStatus(ticket.status)
        if current not in LINKABLE_STATUSES:
            raise TicketRuleError("Решённое или закрытое обращение к проблеме не привязывается")
        _event(ticket, TicketEvent.Kind.PROBLEM, "", f"P-{problem.number}", staff)
        target = TicketStatus.WAITING_STAFF
        _event(
            ticket, TicketEvent.Kind.STATUS, current.value, target.value, staff,
            problem_note(problem.number),
        )  # fmt: skip
        ticket.problem = problem
        ticket.status = target.value
        ticket.save(update_fields=["problem", "status", "updated_at"])
        return True


def unlink_problem(ticket_id: UUID, staff: StaffMember) -> int | None:
    """Отвязать обращение; вернуть номер проблемы, от которой отвязано, или ``None``, если
    обращение ни к чему не привязано. Номер берётся под блокировкой строки обращения.

    В работу обращение возвращается, только если всё ещё ждёт специалиста: решённое или
    переведённое оператором в другой статус остаётся как есть.
    """
    with transaction.atomic():
        ticket = _locked(ticket_id)
        problem = ticket.problem
        if problem is None:
            return None
        _event(ticket, TicketEvent.Kind.PROBLEM, f"P-{problem.number}", "", staff)
        if ticket.status == TicketStatus.WAITING_STAFF:
            _event(
                ticket, TicketEvent.Kind.STATUS, ticket.status, TicketStatus.IN_PROGRESS.value,
                staff,
            )  # fmt: skip
            ticket.status = TicketStatus.IN_PROGRESS.value
        ticket.problem = None
        ticket.save(update_fields=["problem", "status", "updated_at"])
        return problem.number


def link_incident(ticket_id: UUID, incident_id: UUID, staff: StaffMember) -> bool:
    """Привязать обращение к инциденту SEV (#249); ``False`` — уже привязано к нему же.

    Обращение переходит в «Ждём специалиста» с заметкой «Инцидент INC-N». Обращение с
    проблемой не привязывается: либо инцидент, либо проблема (ADR-0021).
    """
    with transaction.atomic():
        ticket = _locked(ticket_id)
        incident = Incident.objects.select_for_update().get(id=incident_id)
        if ticket.incident_id == incident.id:
            return False
        if ticket.incident_id is not None:
            raise TicketRuleError("Обращение уже относится к другому инциденту: сначала отвяжите")
        if ticket.problem_id is not None:
            raise TicketRuleError("Обращение привязано к проблеме: сначала отвяжите")
        if incident.status in INCIDENT_ENDED:
            raise TicketRuleError("Инцидент завершён: привязать нельзя")
        current = TicketStatus(ticket.status)
        if current not in LINKABLE_STATUSES:
            raise TicketRuleError("Решённое или закрытое обращение к инциденту не привязывается")
        _event(ticket, TicketEvent.Kind.INCIDENT, "", f"INC-{incident.number}", staff)
        target = TicketStatus.WAITING_STAFF
        _event(
            ticket, TicketEvent.Kind.STATUS, current.value, target.value, staff,
            incident_note(incident.number),
        )  # fmt: skip
        ticket.incident = incident
        ticket.status = target.value
        ticket.save(update_fields=["incident", "status", "updated_at"])
        return True


def unlink_incident(ticket_id: UUID, staff: StaffMember) -> int | None:
    """Отвязать обращение от инцидента; вернуть номер инцидента под блокировкой обращения или
    ``None``, если обращение ни к чему не привязано.

    От завершённого инцидента тоже можно: потом обращение привязывают к проблеме. В работу
    обращение возвращается, только если всё ещё ждёт специалиста.
    """
    with transaction.atomic():
        ticket = _locked(ticket_id)
        incident = ticket.incident
        if incident is None:
            return None
        _event(ticket, TicketEvent.Kind.INCIDENT, f"INC-{incident.number}", "", staff)
        if ticket.status == TicketStatus.WAITING_STAFF:
            _event(
                ticket, TicketEvent.Kind.STATUS, ticket.status, TicketStatus.IN_PROGRESS.value,
                staff,
            )  # fmt: skip
            ticket.status = TicketStatus.IN_PROGRESS.value
        ticket.incident = None
        ticket.save(update_fields=["incident", "status", "updated_at"])
        return incident.number


@dataclass(frozen=True, slots=True)
class ProblemNotice:
    """Итог ответа всем затронутым: ответы, ушедшие клиентам, и пропущенные обращения."""

    messages: list[TicketMessage]
    skipped: int


def notify_problem(problem_id: UUID, staff: StaffMember, text: str) -> ProblemNotice:
    """Один ответ во все открытые обращения исправленной проблемы и перевод их в «Решено» (#226).

    Блокировки — сначала обращения, затем проблема, как при привязке. Обращения удалённых
    компаний и заблокированных или удалённых авторов пропускаются: ответ им не дойдёт. Статус
    проблемы не меняется — закрывает её руководитель. Повтор находит 0 открытых обращений.
    """
    with transaction.atomic():
        linked = list(
            # of=("self",): блокируем только строки обращений, не компании и авторов.
            Ticket.objects.select_for_update(of=("self",))
            .filter(problem_id=problem_id, status__in=[s.value for s in LINKABLE_STATUSES])
            .select_related("company", "author")
            .order_by("id")
        )
        problem = Problem.objects.select_for_update(no_key=True).get(id=problem_id)
        if problem.status != ProblemStatus.FIXED:
            raise TicketRuleError("Сообщить затронутым можно, когда проблема исправлена")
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
            change_status(ticket.id, TicketStatus.RESOLVED, FIXED_REASON, staff)
        return ProblemNotice(messages, skipped)


def rate(ticket_id: UUID, user: ClientUser, value: int) -> Ticket:
    """Автор оценивает помощь 1–5 после решения или закрытия."""
    with transaction.atomic():
        ticket = _locked(ticket_id)
        _check_author(ticket, user)
        # Дубль не оценивается: работу по нему оценивают в основном обращении (#277).
        _check_not_merged(ticket, "оцените помощь в нём")
        check_rating(TicketStatus(ticket.status), value)
        ticket.rating = value
        ticket.save(update_fields=["rating", "updated_at"])
        return ticket


def _check_author(ticket: Ticket, user: ClientUser) -> None:
    if ticket.author_id != user.id:
        raise TicketRuleError("Действие доступно только автору обращения")


def _check_not_merged(ticket: Ticket, hint: str) -> None:
    if ticket.merged_into_id is not None:
        number = Ticket.objects.values_list("number", flat=True).get(id=ticket.merged_into_id)
        raise TicketRuleError(f"Обращение объединено с №{number}: {hint}")


@dataclass(frozen=True, slots=True)
class BulkDone:
    """Обращение, к которому групповое действие применилось; ``changed`` — что-то сменилось."""

    ticket_id: UUID
    number: int
    company_id: UUID
    changed: bool


@dataclass(frozen=True, slots=True)
class BulkFailed:
    """Отказ по одному обращению: ``number`` — ``None``, если обращение не видно сотруднику."""

    ticket_id: UUID
    number: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class BulkResult:
    done: list[BulkDone]
    failed: list[BulkFailed]


def bulk_apply(
    ticket_ids: Sequence[UUID],
    apply: Callable[[UUID], bool],
    visible: Callable[[UUID], bool],
    lock_target: Callable[[], object] | None = None,
) -> BulkResult:
    """Применить одиночное действие ``apply`` к каждому обращению (#267, ADR-0023).

    Вызывать внутри внешней транзакции. Порядок блокировок — как в ``incidents._deliver``:
    сначала все обращения по возрастанию id, затем цель (инцидент или проблема) через
    ``lock_target``. Записей в журнал здесь нет: их пишут после, одним блоком, чтобы
    advisory-lock журнала брался только после всех блокировок строк.

    Каждое обращение — своя точка сохранения: ``TicketRuleError`` откатывает только его.
    ``visible(company_id)`` — область видимости; чужое и несуществующее дают один отказ.
    """
    locked = {
        ticket.id: ticket
        for ticket in Ticket.objects.select_for_update()
        .filter(id__in=ticket_ids)
        .order_by("id")
        .only("id", "number", "company_id")
    }
    if lock_target is not None:
        lock_target()
    done: list[BulkDone] = []
    failed: list[BulkFailed] = []
    for ticket_id in ticket_ids:
        ticket = locked.get(ticket_id)
        if ticket is None or not visible(ticket.company_id):
            failed.append(BulkFailed(ticket_id, None, NOT_FOUND))
            continue
        try:
            with transaction.atomic():
                changed = apply(ticket.id)
        except TicketRuleError as error:
            failed.append(BulkFailed(ticket.id, ticket.number, str(error)))
            continue
        done.append(BulkDone(ticket.id, ticket.number, ticket.company_id, changed))
    return BulkResult(done, failed)


@dataclass(frozen=True, slots=True)
class MergeResult:
    """Итог объединения: отчёт по дублям, номер основного и системное сообщение в нём.

    ``message`` — ``None``, если ни один дубль не присоединён: тогда и письма клиенту нет.
    """

    result: BulkResult
    main_number: int
    message: TicketMessage | None


def merge_tickets(
    main_id: UUID,
    duplicate_ids: Sequence[UUID],
    staff: StaffMember,
    visible: Callable[[UUID], bool],
) -> MergeResult:
    """Объединить дубли одного клиента в основное обращение (#277, ADR-0024).

    Вызывать внутри внешней транзакции. Блокировки — основное и все дубли одним запросом по
    возрастанию id, как в ``bulk_apply``. Основное не видно, не найдено или завершено —
    ``TicketRuleError`` на весь запрос. Дубль закрывается обычной сменой статуса с причиной
    «Дубликат» и ссылкой ``merged_into``; сообщения остаются в своём обращении. В основное
    пишется одно системное сообщение со списком присоединённых — его видит клиент.
    """
    locked = {
        ticket.id: ticket
        for ticket in Ticket.objects.select_for_update()
        .filter(id__in=[main_id, *duplicate_ids])
        .order_by("id")
    }
    main = locked.get(main_id)
    if main is None or not visible(main.company_id):
        raise TicketRuleError("Основное обращение не найдено")
    if TicketStatus(main.status) in FINAL_STATUSES:
        raise TicketRuleError(
            f"Основное обращение №{main.number} решено или закрыто: выберите другое"
        )

    def merge_one(ticket_id: UUID) -> bool:
        _merge_into(ticket_id, main, staff)
        return True

    result = bulk_apply(duplicate_ids, merge_one, visible)
    message = None
    if result.done:
        numbers = ", ".join(f"№{done.number}" for done in result.done)
        message = TicketMessage.objects.create(
            ticket=main,
            sender=TicketMessage.Sender.SYSTEM,
            text=f"К обращению присоединены {numbers}: это тот же вопрос. "
            "Переписка по ним продолжается здесь.",
        )
        main.save(update_fields=["updated_at"])
    return MergeResult(result, main.number, message)


def _merge_into(ticket_id: UUID, main: Ticket, staff: StaffMember) -> None:
    """Присоединить одно обращение к основному; строки уже заблокированы."""
    ticket = _locked(ticket_id)
    if ticket.author_id != main.author_id or ticket.company_id != main.company_id:
        raise TicketRuleError("Другой автор: объединяются только обращения одного клиента")
    if TicketStatus(ticket.status) in FINAL_STATUSES:
        raise TicketRuleError("Решённое или закрытое обращение не объединяется")
    if Ticket.objects.filter(merged_into=ticket).exists():
        raise TicketRuleError("К обращению уже присоединены другие: оно само не может быть дублем")
    if (ticket.incident_id is not None and ticket.incident_id != main.incident_id) or (
        ticket.problem_id is not None and ticket.problem_id != main.problem_id
    ):
        raise TicketRuleError(
            "Обращение привязано к другому инциденту или проблеме: сначала отвяжите"
        )
    _event(ticket, TicketEvent.Kind.MERGE, "", f"#{main.number}", staff)
    change_status(ticket.id, TicketStatus.CLOSED, DUPLICATE_REASON, staff)
    Ticket.objects.filter(id=ticket.id).update(merged_into=main, updated_at=timezone.now())
    _event(main, TicketEvent.Kind.MERGE, "", f"+#{ticket.number}", staff)


@dataclass(frozen=True, slots=True)
class Unmerged:
    """Отменённое объединение: обращение и основное, от которого оно отсоединено."""

    ticket: Ticket
    main: Ticket


def unmerge_ticket(ticket_id: UUID, staff: StaffMember) -> Unmerged:
    """Отменить объединение (#277): дубль возвращается в «В работе» (ADR-0024).

    Обычные переходы из «Закрыто» запрещены, поэтому это отдельная служебная функция: она
    работает только с дублем, закрытым объединением. Одним ``save()`` снимаются ссылка,
    причина, время решения и оценка — так CHECK-ограничения выполняются в одной точке.
    Срок первого ответа не пересчитывается: ожидание клиента честное. Блокировки — обе строки
    по возрастанию id, как при объединении.
    """
    with transaction.atomic():
        main_id = Ticket.objects.values_list("merged_into_id", flat=True).get(id=ticket_id)
        if main_id is None:
            raise TicketRuleError("Обращение не объединено с другим")
        locked = {
            ticket.id: ticket
            for ticket in Ticket.objects.select_for_update()
            .filter(id__in=[ticket_id, main_id])
            .order_by("id")
        }
        ticket, main = locked[ticket_id], locked[main_id]
        if ticket.merged_into_id != main.id:
            raise TicketRuleError("Объединение уже изменилось: обновите карточку")
        before = ticket.status
        ticket.merged_into = None
        ticket.status = TicketStatus.IN_PROGRESS.value
        ticket.close_reason = None
        ticket.resolved_at = None
        ticket.rating = None
        ticket.save(
            update_fields=[
                "merged_into", "status", "close_reason", "resolved_at", "rating", "updated_at",
            ]
        )  # fmt: skip
        _event(ticket, TicketEvent.Kind.MERGE, f"#{main.number}", "", staff)
        _event(ticket, TicketEvent.Kind.STATUS, before, ticket.status, staff)
        _event(main, TicketEvent.Kind.MERGE, f"+#{ticket.number}", "", staff)
        TicketMessage.objects.create(
            ticket=main,
            sender=TicketMessage.Sender.SYSTEM,
            text=f"Обращение №{ticket.number} отсоединено: по нему ответим отдельно.",
        )
        main.save(update_fields=["updated_at"])
        return Unmerged(ticket, main)
