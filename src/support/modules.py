"""Выключатель модулей консоли (#193, ADR-0018).

Состояние читается из БД при каждом вызове, без кеша в памяти процесса: воркеров несколько, и
выключенный модуль должен выключиться у всех со следующего запроса.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from support.audit import acting_as, record
from support.models import AuditAction, ConsoleModule, ModuleKey, StaffMember


def module_enabled(key: ModuleKey) -> bool:
    """Включён ли модуль. Нет строки — выключен."""
    return ConsoleModule.objects.filter(key=key, enabled=True).exists()


def enabled_modules() -> dict[str, bool]:
    """Состояние всех модулей для ``/me``: ключ — включён ли."""
    state = dict(ConsoleModule.objects.values_list("key", "enabled"))
    return {key.value: bool(state.get(key.value, False)) for key in ModuleKey}


def _state(enabled: bool) -> str:
    """Журнал не хранит логических значений (канонический JSON цепочки): «on» или «off»."""
    return "on" if enabled else "off"


def toggle(staff: StaffMember, key: ModuleKey, enabled: bool) -> ConsoleModule:
    """Включить или выключить модуль. То же значение — без изменений и без записи в журнал."""
    with acting_as(staff), transaction.atomic():
        module, _ = ConsoleModule.objects.select_for_update().get_or_create(key=key)
        if module.enabled == enabled:
            return module
        was = module.enabled
        module.enabled = enabled
        module.changed_at = timezone.now()
        module.changed_by = staff
        module.save()
        record(
            AuditAction.MODULE_TOGGLED,
            object_type="module",
            object_id=key.value,
            details={"key": key.value, "from": _state(was), "to": _state(enabled)},
        )
    return module
