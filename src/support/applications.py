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
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Count, Max, Q, QuerySet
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
    Ticket,
    TicketEvent,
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
from support.services.tickets import FINAL_STATUSES
from support.services.visibility import StaffRole
from support.work_hours import current_schedule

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
    # Только для заявок с сайта (ADR-0015): подтверждение согласия и id заявки на сайте.
    consent_version: str | None = None
    consent_at: datetime | None = None
    site_request_id: str | None = None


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
    absent = (
        Substitution.objects.live().filter(starts_at__lte=now, ends_at__gt=now).values("absent_id")
    )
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
    # Закрепление удалённой компании не передать и не снять — нагрузкой оно не считается (#131).
    removed = ClientCompany.objects.exclude(removed_at=None).values("pk")
    companies = dict(
        CompanyAssignment.objects.filter(_active(now), operator__in=staff)
        .exclude(company_id__in=activated)
        .exclude(company_id__in=removed)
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
    app = _prepare(data, by, schedule, calendar)
    with transaction.atomic():
        _lock_assignment()
        _assign_and_save(app, data, by)
    _warn_without_due(app)
    return app


@dataclass(frozen=True)
class SiteIntake:
    application: Application
    created: bool


def receive_site_application(
    data: NewApplication,
    *,
    schedule: WorkSchedule | None = None,
    calendar: ProductionCalendar | None = None,
) -> SiteIntake:
    """Принять заявку от сервера сайта; повтор с тем же id сайта ничего не меняет (ADR-0015).

    Прежняя заявка ищется под блокировкой распределения, до назначения, событий и письма, так что
    повтор не создаёт заявку и не пишет АМ второй раз. Данные повтора не сравниваются: за то, чтобы
    у разных заявок были разные id, отвечает сайт.
    """
    if data.source != ApplicationSource.SITE or not data.site_request_id:
        raise ValueError("Заявка с сайта — с источником site и id заявки на сайте")
    app = _prepare(data, None, schedule, calendar)
    with transaction.atomic():
        _lock_assignment()
        known = Application.objects.filter(site_request_id=data.site_request_id).first()
        if known is not None:
            return SiteIntake(known, created=False)
        _assign_and_save(app, data, None)
    _warn_without_due(app)
    return SiteIntake(app, created=True)


def _prepare(
    data: NewApplication,
    by: StaffMember | None,
    schedule: WorkSchedule | None,
    calendar: ProductionCalendar | None,
) -> Application:
    now = timezone.now()
    if data.received_at > now + CLOCK_SKEW:
        raise ApplicationRuleError("Время поступления не может быть в будущем")
    if data.consent_at is not None and data.consent_at > now + CLOCK_SKEW:
        raise ApplicationRuleError("Время согласия не может быть в будущем")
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
        consent_version=data.consent_version,
        consent_at=data.consent_at,
        site_request_id=data.site_request_id,
        created_by=by,
        first_contact_due_at=_due(
            data.received_at,
            schedule or current_schedule(),
            calendar or StoredCalendar(),
        ),
    )
    # Уникальность id сайта проверяется под блокировкой (повтор — не ошибка), а не здесь.
    app.full_clean(exclude=["number", "site_request_id"])
    return app


def _assign_and_save(app: Application, data: NewApplication, by: StaffMember | None) -> None:
    now = timezone.now()
    reason = "author"
    if by is not None and by.role == StaffRole.OPERATOR:
        assignee: UUID | None = by.pk
        app.status = ApplicationStatus.IN_WORK.value
        app.first_contact_at = data.received_at
    else:
        pool = candidates(now)
        assignee = owner_by_inn(app.inn, now, {c.id for c in pool})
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


def _warn_without_due(app: Application) -> None:
    if app.first_contact_due_at is None:
        logger.error(
            "Срок первого контакта не рассчитан: нет производственного календаря (заявка №%s)",
            app.number,
        )


def waiting_contact(rule: Q) -> QuerySet[Application]:
    """Открытые заявки без первого контакта по правилу видимости.

    Одно условие для счётчика в меню и итога дашборда, чтобы числа не расходились (#120).
    """
    return Application.objects.filter(
        rule, status__in=[s.value for s in OPEN_STATUSES], first_contact_at__isnull=True
    )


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


# --- связь заявки с компанией Core (ADR-0015, #115) ---

FREE_SEARCH_LIMIT = 20
"""Сколько свободных компаний отдавать в ручном поиске."""


@dataclass(frozen=True, slots=True)
class CompanyMatch:
    """Компания Core для связи и её ответственный по действующему закреплению (``None`` — свободна)."""

    company_id: UUID
    name: str
    inn: str | None
    owner: StaffMember | None


def _owners(company_ids: list[UUID], now: datetime) -> dict[UUID, StaffMember]:
    rows = CompanyAssignment.objects.filter(_active(now), company_id__in=company_ids)
    return {row.company_id: row.operator for row in rows.select_related("operator")}


def _companies_by_inn(inns: set[str]) -> dict[str, list[ClientCompany]]:
    """Компании копии Core по нормализованному ИНН: там формат не проверен, сравниваем в памяти."""
    found: dict[str, list[ClientCompany]] = {}
    # Удалённые в Core компании не дают ни совпадений, ни пометок (#131).
    live = ClientCompany.objects.filter(removed_at=None).exclude(inn__isnull=True)
    for company in live.order_by("name"):
        inn = normalize_inn(company.inn or "")
        if inn in inns:
            found.setdefault(inn, []).append(company)
    return found


def inn_matches(inn: str, now: datetime) -> list[CompanyMatch]:
    """Компании Core с тем же ИНН и их ответственные."""
    companies = _companies_by_inn({inn}).get(inn, [])
    owners = _owners([c.id for c in companies], now)
    return [CompanyMatch(c.id, c.name, c.inn, owners.get(c.id)) for c in companies]


def free_companies(query: str, now: datetime) -> list[CompanyMatch]:
    """Компании без действующего и запланированного закрепления: поиск по названию или ИНН."""
    # Занятые — с действующим или запланированным закреплением: со вторыми связать нельзя.
    taken = CompanyAssignment.objects.filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=now)
    ).values_list("company_id", flat=True)
    text = query.strip()
    digits = "".join(ch for ch in text if ch.isdigit())
    match = Q(name__icontains=text) | (Q(inn__contains=digits) if len(digits) >= 3 else Q())
    rows = (
        ClientCompany.objects.filter(removed_at=None)
        .exclude(pk__in=taken)
        .filter(match)
        .order_by("name")
    )
    return [CompanyMatch(c.id, c.name, c.inn, None) for c in rows[:FREE_SEARCH_LIMIT]]


@dataclass(frozen=True, slots=True)
class InnFlags:
    elsewhere: str | None
    """Имя другого АМ, у которого уже есть этот ИНН (компания или открытая заявка)."""
    company_match: bool
    """В копии Core есть компания с этим ИНН."""


def inn_flags(apps: list[Application], now: datetime) -> dict[UUID, InnFlags]:
    """Пометки для списка заявок за один проход: без запросов на каждую строку."""
    inns = {app.inn for app in apps}
    by_inn = _companies_by_inn(inns)
    owners = _owners([c.id for group in by_inn.values() for c in group], now)
    holders: dict[str, set[StaffMember]] = {}
    for inn, group in by_inn.items():
        holders[inn] = {owners[c.id] for c in group if c.id in owners}
    for other in Application.objects.filter(
        inn__in=inns, status__in=_OPEN, assignee__isnull=False
    ).select_related("assignee"):
        assert other.assignee is not None  # фильтр выше
        holders.setdefault(other.inn, set()).add(other.assignee)
    flags = {}
    for app in apps:
        others = sorted(
            (p for p in holders.get(app.inn, set()) if p.pk != app.assignee_id),
            key=lambda p: p.full_name,
        )
        flags[app.pk] = InnFlags(
            elsewhere=others[0].full_name if others else None,
            company_match=bool(by_inn.get(app.inn)),
        )
    return flags


@dataclass(frozen=True, slots=True)
class LinkResult:
    application: Application
    moved_tickets: int


def _stage_one(app: Application, company_id: UUID, staff: StaffMember) -> None:
    """Этап 1 — время поступления заявки; более ранняя отметка остаётся (ADR-0012)."""
    stage = Stage.APPLICATION_SUBMITTED.value
    mark = (
        CompanyStage.objects.select_for_update().filter(company_id=company_id, stage=stage).first()
    )
    old = mark.reached_at if mark else None
    if old is not None and old <= app.received_at:
        return
    if mark is None:
        mark = CompanyStage(company_id=company_id, stage=stage)
    mark.reached_at, mark.set_by = app.received_at, staff
    mark.source = CompanyStage.Source.APPLICATION
    mark.save()
    record(AuditAction.COMPANY_STAGE_CHANGED, company_id=company_id,
           object_type="support.companystage", object_id=str(mark.pk),
           details={"stage": stage + 1, "from": old.isoformat() if old else None,
                    "to": app.received_at.isoformat(), "source": "application"})  # fmt: skip


def lock_open_tickets(company_ids: Iterable[UUID]) -> list[Ticket]:
    """Заблокировать незакрытые обращения компаний, по возрастанию id (#312).

    Вызывать под блокировкой строк компаний и до первой записи в журнал: остальные операции
    берут строку обращения раньше журнала. Берутся обращения всех исполнителей — иначе то,
    которое прямо сейчас переводят на прежнего аккаунт-менеджера, осталось бы за ним.
    """
    return list(
        Ticket.objects.select_for_update()
        .filter(company_id__in=list(company_ids))
        .exclude(status__in=[s.value for s in FINAL_STATUSES])
        .order_by("id")
    )


def move_tickets(
    tickets: Iterable[Ticket],
    previous: StaffMember,
    new: UUID | None,
    actor: StaffMember,
    reason: str = "link",
) -> int:
    """Открытые обращения компании прежнего АМ — к новому (решения Архитектора 18 и 20.12.2026).

    ``reason`` — «link» при связи заявки, «transfer» при передаче компании руководителем,
    «role_change» при смене роли АМ: тогда ``new`` — ``None``, обращения остаются без
    исполнителя (#135). ``actor`` — кто передал: он в истории обращения (#285). ``tickets`` —
    из ``lock_open_tickets``; обращения других исполнителей остаются у них."""
    moved = 0
    for ticket in tickets:
        if ticket.assignee_id != previous.pk:
            continue
        ticket.assignee_id = new
        ticket.save(update_fields=["assignee", "updated_at"])
        TicketEvent.objects.create(
            ticket=ticket, kind=TicketEvent.Kind.ASSIGNEE, before=previous.pk.hex,
            after=new.hex if new is not None else "", staff=actor,
        )  # fmt: skip
        record(AuditAction.TICKET_CHANGED, company_id=ticket.company_id, object_type="support.ticket",
               object_id=str(ticket.pk),
               details={"assignee": str(new) if new is not None else None, "from": str(previous.pk), "reason": reason})  # fmt: skip
        moved += 1
    return moved


def link_application(application_id: UUID, company_id: UUID, staff: StaffMember) -> LinkResult:
    """Связать открытую заявку с компанией Core после подтверждения АМ (ADR-0015).

    - Компания закрепляется за АМ заявки; закрепление другого АМ закрывается, его открытые
      обращения по компании переходят к АМ заявки. Компанию другого АМ связывает только
      руководитель.
    - Этап 1 — время поступления заявки, если оно раньше уже отмеченного.
    - Журнал доступа: связь, смена закрепления, этап 1, каждое переданное обращение — в той же
      транзакции. Отменить связь нельзя.
    """
    with transaction.atomic(), acting_as(staff):
        app = _locked(application_id)
        check_open(ApplicationStatus(app.status))
        if app.assignee_id is None:
            raise ApplicationRuleError("Сначала назначьте аккаунт-менеджера")
        # Строка компании под блокировкой — тот же порядок, что у API отметки этапов: компания,
        # затем этап (ревью #116).
        # Удалённая в Core компания — как несуществующая (#131).
        company = (
            ClientCompany.objects.select_for_update(no_key=True)
            .filter(pk=company_id, removed_at=None)
            .first()
        )
        if company is None:
            raise ApplicationRuleError("Компания не найдена")
        now = timezone.now()
        current = (
            CompanyAssignment.objects.select_for_update(of=("self",))
            .filter(_active(now), company_id=company_id)
            .select_related("operator")
            .first()
        )
        owner = current.operator if current else None
        if owner is not None and owner.pk != app.assignee_id and staff.role != StaffRole.LEAD:
            raise ApplicationRuleError(
                "Компания закреплена за другим аккаунт-менеджером: связать может руководитель"
            )
        same_inn = normalize_inn(company.inn or "") == app.inn
        moved = 0
        if owner is None or owner.pk != app.assignee_id:
            if CompanyAssignment.objects.filter(company_id=company_id, starts_at__gt=now).exists():
                raise ApplicationRuleError("У компании запланировано закрепление")
            if current is not None and owner is not None:
                open_tickets = lock_open_tickets([company_id])
                current.ends_at = now
                current.save()
                moved = move_tickets(open_tickets, owner, app.assignee_id, staff)
            CompanyAssignment(company_id=company_id, operator_id=app.assignee_id,
                              starts_at=now).save()  # fmt: skip
        previous = app.status
        app.status, app.company_id = ApplicationStatus.LINKED.value, company_id
        app.full_clean(exclude=["number"])
        app.save(update_fields=["status", "company_id", "updated_at"])
        _stage_one(app, company_id, staff)
        match = "inn" if same_inn else "manual"
        _event(app, Event.STATUS, staff, **{"from": previous, "to": app.status,
               "company": str(company_id), "match": match})  # fmt: skip
        record(AuditAction.APPLICATION_LINKED, company_id=company_id,
               object_type="support.application", object_id=str(app.pk),
               details={"number": app.number, "match": match, "tickets": moved})  # fmt: skip
        return LinkResult(app, moved)
