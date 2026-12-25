"""Операции со сделками CRM (#193, ADR-0018).

Каждая операция — одна транзакция под ``select_for_update`` сделки, запись истории сделки и
журнала доступа от имени сотрудника. Персональные данные контакта в историю и журнал не
пишутся: только имена изменённых полей, стадии и id.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from support.audit import SYSTEM, acting_as, record
from support.models import (
    Application,
    ApplicationEvent,
    AuditAction,
    ClientCompany,
    CompanyStage,
    Deal,
    DealEvent,
    DealTask,
    StaffMember,
)
from support.services.deals import (
    FINAL_STAGES,
    LOST,
    DealConflictError,
    DealForbiddenError,
    DealRuleError,
    Pipeline,
    check_loss,
    check_move,
    check_open,
    phone_digits,
    stage_keys,
)
from support.services.funnel import Stage
from support.services.visibility import StaffRole

OWNER_ROLES: Final = (StaffRole.SALES, StaffRole.LEAD)
EDITABLE: Final = (
    "title", "inn", "contact_name", "contact_phone", "contact_email", "amount", "source", "utm",
)  # fmt: skip
_CONTACT: Final = ("contact_name", "contact_phone", "phone_digits", "contact_email")


@dataclass(frozen=True)
class NewDeal:
    pipeline: Pipeline
    title: str
    fields: dict[str, Any] = field(default_factory=dict)


def _owner(owner_id: UUID) -> StaffMember:
    owner = StaffMember.objects.filter(pk=owner_id, role__in=OWNER_ROLES, is_blocked=False).first()
    if owner is None:
        raise DealRuleError("Ответственный — действующий менеджер продаж или руководитель")
    return owner


def _valid(deal: Deal) -> None:
    if not deal.title.strip():
        raise DealRuleError("Нужно название сделки")
    if deal.inn and (not deal.inn.isdigit() or len(deal.inn) not in (10, 12)):
        raise DealRuleError("ИНН — 10 или 12 цифр")
    if deal.amount is not None and deal.amount < 0:
        raise DealRuleError("Сумма не может быть отрицательной")
    deal.phone_digits = phone_digits(deal.contact_phone)
    try:
        deal.full_clean(exclude=["number", "owner"])
    except ValidationError as error:
        raise DealRuleError("; ".join(error.messages)) from None


def _may_assign(staff: StaffMember, current_owner_id: UUID | None, owner_id: UUID) -> None:
    """Руководитель поручает любую сделку кому угодно; менеджер продаж — только свою."""
    if staff.role == StaffRole.LEAD or owner_id == staff.pk:
        return
    if current_owner_id != staff.pk:
        raise DealForbiddenError("Поручить чужую сделку другому может руководитель")


def _log(deal: Deal, staff: StaffMember | None, kind: str, details: dict[str, Any]) -> None:
    DealEvent.objects.create(deal=deal, kind=kind, staff=staff, details=details)
    record(AuditAction.DEAL_CHANGED, object_type="support.deal", object_id=str(deal.id),
           details={"change": kind} | details)  # fmt: skip


def create_deal(staff: StaffMember, new: NewDeal, owner_id: UUID | None = None) -> Deal:
    """Новая сделка на первой стадии воронки; ответственный — автор, если не указан другой."""
    unknown = set(new.fields) - set(EDITABLE)
    if unknown:
        raise DealRuleError(f"Неизвестные поля: {', '.join(sorted(unknown))}")
    with acting_as(staff), transaction.atomic():
        owner = _owner(owner_id or staff.pk)
        _may_assign(staff, None, owner.pk)
        fields = {key: _cast(key, value) for key, value in new.fields.items()}
        deal = Deal(pipeline=new.pipeline, title=new.title, owner=owner, **fields)
        _valid(deal)
        deal.save()
        _log(deal, staff, DealEvent.Kind.CREATED,
             {"pipeline": new.pipeline.value, "owner": str(owner.pk)})  # fmt: skip
    return deal


def _locked(deal_id: UUID) -> Deal:
    return Deal.objects.select_for_update().get(pk=deal_id)


def update_fields(staff: StaffMember, deal_id: UUID, changes: dict[str, Any]) -> Deal:
    """Правка полей открытой сделки; в историю — только имена изменённых полей."""
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        raise DealRuleError(f"Неизвестные поля: {', '.join(sorted(unknown))}")
    with acting_as(staff), transaction.atomic():
        deal = _locked(deal_id)
        check_open(deal.stage)
        changed = sorted(k for k, v in changes.items() if getattr(deal, k) != _cast(k, v))
        if not changed:
            return deal
        for key in changed:
            setattr(deal, key, _cast(key, changes[key]))
        _valid(deal)
        # Связь держится на совпадении ИНН: новый ИНН снимает её.
        unlinked = deal.company_id if "inn" in changed else None
        if unlinked is not None:
            deal.company_id = None
        deal.save()
        _log(deal, staff, DealEvent.Kind.FIELDS, {"fields": changed})
        if unlinked is not None:
            _log(deal, staff, DealEvent.Kind.COMPANY, {"from": str(unlinked), "to": ""})
    return deal


def _cast(key: str, value: Any) -> Any:
    if key == "amount":
        if value in (None, ""):
            return None
        try:
            return Decimal(str(value))
        except InvalidOperation:
            raise DealRuleError("Сумма — число") from None
    return "" if value is None else str(value).strip()


def move(staff: StaffMember, deal_id: UUID, stage: str, now: datetime | None = None) -> Deal:
    """Перевод вперёд по воронке или на «выиграно»."""
    with acting_as(staff), transaction.atomic():
        deal = _locked(deal_id)
        check_move(Pipeline(deal.pipeline), deal.stage, stage)
        was = deal.stage
        deal.stage = stage
        if stage in FINAL_STAGES:
            deal.closed_at = now or timezone.now()
        deal.save()
        _log(deal, staff, DealEvent.Kind.STAGE, {"from": was, "to": stage})
    return deal


def lose(staff: StaffMember, deal_id: UUID, reason: str, text: str,
         now: datetime | None = None) -> Deal:  # fmt: skip
    """Отказ: причина из справочника и пояснение обязательны."""
    check_loss(reason, text)
    with acting_as(staff), transaction.atomic():
        deal = _locked(deal_id)
        check_open(deal.stage)
        was = deal.stage
        deal.stage, deal.loss_reason, deal.loss_text = LOST, reason, text.strip()
        deal.closed_at = now or timezone.now()
        deal.save()
        _log(deal, staff, DealEvent.Kind.LOST, {"from": was, "reason": reason})
    return deal


def reassign(staff: StaffMember, deal_id: UUID, owner_id: UUID) -> Deal:
    """Новый ответственный — действующий менеджер продаж или руководитель."""
    with acting_as(staff), transaction.atomic():
        deal = _locked(deal_id)
        check_open(deal.stage)
        owner = _owner(owner_id)
        _may_assign(staff, deal.owner_id, owner.pk)
        if owner.pk == deal.owner_id:
            return deal
        was = deal.owner_id
        deal.owner = owner
        deal.save()
        _log(deal, staff, DealEvent.Kind.OWNER, {"from": str(was), "to": str(owner.pk)})
    return deal


def without_active_owner() -> QuerySet[Deal]:
    """Открытые сделки, чей ответственный заблокирован или сменил роль: их переназначает
    руководитель (блокировку по Яндекс 360 запретить нельзя, ADR-0018)."""
    return Deal.objects.exclude(stage__in=FINAL_STAGES).filter(
        Q(owner__is_blocked=True) | ~Q(owner__role__in=OWNER_ROLES)
    )


def open_deals_of(staff: StaffMember) -> QuerySet[Deal]:
    return Deal.objects.filter(owner=staff).exclude(stage__in=FINAL_STAGES)


def anonymize_expired(now: datetime) -> int:
    """Стереть контакт, пояснение и ИНН предпринимателя у отказов старше ``DEAL_LOST_RETENTION_DAYS`` после закрытия.

    Сделка остаётся для аналитики. Работает и при выключенном модуле: это защита данных, а не
    функция раздела (ADR-0018). Занятую сделку сотрёт следующий запуск. Если что-то стёрто — одна запись журнала с числом от SYSTEM.
    """
    cutoff = now - timedelta(days=settings.DEAL_LOST_RETENTION_DAYS)
    with acting_as(SYSTEM), transaction.atomic():
        expired = list(
            Deal.objects.select_for_update(skip_locked=True)
            .filter(stage=LOST, closed_at__lt=cutoff, anonymized_at__isnull=True)
            .values_list("pk", flat=True)
        )
        if not expired:
            return 0
        Deal.objects.filter(pk__in=expired).update(
            **{name: "" for name in _CONTACT}, loss_text="", anonymized_at=now
        )
        # 12 цифр — ИНН индивидуального предпринимателя, это персональные данные; ИНН
        # юрлица (10 цифр) остаётся для аналитики.
        Deal.objects.filter(pk__in=expired, inn__regex=r"^[0-9]{12}$").update(inn="")
        # Текст задач свободный: в нём может быть контакт, стираем вместе с ним.
        DealTask.objects.filter(deal_id__in=expired).update(text="")
        DealEvent.objects.bulk_create(
            DealEvent(deal_id=pk, kind=DealEvent.Kind.ANONYMIZED) for pk in expired
        )
        record(AuditAction.DEALS_ANONYMIZED, object_type="support.deal",
               details={"count": len(expired)})  # fmt: skip
    return len(expired)


def link_company(staff: StaffMember, deal_id: UUID, company_id: UUID | None) -> Deal:
    """Связать открытую сделку с компанией Core или снять связь (``None``).

    Подсказку даёт ``company_match``, решает человек. Связать можно только компанию с тем же
    ИНН, что у сделки: иначе по известному id компании менеджер продаж получил бы сводку любой
    компании в обход подсказки. Компания, удалённая в Core, не подходит.
    """
    with acting_as(staff), transaction.atomic():
        deal = _locked(deal_id)
        check_open(deal.stage)
        if company_id is not None:
            if not deal.inn:
                raise DealRuleError("Сначала укажите ИНН сделки")
            if not ClientCompany.objects.filter(
                pk=company_id, removed_at=None, inn=deal.inn
            ).exists():
                raise DealRuleError("Нет компании с ИНН этой сделки")
        if deal.company_id == company_id:
            return deal
        before = deal.company_id
        deal.company_id = company_id
        deal.save()
        _log(deal, staff, DealEvent.Kind.COMPANY,
             {"from": _id(before), "to": _id(company_id)})  # fmt: skip
    return deal


def _id(value: UUID | None) -> str:
    return "" if value is None else str(value)


def company_match(deal: Deal) -> ClientCompany | None:
    """Компания Core с тем же ИНН, что у сделки: только точное совпадение, без удалённых."""
    if not deal.inn:
        return None
    return ClientCompany.objects.filter(inn=deal.inn, removed_at=None).order_by("name").first()


TASK_TEXT_MAX: Final = 500


def add_task(staff: StaffMember, deal_id: UUID, text: str, due: date, today: date) -> DealTask:
    """Задача по открытой сделке; срок — не раньше сегодняшнего дня (МСК). Текст — не в историю."""
    text = text.strip()
    if not text or len(text) > TASK_TEXT_MAX:
        raise DealRuleError(f"Текст задачи — от 1 до {TASK_TEXT_MAX} символов")
    if due < today:
        raise DealRuleError("Срок задачи не может быть в прошлом")
    with acting_as(staff), transaction.atomic():
        deal = _locked(deal_id)
        check_open(deal.stage)
        task = DealTask.objects.create(deal=deal, text=text, due_date=due, created_by=staff)
        _log(deal, staff, DealEvent.Kind.TASK,
             {"task": str(task.pk), "action": "added", "due": due.isoformat()})  # fmt: skip
    return task


def set_task_done(staff: StaffMember, task_id: UUID, done: bool, now: datetime) -> DealTask:
    """Отметить задачу выполненной или вернуть в работу; у закрытой сделки задачи не меняются."""
    with acting_as(staff), transaction.atomic():
        # Сначала сделка, потом задача (ADR-0003); сделка у задачи не меняется.
        deal = _locked(DealTask.objects.only("deal_id").get(pk=task_id).deal_id)
        task = DealTask.objects.select_for_update().get(pk=task_id)
        check_open(deal.stage)
        if (task.done_at is not None) == done:
            return task
        task.done_at = now if done else None
        task.save(update_fields=["done_at", "updated_at"])
        _log(deal, staff, DealEvent.Kind.TASK,
             {"task": str(task.pk), "action": "done" if done else "reopened"})  # fmt: skip
    return task


def open_tasks() -> QuerySet[DealTask]:
    """Невыполненные задачи открытых сделок."""
    return DealTask.objects.filter(done_at=None).exclude(deal__stage__in=FINAL_STAGES)


def due_reminders(today: date, now: datetime) -> list[tuple[UUID, str]]:
    """Какие напоминания пора отправить: ``before`` — срок завтра, ``due`` — сегодня.

    Отметка ставится сразу, под блокировкой: повторный запуск в тот же день писем не дублирует.
    Просроченные задачи не напоминаются: их видно в «Моих задачах».
    """
    found: list[tuple[UUID, str]] = []
    with transaction.atomic():
        tasks = (
            open_tasks()
            .select_for_update(of=("self",))
            .order_by("pk")
            .filter(
                Q(due_date=today + timedelta(days=1), reminded_before_at=None)
                | Q(due_date=today, reminded_due_at=None)
            )
        )
        for task in tasks:
            kind = "due" if task.due_date == today else "before"
            setattr(task, f"reminded_{kind}_at", now)
            task.save(update_fields=[f"reminded_{kind}_at", "updated_at"])
            found.append((task.pk, kind))
    return found


ACTIVATED: Final = "activated"
# Стадии Workspace до «Активирована»: с них сделку переводит активация компании (#211).
BEFORE_ACTIVATED: Final = tuple(
    stage_keys(Pipeline.WORKSPACE)[: stage_keys(Pipeline.WORKSPACE).index(ACTIVATED)]
)


def _activated_deals() -> QuerySet[Deal]:
    """Открытые сделки Workspace до «Активирована», связанные с активированной компанией.

    Удалённая в Core компания не переводит сделку. Выборка — по всем компаниям, а не только по
    пересчитанным сейчас: иначе сделка, связанная после активации, не перешла бы никогда.
    """
    activated = CompanyStage.objects.filter(stage__gte=Stage.ACTIVATED).values("company_id")
    return Deal.objects.filter(
        pipeline=Pipeline.WORKSPACE,
        stage__in=BEFORE_ACTIVATED,
        company__removed_at=None,
        company_id__in=activated,
    )


def advance_activated_deals() -> int:
    """Перевести такие сделки на «Активирована» от имени системы; вернуть, сколько переведено.

    Каждая сделка — в своей транзакции; после блокировки строки условия проверяются заново,
    поэтому два одновременных запуска дают одно событие. Только вперёд.
    """
    moved = 0
    for deal_id in list(_activated_deals().values_list("pk", flat=True)):
        with acting_as(SYSTEM), transaction.atomic():
            deal = _activated_deals().select_for_update(of=("self",)).filter(pk=deal_id).first()
            if deal is None:
                continue
            was, deal.stage = deal.stage, ACTIVATED
            deal.save(update_fields=["stage", "updated_at"])
            _log(deal, None, DealEvent.Kind.STAGE,
                 {"from": was, "to": ACTIVATED, "auto": "company_activated"})  # fmt: skip
            moved += 1
    return moved


FROM_APPLICATION: Final = "Заявка на подключение"
# Из спама и дубля сделку не создают; из отказа — тоже: контакты отклонённой заявки удаляются
# по её сроку хранения и не должны пережить его в бессрочной сделке (ревью плана #212).
NO_DEAL_STATUSES: Final = frozenset({"spam", "duplicate", "rejected"})


def deal_from_application(staff: StaffMember, application_id: UUID, owner_id: UUID | None) -> Deal:
    """Сделка Workspace из заявки на подключение: только руководитель, одна на заявку (#212).

    Те же проверки, что у ручной сделки (``create_deal``). Контакты копируются: цель та же —
    подключение организации к OSLA; дальше они живут по сроку хранения сделки (ADR-0018).
    Связанная с компанией заявка с тем же ИНН связывает и сделку (правило #200).
    """
    if staff.role != StaffRole.LEAD:
        raise DealForbiddenError("Сделку из заявки создаёт руководитель")
    with acting_as(staff), transaction.atomic():
        app = Application.objects.select_for_update().get(pk=application_id)
        if app.status in NO_DEAL_STATUSES:
            raise DealConflictError("Из спама, дубля и отклонённой заявки сделку не создают")
        existing = Deal.objects.filter(application=app).first()
        if existing is not None:
            raise DealConflictError(f"По заявке уже есть сделка D-{existing.number}")
        fields = {"inn": app.inn, "contact_name": app.contact_name,
                  "contact_phone": app.contact_phone, "contact_email": app.contact_email,
                  "source": FROM_APPLICATION}  # fmt: skip
        deal = create_deal(staff, NewDeal(Pipeline.WORKSPACE, app.organization, fields), owner_id)
        deal.application = app
        deal.save(update_fields=["application", "updated_at"])
        created = deal.events.get(kind=DealEvent.Kind.CREATED)
        created.details = created.details | {"application": str(app.number)}
        created.save(update_fields=["details"])
        record(AuditAction.DEAL_CHANGED, object_type="support.deal", object_id=str(deal.id),
               details={"change": "from_application", "application": str(app.number)})  # fmt: skip
        ApplicationEvent.objects.create(application=app, kind=ApplicationEvent.Kind.DEAL,
                                        staff=staff, details={"deal": str(deal.number)})  # fmt: skip
        company = (
            ClientCompany.objects.filter(pk=app.company_id, removed_at=None, inn=app.inn).first()
            if app.company_id is not None
            else None
        )
        if company is not None:
            deal = link_company(staff, deal.id, company.pk)
    return deal
