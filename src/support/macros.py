"""Макросы: создание, правка, архив и возврат прежней версии (#331, ADR-0026).

Каждая операция меняет ``Macro`` и добавляет ``MacroVersion`` в одной транзакции: строка макроса,
затем журнал (ADR-0003). Порядок проверок под замком: видимость, право, версия, правила. Иначе
отказ по версии выдал бы, что чужой личный макрос существует.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from support.audit import acting_as
from support.models import Macro, MacroOp, MacroVersion, StaffMember
from support.services.visibility import StaffRole
from support.work_hours import NotAllowedError

MACRO_ROLES = (StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.COMMERCIAL, StaffRole.LEAD)
ONLY_MACRO_STAFF = "Макросами пользуются сотрудники, которые отвечают на обращения"


class MacroNotFoundError(LookupError):
    """Макроса или версии нет либо сотрудник их не видит — снаружи это одно и то же."""


class MacroConflictError(RuntimeError):
    """Макрос изменили после того, как сотрудник его открыл."""


class MacroRuleError(ValueError):
    """Действие нарушает правила макросов; текст — для сотрудника."""


@dataclass(frozen=True, slots=True)
class MacroFields:
    """То, что сотрудник задаёт в форме; архив и версия меняются отдельно."""

    title: str
    category: str
    text: str
    shared: bool


def visible_macros(staff: StaffMember) -> QuerySet[Macro]:
    """Общие и свои, вместе с архивными. Чужих личных не видит и руководитель."""
    return Macro.objects.filter(Q(shared=True) | Q(author=staff))


def can_edit(macro: Macro, staff: StaffMember) -> bool:
    """Личный меняет автор, общий — автор и руководитель. Видимость проверяется раньше."""
    return macro.author_id == staff.pk or (macro.shared and staff.role == StaffRole.LEAD)


def shared_versions(macro: Macro) -> QuerySet[MacroVersion]:
    """История, новые сверху. Версии до того, как макрос стал общим, — личные, их нет."""
    return (
        MacroVersion.objects.filter(macro=macro, shared=True)
        .select_related("changed_by")
        .order_by("-version")
    )


def create_macro(actor: StaffMember, fields: MacroFields) -> Macro:
    """Новый макрос, общий или личный; автор — ``actor``."""
    with transaction.atomic():
        staff = _fresh(actor)
        macro = Macro(
            title=fields.title,
            category=fields.category,
            text=fields.text,
            shared=fields.shared,
            author=staff,
        )
        macro.save()
        _add_version(macro, staff, MacroOp.CREATED)
        return macro


def edit_macro(actor: StaffMember, macro_id: UUID, fields: MacroFields, version: int) -> Macro:
    """Сохранить правку версии ``version``. Те же данные — без новой версии."""
    with transaction.atomic():
        macro, staff = _locked(actor, macro_id, version)
        _check_not_archived(macro)
        if macro.shared and not fields.shared:
            raise MacroRuleError(
                "Общий макрос нельзя сделать личным: он пропадёт у коллег. Уберите его в архив"
            )
        op = MacroOp.SHARED if fields.shared and not macro.shared else MacroOp.EDITED
        return _change(macro, staff, op, fields)


def set_macro_archived(actor: StaffMember, macro_id: UUID, archived: bool, version: int) -> Macro:
    """Убрать в архив или вернуть. Макрос уже там, где нужно, — без новой версии."""
    with transaction.atomic():
        macro, staff = _locked(actor, macro_id, version)
        if macro.archived != archived:
            macro.archived = archived
            _next_version(macro, staff, MacroOp.ARCHIVED if archived else MacroOp.UNARCHIVED)
        return macro


def restore_macro(actor: StaffMember, macro_id: UUID, to: int, version: int) -> Macro:
    """Вернуть название, категорию и текст версии ``to``. Общий и архив не меняются."""
    with transaction.atomic():
        macro, staff = _locked(actor, macro_id, version, lead_only=True)
        old = shared_versions(macro).filter(version=to).first()
        if old is None:
            raise MacroNotFoundError
        _check_not_archived(macro)
        fields = MacroFields(old.title, old.category, old.text, macro.shared)
        return _change(macro, staff, MacroOp.RESTORED, fields, restored_from=to)


def _fresh(actor: StaffMember) -> StaffMember:
    # Роль и блокировка — по базе, а не по объекту запроса (как в routing_rules).
    staff = StaffMember.objects.filter(pk=actor.pk, role__in=MACRO_ROLES, is_blocked=False).first()
    if staff is None:
        raise NotAllowedError(ONLY_MACRO_STAFF)
    return staff


def _locked(
    actor: StaffMember, macro_id: UUID, version: int, lead_only: bool = False
) -> tuple[Macro, StaffMember]:
    macro = Macro.objects.select_for_update().filter(pk=macro_id).first()
    staff = _fresh(actor)
    if macro is None or not (macro.shared or macro.author_id == staff.pk):
        raise MacroNotFoundError
    if lead_only and staff.role != StaffRole.LEAD:
        raise NotAllowedError("Прежнюю версию возвращает руководитель")
    if not can_edit(macro, staff):
        raise NotAllowedError("Общий макрос меняют его автор и руководитель")
    if macro.version != version:
        raise MacroConflictError("Макрос уже изменили. Посмотрите новый текст и повторите")
    return macro, staff


def _check_not_archived(macro: Macro) -> None:
    if macro.archived:
        raise MacroRuleError("Макрос в архиве: сначала верните его")


def _change(
    macro: Macro,
    staff: StaffMember,
    op: MacroOp,
    fields: MacroFields,
    restored_from: int | None = None,
) -> Macro:
    if fields == MacroFields(macro.title, macro.category, macro.text, macro.shared):
        return macro
    macro.title, macro.category = fields.title, fields.category
    macro.text, macro.shared = fields.text, fields.shared
    _next_version(macro, staff, op, restored_from)
    return macro


def _next_version(
    macro: Macro, staff: StaffMember, op: MacroOp, restored_from: int | None = None
) -> None:
    macro.version += 1
    macro.save()
    _add_version(macro, staff, op, restored_from)


def _add_version(
    macro: Macro, staff: StaffMember, op: MacroOp, restored_from: int | None = None
) -> None:
    snapshot = MacroVersion(
        macro=macro,
        title=macro.title,
        category=macro.category,
        text=macro.text,
        shared=macro.shared,
        archived=macro.archived,
        version=macro.version,
        op=op,
        restored_from=restored_from,
        changed_at=timezone.now(),
        changed_by=staff,
    )
    with acting_as(staff):
        snapshot.save()
