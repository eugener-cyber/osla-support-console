"""Пересчёт дат этапов по новым событиям и чтение дат для портфеля (ADR-0012)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import F
from django.db.models.functions import Least

from support.models import (
    ClientCompany,
    CompanyStage,
    CompanyUserActivity,
    FunnelCursor,
    ProductEvent,
)
from support.services.events import EventType, StepStatus
from support.services.funnel import Stage
from support.services.funnel_stages import CompletedStep, FunnelRules, merged, stage_dates

# Транзакция, начатая раньше, может сохранить событие с более ранним received_at уже после
# прошлого пересчёта. Перекрытие безопасно: пересчёт только дописывает и сдвигает даты раньше.
OVERLAP: Final = timedelta(minutes=5)
# Этапы, которые отмечает руководитель; в API номер этапа — Stage + 1 (как в ТЗ).
_FIELDS: Final = ("type", "company_id", "user_id", "platform", "occurred_at", "received_at")
# Ключ advisory-lock пересчёта: два запуска одновременно не идут (ключ журнала — другой).
_LOCK_KEY: Final = 0x5355_5050_4655_4E4C  # "SUPPFUNL"
MANUAL_STAGES: Final = frozenset({Stage.APPLICATION_SUBMITTED, Stage.ORGANIZATION_VERIFIED})


def stage_by_number(number: int) -> Stage | None:
    """Этап по номеру из ТЗ и URL (1–9); ``None`` — такого номера нет."""
    return Stage(number - 1) if 1 <= number <= len(Stage) else None


def rules() -> FunnelRules:
    return FunnelRules(
        team_users=settings.FUNNEL_TEAM_USERS,
        active_users=settings.FUNNEL_ACTIVE_USERS,
        active_window=timedelta(days=settings.FUNNEL_ACTIVE_WINDOW_DAYS),
        regular_weeks=settings.FUNNEL_REGULAR_WEEKS,
    )


def _record_login(event: ProductEvent) -> None:
    if event.company_id is None or event.user_id is None:
        return
    activity, created = CompanyUserActivity.objects.get_or_create(
        company_id=event.company_id,
        user_id=event.user_id,
        defaults={
            "first_login_at": event.occurred_at,
            "last_login_at": event.occurred_at,
            "last_platform": event.platform or "",
        },
    )
    if created:
        return
    CompanyUserActivity.objects.filter(pk=activity.pk).update(
        first_login_at=Least(F("first_login_at"), event.occurred_at)
    )
    CompanyUserActivity.objects.filter(pk=activity.pk, last_login_at__lt=event.occurred_at).update(
        last_login_at=event.occurred_at, last_platform=event.platform or ""
    )


def _update_company(company_id: UUID, funnel: FunnelRules) -> None:
    logins = CompanyUserActivity.objects.filter(company_id=company_id).values_list(
        "first_login_at", flat=True
    )
    steps = [
        CompletedStep(user_id, occurred_at)
        for user_id, occurred_at in ProductEvent.objects.filter(
            company_id=company_id,
            type=EventType.SCENARIO_STEP,
            data__status=StepStatus.COMPLETED,
            user_id__isnull=False,
        ).values_list("user_id", "occurred_at")
        if user_id is not None
    ]
    stored = {
        Stage(stage): reached_at
        for stage, reached_at in CompanyStage.objects.filter(company_id=company_id).values_list(
            "stage", "reached_at"
        )
    }
    for stage, reached_at in merged(stored, stage_dates(logins, steps, funnel)).items():
        if stage in stored:
            CompanyStage.objects.filter(
                company_id=company_id, stage=stage, source=CompanyStage.Source.EVENTS
            ).update(reached_at=Least(F("reached_at"), reached_at))
        else:
            CompanyStage.objects.get_or_create(
                company_id=company_id,
                stage=stage,
                defaults={"reached_at": reached_at, "source": CompanyStage.Source.EVENTS},
            )


def update_stages() -> int | None:
    """Учесть события, пришедшие с прошлого пересчёта; вернуть, сколько компаний пересчитано.

    ``None`` — пересчёт уже идёт в другом процессе, этот запуск пропущен.
    """
    funnel = rules()
    with transaction.atomic():
        with connection.cursor() as db:
            db.execute("SELECT pg_try_advisory_xact_lock(%s)", [_LOCK_KEY])
            if not db.fetchone()[0]:
                return None
        cursor = FunnelCursor.objects.filter(pk=1).first()
        fresh = ProductEvent.objects.order_by("received_at")
        if cursor is not None:
            fresh = fresh.filter(received_at__gte=cursor.received_until - OVERLAP)
        companies: set[UUID] = set()
        until = None
        for event in fresh.only(*_FIELDS).iterator(chunk_size=2000):
            if event.type == EventType.USER_LOGIN:
                _record_login(event)
            if event.company_id is not None:
                companies.add(event.company_id)
            until = event.received_at
        for company_id in sorted(companies):
            _update_company(company_id, funnel)
        if until is not None and (cursor is None or until > cursor.received_until):
            FunnelCursor.objects.update_or_create(pk=1, defaults={"received_until": until})
    return len(companies)


def stage_dates_for(companies: Iterable[ClientCompany]) -> dict[UUID, dict[Stage, datetime]]:
    """Даты этапов нескольких компаний одним запросом: из таблицы и дата создания в Core."""
    found = {company.pk: {Stage.SPACE_READY: company.core_created_at} for company in companies}
    rows = CompanyStage.objects.filter(company_id__in=found).values_list(
        "company_id", "stage", "reached_at"
    )
    for company_id, stage, reached_at in rows:
        found[company_id][Stage(stage)] = reached_at
    return found


def company_stage_dates(company: ClientCompany) -> dict[Stage, datetime]:
    """Все известные даты этапов компании: из таблицы этапов и дата создания в Core."""
    return stage_dates_for([company])[company.pk]
