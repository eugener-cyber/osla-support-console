"""Эскалации компаний на технического специалиста L3 (ADR-0002, #210).

Открывает и продлевает руководитель или аккаунт-менеджер, которому компания видна сейчас
(``scope_for``, в том числе на замещении). Закрывает он же (руководитель — любую, и удалённой в Core компании) или сам инженер — свою эскалацию
независимо от срока: после срока компания ему уже не видна, а незакрытая эскалация мешает
сменить ему роль. Всё — под ``STAFF_LOCK`` (роль инженера и автора проверяется под ним, как в
``support.staffing``), затем строка эскалации. Журнал пишет модель (``escalation_changed``).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.conf import settings
from django.db import IntegrityError, transaction

from support.audit import acting_as
from support.models import ClientCompany, Escalation, StaffMember
from support.notifications.tasks import notify_engineer_after_commit
from support.scope import scope_for
from support.services.visibility import StaffRole
from support.staff_admin import StaffRuleError, lock_staff

MANAGERS = (StaffRole.LEAD, StaffRole.OPERATOR)
DUPLICATE = "Компания уже эскалирована этому инженеру: продлите срок открытой эскалации"


class EscalationForbiddenError(PermissionError):
    """Действие не по роли (ответ 403)."""


class EscalationConflictError(StaffRuleError):
    """Эскалация уже есть или уже закрыта (ответ 409)."""


def _actor(actor: StaffMember) -> StaffMember:
    fresh = StaffMember.objects.filter(pk=actor.pk, is_blocked=False).first()
    if fresh is None:
        raise EscalationForbiddenError("Сотрудник заблокирован")
    return fresh


def _company(actor: StaffMember, company_id: UUID, now: datetime) -> ClientCompany:
    """Компания, видимая автору сейчас; чужая или удалённая — ``DoesNotExist`` (ответ 404)."""
    scope = scope_for(actor, now)
    companies = ClientCompany.objects.filter(removed_at=None)
    if isinstance(scope, frozenset):
        companies = companies.filter(pk__in=scope)
    return companies.get(pk=company_id)


def _manager(actor: StaffMember) -> StaffMember:
    member = _actor(actor)
    if member.role not in MANAGERS:
        raise EscalationForbiddenError(
            "Эскалирует и продлевает руководитель или аккаунт-менеджер компании"
        )
    return member


def _check_due(due_at: datetime, now: datetime) -> None:
    if due_at <= now:
        raise StaffRuleError("Срок эскалации должен быть позже текущего момента")
    if due_at > now + timedelta(days=settings.ESCALATION_MAX_DAYS):
        raise StaffRuleError(
            f"Срок эскалации — не дальше {settings.ESCALATION_MAX_DAYS} дней от сегодня"
        )


def company_escalations(actor: StaffMember, company_id: UUID, now: datetime) -> list[Escalation]:
    """Эскалации видимой автору компании, новые сверху."""
    company = _company(actor, company_id, now)
    rows = Escalation.objects.filter(company_id=company.pk)
    return list(rows.select_related("engineer", "opened_by").order_by("-opened_at", "-id"))


def open_escalation(
    actor: StaffMember, company_id: UUID, engineer_id: UUID, due_at: datetime, now: datetime
) -> Escalation:
    """Эскалировать компанию инженеру; письмо ему — после фиксации транзакции."""
    with transaction.atomic():
        lock_staff()
        manager = _manager(actor)
        company = _company(manager, company_id, now)
        engineer = StaffMember.objects.filter(
            pk=engineer_id, role=StaffRole.ENGINEER, is_blocked=False
        ).first()
        if engineer is None:
            raise StaffRuleError("Нужен действующий технический специалист L3")
        _check_due(due_at, now)
        escalation = Escalation(
            company_id=company.pk,
            engineer=engineer,
            opened_by=manager,
            opened_at=now,
            due_at=due_at,
        )
        duplicate = Escalation.objects.filter(
            company_id=company.pk, engineer=engineer, closed_at__isnull=True
        )
        if duplicate.exists():
            raise EscalationConflictError(DUPLICATE)
        try:
            with transaction.atomic(), acting_as(manager):
                escalation.save()
        except IntegrityError:  # гонку двух запросов ловит уже БД
            raise EscalationConflictError(DUPLICATE) from None
        notify_engineer_after_commit(escalation.pk)
    return escalation


def _locked(escalation_id: UUID) -> Escalation:
    return Escalation.objects.select_for_update().get(pk=escalation_id)


def extend_escalation(
    actor: StaffMember, escalation_id: UUID, due_at: datetime, now: datetime
) -> Escalation:
    """Новый срок незакрытой эскалации, в том числе уже вышедшей по сроку."""
    with transaction.atomic():
        lock_staff()
        manager = _manager(actor)
        escalation = _locked(escalation_id)
        _company(manager, escalation.company_id, now)
        if escalation.closed_at is not None:
            raise EscalationConflictError("Эскалация закрыта: откройте новую")
        _check_due(due_at, now)
        escalation.due_at = due_at
        with acting_as(manager):
            escalation.save(update_fields=["due_at"])
    return escalation


def close_escalation(actor: StaffMember, escalation_id: UUID, now: datetime) -> Escalation:
    """Закрыть: руководитель, аккаунт-менеджер компании или её инженер. Повтор — без изменений."""
    with transaction.atomic():
        lock_staff()
        member = _actor(actor)
        escalation = _locked(escalation_id)
        if member.role == StaffRole.ENGINEER:
            if escalation.engineer_id != member.pk:
                raise Escalation.DoesNotExist
        elif member.role == StaffRole.LEAD:
            # Руководитель закрывает любую, в том числе эскалацию удалённой в Core компании:
            # иначе её закрыл бы только инженер, а она мешает сменить ему роль (ревью #213).
            pass
        elif member.role == StaffRole.OPERATOR:
            _company(member, escalation.company_id, now)
        else:
            raise EscalationForbiddenError("Закрывает руководитель, аккаунт-менеджер или инженер")
        if escalation.closed_at is not None:
            return escalation
        escalation.closed_at = now
        with acting_as(member):
            escalation.save(update_fields=["closed_at"])
    return escalation
