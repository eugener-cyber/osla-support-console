"""Сотрудники стенда под аккаунты заглушки Яндекса и закрепление компаний (#76).

    poetry run python -m stand.seed_staff

Работает только при ``ENVIRONMENT=stand``: создаёт администратора и аудитора. uid не
задаётся — его привяжет первый вход. Повторный запуск ничего не меняет.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from typing import Final

from stand.client_token import NotStand, ensure_stand
from stand.fake_asu import data
from stand.fake_asu.yandex import ACCOUNTS

# Компании заглушки Core → логин оператора-аккаунта.
ASSIGNMENTS: Final = {
    "monolit": "operator1",
    "new": "operator1",
    "sever": "operator2",
    "podryad": "operator2",
}


def seed(now: datetime) -> tuple[int, int]:
    """Завести недостающих сотрудников и закрепления; вернуть, сколько создано."""
    ensure_stand()
    from django.db import transaction

    from support.audit import SYSTEM, acting_as
    from support.models import CompanyAssignment, StaffMember

    staff_created = assignments_created = 0
    with acting_as(SYSTEM), transaction.atomic():
        by_login: dict[str, StaffMember] = {}
        for account in ACCOUNTS:
            if account.staff_role is None:
                continue
            staff = StaffMember.objects.filter(yandex_login=account.email).first()
            if staff is None:
                staff = StaffMember(
                    full_name=account.name, yandex_login=account.email, role=account.staff_role
                )
                if account.blocked_in_console:
                    staff.is_blocked, staff.blocked_at = True, now
                staff.save()
                staff_created += 1
            by_login[account.login] = staff
        for company, login in ASSIGNMENTS.items():
            company_id = data.uid(f"company:{company}")
            active = CompanyAssignment.objects.filter(company_id=company_id, ends_at__isnull=True)
            if not active.exists():
                CompanyAssignment(
                    company_id=company_id, operator=by_login[login], starts_at=now
                ).save()
                assignments_created += 1
    return staff_created, assignments_created


def main() -> int:  # pragma: no cover - запуск из stand/run.sh
    try:
        ensure_stand()
    except NotStand as error:
        print(str(error).replace("client_token", "seed_staff"), file=sys.stderr)
        return 1
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project.settings")
    sys.path.insert(0, "src")
    import django

    django.setup()
    from django.utils import timezone

    staff, assignments = seed(timezone.now())
    print(f"Сотрудники стенда: создано {staff}, закреплений {assignments}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
