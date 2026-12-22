"""Автоперевод сделки на «Активирована» по этапу компании (#211). Данные придуманные."""

from __future__ import annotations

from typing import Any

import pytest
from django.utils import timezone
from pytest_mock import MockerFixture

from support.audit import SYSTEM, acting_as
from support.deals import (
    NewDeal,
    advance_activated_deals,
    create_deal,
    link_company,
    lose,
    move,
)
from support.models import AuditEntry, ClientCompany, CompanyStage, Deal, ModuleKey
from support.modules import toggle
from support.services.deals import Pipeline
from support.services.funnel import Stage
from support.services.visibility import StaffRole
from support.tasks import update_company_stages_task
from tests.integration.test_application_link import free
from tests.integration.test_deals import new, staff

pytestmark = pytest.mark.django_db

INN = "7701234567"


def activated(inn: str = INN, stage: Stage = Stage.ACTIVATED) -> ClientCompany:
    company = free(inn=inn)
    CompanyStage.objects.create(company_id=company.id, stage=stage, reached_at=timezone.now(),
                                source="events")  # fmt: skip
    return company


def linked(company: ClientCompany, stage: str = "new", **fields: Any) -> Deal:
    sales = staff()
    deal = new(sales, inn=company.inn, **fields)
    link_company(sales, deal.id, company.id)
    if stage != "new":
        move(sales, deal.id, stage)
    deal.refresh_from_db()
    return deal


def test_moves_open_workspace_deals_forward_once() -> None:
    company = activated()
    fresh, onboarding = linked(company), linked(company, "onboarding")
    already, later = linked(company, "activated"), linked(company, "purchase")

    assert advance_activated_deals() == 2
    assert advance_activated_deals() == 0  # повторный запуск — ничего

    stages = dict(Deal.objects.values_list("pk", "stage"))
    assert stages[fresh.pk] == stages[onboarding.pk] == "activated"
    assert (stages[already.pk], stages[later.pk]) == ("activated", "purchase")
    event = fresh.events.order_by("created_at").last()
    assert event is not None and event.staff is None
    assert event.details == {"from": "new", "to": "activated", "auto": "company_activated"}
    entry = AuditEntry.objects.filter(action="deal_changed", object_id=str(fresh.pk)).last()
    assert entry is not None and entry.details["auto"] == "company_activated"


def test_leaves_other_deals_alone() -> None:
    company = activated()
    sales = staff()
    other_pipeline = create_deal(sales, NewDeal(Pipeline.SALES, "ООО «Пример»", {"inn": INN}))
    link_company(sales, other_pipeline.id, company.id)
    unlinked = new(sales)
    lost = linked(company)
    lose(sales, lost.id, "timing", "позже")
    won = linked(company)
    move(sales, won.id, "won")
    early = linked(activated(inn="500100732259", stage=Stage.TEAM_CONNECTED))
    removed_company = activated(inn="7707083893")
    on_removed = linked(removed_company)
    removed_company.removed_at = timezone.now()
    with acting_as(SYSTEM):
        removed_company.save()

    assert advance_activated_deals() == 0
    for deal, stage in ((other_pipeline, "new"), (unlinked, "new"), (lost, "lost"),
                        (won, "won"), (early, "new"), (on_removed, "new")):  # fmt: skip
        deal.refresh_from_db()
        assert deal.stage == stage


def test_deal_linked_after_activation_moves_on_next_run() -> None:
    company = activated()
    assert advance_activated_deals() == 0
    deal = linked(company)
    assert advance_activated_deals() == 1
    deal.refresh_from_db()
    assert deal.stage == "activated"


def test_rechecks_after_lock(mocker: MockerFixture) -> None:
    """Сделку закрыли между выборкой и блокировкой — не трогаем (два запуска → одно событие)."""
    company = activated()
    deal = linked(company)
    real = Deal.objects.filter(pk=deal.pk)
    mocker.patch("support.deals._activated_deals", side_effect=[real, Deal.objects.none()])
    assert advance_activated_deals() == 0
    assert not deal.events.filter(details__auto="company_activated").exists()


def test_stage_task_moves_deals_only_with_module_on(mocker: MockerFixture) -> None:
    mocker.patch("support.funnel.stages.update_stages", return_value=1)
    company = activated()
    deal = linked(company)
    assert update_company_stages_task() == 1
    deal.refresh_from_db()
    assert deal.stage == "new"
    toggle(staff(StaffRole.ADMIN), ModuleKey.CRM, True)
    update_company_stages_task()
    deal.refresh_from_db()
    assert deal.stage == "activated"
