"""Операции над заявками: создание с распределением, контакт, статус, переназначение (ADR-0015).

Правила — чистые функции ``support.services.applications``; здесь выборка, блокировки и запись.
Распределение, переназначение и смена статуса идут под одной транзакционной блокировкой
(``pg_advisory_xact_lock``): нагрузка считается уже после неё, и две одновременные заявки не
уходят одному аккаунт-менеджеру «вслепую».

Журнал доступа пишет API: здесь нет того, от чьего имени действие (заявка с сайта — без сотрудника).
В логи попадает только номер заявки, без персональных данных.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from support.audit import SYSTEM, acting_as, record
from support.catalog.calendar import StoredCalendar
from support.models import (
    Application,
    ApplicationEvent,
    AuditAction,
    ClientCompany,
    CompanyAssignment,
    CompanyStage,
    StaffMember,
    Substitution,
)
from support.notifications.tasks import notify_assignee_after_commit
from support.services.applications import (
    CLOSING_STATUSES,
    FIRST_CONTACT_NORM,
    OPEN_STATUSES,
    ApplicationRuleError,
    ApplicationSource,
    ApplicationStatus,
    Candidate,
    RejectReason,
    check_open,
    check_transition,
    normalize_inn,
    pick_assignee,
)
from support.services.business_time import (
    CalendarGapError,
    ProductionCalendar,
    WorkSchedule,
    deadline,
)
from support.services.funnel import CLOCK_SKEW, Stage
from support.services.visibility import StaffRole

logger = logging.getLogger(__name__)

ASSIGNMENT_LOCK = 0x05A11C47
"""Ключ ``pg_advisory_xact_lock`` распределения заявок."""

_OPEN = [s.value for s in OPEN_STATUSES]
Event = ApplicationEvent.Kind


@dataclass(frozen=True, slots=True)
class NewApplication:
    """Данные новой заявки; поля проверяет ``Application.full_clean``."""

    source: ApplicationSource
    received_at: datetime
    organization: str
    inn: str
    contact_name: str
    contact_phone: str = ""
    contact_email: str = ""
    services: str = ""


def _lock_assignment() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [ASSIGNMENT_LOCK])


def _active(now: datetime) -> Q:
    return Q(starts_at__lte=now) & (Q(ends_at__gt=now) | Q(ends_at__isnull=True))


def candidates(now: datetime) -> list[Candidate]:
    """Кто сейчас может получить заявку: активные аккаунт-менеджеры, не отсутствующие.

    Нагрузка — открытые заявки плюс компании по действующим закреплениям, ещё не дошедшие до
    «Активирована». Спам, дубли, отказы и связанные заявки не считаются.
    """
    absent = Substitution.objects.filter(starts_at__lte=now, ends_at__gt=now).values("absent_id")
    staff = list(
        StaffMember.objects.filter(role=StaffRole.OPERATOR, is_blocked=False)
        .exclude(pk__in=absent)
        .values_list("pk", flat=True)
    )
    open_apps = dict(
        Application.objects.filter(assignee__in=staff, status__in=_OPEN)
        .values_list("assignee")
        .annotate(n=Count("pk"))
    )
    activated = CompanyStage.objects.filter(stage__gte=Stage.ACTIVATED).values("company_id")
    companies = dict(
        CompanyAssignment.objects.filter(_active(now), operator__in=staff)
        .exclude(company_id__in=activated)
        .values_list("operator")
        .annotate(n=Count("company_id", distinct=True))
    )
    last = dict(
        Application.objects.filter(assignee__in=staff)
        .values_list("assignee")
        .annotate(at=Max("assigned_at"))
    )
    return [
        Candidate(pk, open_apps.get(pk, 0) + companies.get(pk, 0), last.get(pk)) for pk in staff
    ]


def owner_by_inn(inn: str, now: datetime, allowed: set[UUID]) -> UUID | None:
    """АМ, у которого уже есть клиент с этим ИНН: открытая заявка или закреплённая компания.

    Только если он сейчас может получать заявки (``allowed``). ИНН копии Core приводится к
    одному виду: там его формат не проверен. На пилоте компаний десятки — сравниваем в памяти.
    """
    app_owner = (
        Application.objects.filter(inn=inn, status__in=_OPEN, assignee__in=allowed)
        .order_by("-received_at")
        .values_list("assignee", flat=True)
        .first()
    )
    if app_owner is not None:
        return app_owner
    same_inn = [
        company_id
        for company_id, raw in ClientCompany.objects.exclude(inn__isnull=True).values_list(
            "id", "inn"
        )
        if normalize_inn(raw) == inn
    ]
    return (
        CompanyAssignment.objects.filter(
            _active(now), company_id__in=same_inn, operator__in=allowed
        )
        .order_by("-starts_at")
        .values_list("operator", flat=True)
        .first()
    )


def _event(
    app: Application, kind: str, staff: StaffMember | None, **details: object
) -> ApplicationEvent:
    return ApplicationEvent.objects.create(application=app, kind=kind, staff=staff, details=details)


def _due(
    received_at: datetime, schedule: WorkSchedule, calendar: ProductionCalendar
) -> datetime | None:
    try:
        return deadline(received_at, FIRST_CONTACT_NORM, schedule, calendar)
    except CalendarGapError:
        return None


def create_application(
    data: NewApplication,
    by: StaffMember | None,
    *,
    schedule: WorkSchedule | None = None,
    calendar: ProductionCalendar | None = None,
) -> Application:
    """Создать заявку, назначить ответственного и посчитать срок первого контакта.

    - Заявку аккаунт-менеджера получает он сам, и она сразу «В работе»: его звонок или письмо —
      первый контакт (ADR-0015).
    - Остальные: тот же ИНН — тому же АМ, иначе наименьшая нагрузка, иначе очередь руководителя.
    - Без производственного календаря срок пустой и не пересчитывается; в лог — только номер.
    """
    now = timezone.now()
    if data.received_at > now + CLOCK_SKEW:
        raise ApplicationRuleError("Время поступления не может быть в будущем")
    inn = normalize_inn(data.inn)
    if inn is None:
        raise ApplicationRuleError("Неверный ИНН: нужно 10 или 12 цифр с верной контрольной суммой")
    app = Application(
        source=data.source.value,
        received_at=data.received_at,
        organization=data.organization,
        inn=inn,
        contact_name=data.contact_name,
        contact_phone=data.contact_phone,
        contact_email=data.contact_email,
        services=data.services,
        created_by=by,
        first_contact_due_at=_due(
            data.received_at,
            schedule or settings.SUPPORT_SCHEDULE,
            calendar or StoredCalendar(),
        ),
    )
    app.full_clean(exclude=["number"])
    with transaction.atomic():
        _lock_assignment()
        reason = "author"
        if by is not None and by.role == StaffRole.OPERATOR:
            assignee: UUID | None = by.pk
            app.status = ApplicationStatus.IN_WORK.value
            app.first_contact_at = data.received_at
        else:
            pool = candidates(now)
            assignee = owner_by_inn(inn, now, {c.id for c in pool})
            reason = "inn"
            if assignee is None:
                assignee, reason = pick_assignee(pool), "load"
        if assignee is not None:
            app.assignee_id, app.assigned_at = assignee, now
        app.save()
        _event(app, Event.CREATED, by, source=data.source.value,
               received_at=data.received_at.isoformat())  # fmt: skip
        if assignee is not None:
            _event(app, Event.ASSIGNED, None, assignee=str(assignee), reason=reason)
        if assignee is not None and reason != "author":
            notify_assignee_after_commit(app.pk, assignee)
        if app.first_contact_at is not None:
            ApplicationEvent.objects.create(
                application=app, kind=Event.CONTACT, staff=by, channel=data.source.value
            )
    if app.first_contact_due_at is None:
        logger.error(
            "Срок первого контакта не рассчитан: нет производственного календаря (заявка №%s)",
            app.number,
        )
    return app


def _locked(application_id: UUID) -> Application:
    _lock_assignment()
    return Application.objects.select_for_update().get(pk=application_id)


def record_contact(
    application_id: UUID, staff: StaffMember, channel: ApplicationSource, text: str
) -> Application:
    """Записать контакт; первый контакт ставит «В работе».

    Контакт руководителя по заявке без ответственного ответственного не назначает.
    """
    if channel is ApplicationSource.SITE:
        raise ApplicationRuleError("Канал контакта: звонок, письмо или другое")
    with transaction.atomic():
        app = _locked(application_id)
        check_open(ApplicationStatus(app.status))
        event = ApplicationEvent(
            application=app, kind=Event.CONTACT, staff=staff, channel=channel.value, text=text
        )
        event.full_clean(exclude=["application", "staff"])
        event.save()
        if app.first_contact_at is None:
            # Без первого контакта заявка всегда «Новая»: «В работе» ставит только контакт.
            app.first_contact_at = timezone.now()
            app.status = ApplicationStatus.IN_WORK.value
            app.save(update_fields=["first_contact_at", "status", "updated_at"])
        return app


def change_status(
    application_id: UUID,
    staff: StaffMember,
    target: ApplicationStatus,
    *,
    reason: RejectReason | None = None,
    original_id: UUID | None = None,
) -> Application:
    """Закрыть заявку: отказ с причиной, дубль со ссылкой на основную того же ИНН, спам.

    Видимость основной заявки проверяет API до вызова; сама основная перечитывается здесь, под
    той же блокировкой, чтобы её статус не устарел (ревью #106).
    """
    if target not in CLOSING_STATUSES:
        raise ApplicationRuleError("Такой переход статуса недопустим")
    if (target is ApplicationStatus.REJECTED) != (reason is not None):
        raise ApplicationRuleError("Причина указывается только при отказе и для него обязательна")
    if (target is ApplicationStatus.DUPLICATE) != (original_id is not None):
        raise ApplicationRuleError("Для дубля нужна основная заявка")
    with transaction.atomic():
        app = _locked(application_id)
        check_transition(ApplicationStatus(app.status), target)
        original = (
            Application.objects.select_for_update().filter(pk=original_id).first()
            if original_id is not None
            else None
        )
        if original_id is not None and (
            original is None or original.pk == app.pk or original.inn != app.inn
        ):
            raise ApplicationRuleError("Основная заявка не найдена")
        if original is not None and original.status in CLOSING_STATUSES:
            # Без цепочек: основная — открытая или связанная, а не спам, дубль или отказ.
            raise ApplicationRuleError("Основной может быть только открытая или связанная заявка")
        previous = app.status
        app.status = target.value
        app.reject_reason = reason.value if reason else None
        app.duplicate_of = original
        app.closed_at = timezone.now()
        app.save(
            update_fields=["status", "reject_reason", "duplicate_of", "closed_at", "updated_at"]
        )
        _event(app, Event.STATUS, staff, **{"from": previous, "to": target.value,
               "reason": app.reject_reason,
               "original": original.number if original else None})  # fmt: skip
        return app


def reassign(application_id: UUID, lead: StaffMember, operator_id: UUID) -> Application:
    """Переназначить открытую заявку на другого активного, не отсутствующего АМ.

    Тот же АМ — отказ: иначе лишнее событие журнала и повторное письмо.
    """
    with transaction.atomic():
        app = _locked(application_id)
        check_open(ApplicationStatus(app.status))
        now = timezone.now()
        if operator_id not in {c.id for c in candidates(now)}:
            raise ApplicationRuleError("Назначить можно только активного аккаунт-менеджера")
        previous = app.assignee_id
        if previous == operator_id:
            raise ApplicationRuleError("Заявка уже у этого аккаунт-менеджера")
        app.assignee_id, app.assigned_at = operator_id, now
        app.save(update_fields=["assignee", "assigned_at", "updated_at"])
        _event(app, Event.REASSIGNED, lead,
               **{"from": str(previous) if previous else None, "to": str(operator_id)})  # fmt: skip
        notify_assignee_after_commit(app.pk, operator_id)
        return app


CLEANUP_BATCH = 500
"""Сколько заявок удалять за один запрос очистки."""


def _delete_closed(status: ApplicationStatus, cutoff: datetime) -> tuple[int, int]:
    """Удалить заявки статуса, закрытые до ``cutoff``, пачками; вернуть (заявок, их дублей)."""
    own = duplicates = 0
    while True:
        batch = list(
            Application.objects.filter(status=status.value, closed_at__lt=cutoff).values_list(
                "pk", flat=True
            )[:CLEANUP_BATCH]
        )
        if not batch:
            return own, duplicates
        deleted = Application.objects.filter(pk__in=batch).delete()[1]
        own += len(batch)
        duplicates += deleted.get(Application._meta.label, 0) - len(batch)


def delete_expired_applications(now: datetime) -> dict[str, int]:
    """Удалить закрытые заявки старше срока хранения (ADR-0015); вернуть число по видам.

    - Спам — через ``APPLICATION_SPAM_RETENTION_DAYS``, отказ — через
      ``APPLICATION_REJECTED_RETENTION_DAYS`` после закрытия.
    - Своего срока у дубля нет: он уходит каскадом вместе с основной. Журнал заявки — тоже.
    - Открытые и связанные не удаляются.
    - Если что-то удалено — одна запись журнала аудита с числами, от имени SYSTEM.
    """
    spam, spam_dups = _delete_closed(
        ApplicationStatus.SPAM, now - timedelta(days=settings.APPLICATION_SPAM_RETENTION_DAYS)
    )
    rejected, rejected_dups = _delete_closed(
        ApplicationStatus.REJECTED,
        now - timedelta(days=settings.APPLICATION_REJECTED_RETENTION_DAYS),
    )
    counts = {"spam": spam, "rejected": rejected, "duplicate": spam_dups + rejected_dups}
    if any(counts.values()):
        with acting_as(SYSTEM):
            record(AuditAction.APPLICATIONS_DELETED, object_type="support.application",
                   details=dict(counts))  # fmt: skip
    return counts
