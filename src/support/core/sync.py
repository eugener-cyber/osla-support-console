"""Синхронизация копии Core: одна операция «перечитать объект из Core» для событий и загрузки.

Событие об изменении тонкое (ADR-0004): что изменилось, консоль не берёт из события, а читает из
Core. Поэтому порядок и повторы событий не важны — важна только последовательность обновлений
одного объекта. Её обеспечивает advisory-lock на объект: блокировка берётся до запроса в Core,
и записанное состояние всегда совпадает с последним прочитанным.
"""

from __future__ import annotations

import logging
import zlib
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from django.db import connection, transaction
from django.utils import timezone

from support.core.gateway import CoreCompany, CoreGateway, CoreUser
from support.models import ClientCompany, ClientUser, CompanyMembership

log = logging.getLogger(__name__)

# Пространство advisory-lock синхронизации (int4). Ключ журнала — одно bigint, по документации
# PostgreSQL такие ключи с парой int4 не пересекаются.
_LOCK_SPACE = 0x5355_4331  # "SUC1"


class CoreModel(StrEnum):
    """Модели Core из события ``entity_changed`` (ADR-0004)."""

    COMPANY = "Company"
    COMPANY_USER = "CompanyUser"
    COMPANY_USER_ROLE = "CompanyUserRole"
    ROLE_PERMISSION = "RolePermission"
    USER_INVITE = "UserInvite"


@dataclass(frozen=True, slots=True)
class Outcome:
    """Что сделала синхронизация: ``saved``, ``removed``, ``unchanged``, ``deferred`` или
    ``unresolved`` (событие нельзя связать с объектом Core)."""

    model: str
    object_id: UUID
    result: str


def _lock(kind: str, object_id: UUID) -> None:
    key = zlib.crc32(f"{kind}:{object_id}".encode()) - 2**31  # в диапазон int4
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [_LOCK_SPACE, key])


def _save_company(found: CoreCompany, inn: str | None) -> None:
    ClientCompany.objects.update_or_create(
        id=found.id,
        defaults={
            "name": found.name,
            "type": found.type,
            "inn": inn,
            "main_organization_id": found.main_organization_id,
            "core_created_at": found.created_at,
            "core_updated_at": found.updated_at,
            "removed_at": None,
        },
    )


def refresh_company(company_id: UUID, gateway: CoreGateway | None = None) -> Outcome:
    """Перечитать компанию и её ИНН из Core. Нет в Core — пометить ``removed_at``."""
    gateway = gateway or CoreGateway()
    with transaction.atomic():
        _lock("company", company_id)
        found = gateway.company(company_id)
        if found is None:
            changed = ClientCompany.objects.filter(id=company_id, removed_at=None).update(
                removed_at=timezone.now()
            )
            return Outcome(CoreModel.COMPANY, company_id, "removed" if changed else "unchanged")
        inn = gateway.inn(found.main_organization_id) if found.main_organization_id else None
        _save_company(found, inn)
    return Outcome(CoreModel.COMPANY, company_id, "saved")


def _save_user(found: CoreUser) -> None:
    now = timezone.now()
    user, _ = ClientUser.objects.update_or_create(
        id=found.id,
        defaults={
            "full_name": found.full_name,
            "email": found.email,
            "is_active": found.is_active,
            "is_blocked": found.is_blocked,
            "core_created_at": found.created_at,
            "removed_at": None,
        },
    )
    current = {m.id for m in found.memberships}
    for m in found.memberships:
        CompanyMembership.objects.update_or_create(
            id=m.id,
            defaults={
                "company_id": m.company_id,
                "user": user,
                "type": m.type,
                "core_created_at": m.created_at,
                "core_updated_at": m.updated_at,
                "removed_at": None,
            },
        )
    user.memberships.filter(removed_at=None).exclude(id__in=current).update(removed_at=now)


def _remove_user(user_id: UUID) -> bool:
    now = timezone.now()
    CompanyMembership.objects.filter(user_id=user_id, removed_at=None).update(removed_at=now)
    return bool(ClientUser.objects.filter(id=user_id, removed_at=None).update(removed_at=now))


def refresh_user(user_id: UUID, gateway: CoreGateway | None = None) -> Outcome:
    """Перечитать пользователя и состав его компаний из Core.

    Копируются только пользователи, состоящие хотя бы в одной компании: остальные консоли не нужны.
    Пользователь вне компаний или пропавший в Core помечается ``removed_at`` вместе с членствами.
    """
    gateway = gateway or CoreGateway()
    with transaction.atomic():
        _lock("user", user_id)
        found = gateway.user(user_id)
        if found is None or not found.memberships:
            changed = _remove_user(user_id)
            return Outcome("User", user_id, "removed" if changed else "unchanged")
        _save_user(found)
    return Outcome("User", user_id, "saved")


def store_user(found: CoreUser) -> Outcome:
    """Записать пользователя, уже прочитанного полным проходом ``core_sync``."""
    with transaction.atomic():
        _lock("user", found.id)
        if not found.memberships:
            return Outcome("User", found.id, "removed" if _remove_user(found.id) else "unchanged")
        _save_user(found)
    return Outcome("User", found.id, "saved")


def store_company(found: CoreCompany, gateway: CoreGateway | None = None) -> Outcome:
    """Записать компанию, уже прочитанную списком ``core_sync``; ИНН дочитывается."""
    gateway = gateway or CoreGateway()
    with transaction.atomic():
        _lock("company", found.id)
        inn = gateway.inn(found.main_organization_id) if found.main_organization_id else None
        _save_company(found, inn)
    return Outcome(CoreModel.COMPANY, found.id, "saved")


def refresh(
    model: CoreModel,
    object_id: UUID,
    *,
    user_id: UUID | None = None,
    gateway: CoreGateway | None = None,
) -> Outcome:
    """Общий вход для событий: перечитать то, что изменилось.

    ``CompanyUser`` сводится к пользователю: состав его компаний приходит вместе с ним. Если
    ``user_id`` в событии нет, членство ищется в копии; неизвестное членство — ``unresolved``.
    """
    if model is CoreModel.COMPANY:
        return refresh_company(object_id, gateway)
    if model is CoreModel.COMPANY_USER:
        owner = (
            user_id
            or CompanyMembership.objects.filter(id=object_id)
            .values_list("user_id", flat=True)
            .first()
        )
        if owner is None:
            # Новое членство: в копии его ещё нет, а внутреннего company_user/{id}/ у Core нет.
            # До ответа ASU такое событие закроет только ручной core_sync (ADR-0007).
            log.warning(
                "Членство %s неизвестно и в событии нет user_id: нужен core_sync", object_id
            )
            return Outcome(model, object_id, "unresolved")
        return refresh_user(owner, gateway)
    # CompanyUserRole, RolePermission, UserInvite: источника данных ещё нет (WP4b: C2, C3).
    log.info("Событие %s %s отложено до WP4b: источника данных нет", model, object_id)
    return Outcome(model, object_id, "deferred")
