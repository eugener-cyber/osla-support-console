"""Сверка блокировок сотрудников консоли с Яндекс 360 (ADR-0002): только блокирует.

Защита от массовой блокировки (условие ревью #47): блокировка — только после полного
успешного прохода по всем страницам. Пустой список или доля «пропавших» выше
``MAX_BLOCK_SHARE`` означает сбой (отозвано право, не та организация), а не увольнение всех:
никого не блокируем, пишем ошибку. Снимает блокировку администратор консоли (#21).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Final

from django.db import transaction
from django.utils import timezone

from support.audit import SYSTEM, acting_as, record
from support.models import AuditAction, StaffMember
from support.yandex.gateway import Yandex360Gateway

logger = logging.getLogger(__name__)

MAX_BLOCK_SHARE: Final = 0.5


@dataclass(frozen=True, slots=True)
class SyncResult:
    checked: int
    blocked: tuple[str, ...]
    refused: str | None = None


def sync_yandex360(gateway: Yandex360Gateway | None = None) -> SyncResult:
    """Заблокировать сотрудников, которых нет в 360 или которые там выключены.

    Ошибки Яндекса пробрасываются: сверка без полного списка не блокирует никого.
    """
    if gateway is None:
        with Yandex360Gateway() as own:
            users = list(own.users())
    else:
        users = list(gateway.users())
    linked = list(StaffMember.objects.filter(yandex_uid__isnull=False, is_blocked=False))
    if not users:
        logger.error("Яндекс 360 вернул пустой список сотрудников: блокировки не применены")
        return SyncResult(0, (), refused="empty")
    enabled = {user.uid for user in users if user.is_enabled}
    gone = [staff for staff in linked if staff.yandex_uid not in enabled]
    if len(gone) > 1 and len(gone) > MAX_BLOCK_SHARE * len(linked):
        logger.error(
            "Яндекс 360: пропали %s из %s сотрудников SupDesk — похоже на сбой, "
            "блокировки не применены",
            len(gone),
            len(linked),
        )
        return SyncResult(len(users), (), refused="too_many")
    now = timezone.now()
    blocked: list[str] = []
    with acting_as(SYSTEM):
        for member in gone:
            with transaction.atomic():
                # Строка — до журнала, как у администратора и первого входа (#312).
                staff = StaffMember.objects.select_for_update(no_key=True).get(pk=member.pk)
                if staff.is_blocked:
                    continue
                staff.is_blocked, staff.blocked_at = True, now
                staff.save(update_fields=["is_blocked", "blocked_at"])
                record(
                    AuditAction.STAFF_BLOCKED_BY_360,
                    object_type="staff",
                    object_id=str(staff.id),
                    details={"reason": "absent_or_disabled_in_360"},
                )
            blocked.append(str(staff.id))
    return SyncResult(len(users), tuple(blocked))
