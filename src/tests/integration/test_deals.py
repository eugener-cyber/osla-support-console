"""Сделки CRM: правила, история, журнал, срок хранения (#193, ADR-0018). Данные придуманные."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from support import staff_admin
from support.deals import (
    NewDeal,
    anonymize_expired,
    create_deal,
    lose,
    move,
    open_deals_of,
    reassign,
    update_fields,
    without_active_owner,
)
from support.models import AuditAction, AuditEntry, Deal, DealEvent, StaffMember
from support.services.deals import (
    DealClosedError,
    DealRuleError,
    Pipeline,
    mask_email,
    mask_phone,
    phone_digits,
    stage_label,
)
from support.services.visibility import StaffRole
from support.tasks import anonymize_expired_deals_task

pytestmark = pytest.mark.django_db

CONTACT = {"contact_name": "Иван Петров", "contact_phone": "8 (900) 111-22-33",
           "contact_email": "ivan@example.test"}  # fmt: skip


def staff(role: StaffRole = StaffRole.SALES, **over: Any) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role}", role=role,
        yandex_login=f"{uuid4().hex[:8]}@osla.example", **over,
    )  # fmt: skip


def new(sales: StaffMember, **fields: Any) -> Deal:
    data = {"inn": "7701234567", "amount": "12499.00", "source": "Сайт"} | CONTACT | fields
    return create_deal(sales, NewDeal(Pipeline.WORKSPACE, "ООО «Пример»", data))


def changes() -> list[dict[str, Any]]:
    return [
        e.details
        for e in AuditEntry.objects.filter(action=AuditAction.DEAL_CHANGED).order_by("seq")
    ]


# --- правила без БД ---


def test_masks_and_phone_digits() -> None:
    assert phone_digits("8 (900) 111-22-33") == "79001112233"
    assert phone_digits("+7 900 111 22 33") == "79001112233"
    assert mask_phone("8 (900) 111-22-33") == "*** **-33"
    assert (mask_phone(""), mask_phone("+"), mask_email(""), mask_email("bad")) == (
        "",
        "***",
        "",
        "***",
    )
    assert mask_email("ivan@example.test") == "i***@example.test"
    assert stage_label(Pipeline.WORKSPACE, "onboarding") == "Подключение"


# --- создание и номер ---


def test_create_numbers_from_sequence_and_logs_without_contact() -> None:
    sales = staff()
    first, second = new(sales), new(sales)
    assert second.number == first.number + 1
    assert (first.stage, first.owner, first.phone_digits) == ("new", sales, "79001112233")
    assert first.amount == Decimal("12499.00")
    event = DealEvent.objects.get(deal=first)
    assert (event.kind, event.staff) == ("created", sales)
    text = str(changes())
    assert "Иван" not in text and "111-22-33" not in text and "ivan@" not in text
    assert str(first) == f"Сделка D-{first.number}"


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"inn": "123"}, "ИНН"),
        ({"amount": "-1"}, "отрицательной"),
        ({"contact_email": "не почта"}, "почт"),
        ({"bogus": "x"}, "Неизвестные поля"),
        ({"amount": "много"}, "число"),
    ],
)
def test_create_rejects_bad_fields(fields: dict[str, Any], message: str) -> None:
    with pytest.raises(DealRuleError, match=message):
        new(staff(), **fields)
    assert not Deal.objects.exists()


def test_create_needs_title_and_live_owner() -> None:
    sales = staff()
    with pytest.raises(DealRuleError, match="название"):
        create_deal(sales, NewDeal(Pipeline.SALES, "  "))
    for owner in (staff(StaffRole.OPERATOR), staff(is_blocked=True, blocked_at=timezone.now())):
        with pytest.raises(DealRuleError, match="Ответственный"):
            create_deal(sales, NewDeal(Pipeline.SALES, "Сделка"), owner_id=owner.pk)
    lead = staff(StaffRole.LEAD)
    assert create_deal(lead, NewDeal(Pipeline.SALES, "Сделка"), owner_id=sales.pk).owner == sales


# --- стадии ---


def test_move_forward_and_to_won_from_any_open_stage() -> None:
    sales = staff()
    deal = new(sales)
    deal = move(sales, deal.id, "verification")
    with pytest.raises(DealRuleError, match="Назад"):
        move(sales, deal.id, "qualification")
    with pytest.raises(DealRuleError, match="Назад"):
        move(sales, deal.id, "verification")
    with pytest.raises(DealRuleError, match="Нет такой"):
        move(sales, deal.id, "demo")
    with pytest.raises(DealRuleError, match="причиной"):
        move(sales, deal.id, "lost")
    deal = move(sales, deal.id, "won")
    assert deal.closed_at is not None
    with pytest.raises(DealClosedError, match="повторно"):
        move(sales, deal.id, "won")
    assert changes()[-1] == {"change": "stage", "from": "verification", "to": "won"}


def test_lose_needs_reason_and_text_and_closes_for_good() -> None:
    sales = staff()
    deal = new(sales)
    with pytest.raises(DealRuleError, match="справочника"):
        lose(sales, deal.id, "дорого", "текст")
    with pytest.raises(DealRuleError, match="пояснение"):
        lose(sales, deal.id, "commercial", "  ")
    deal = lose(sales, deal.id, "commercial", " Дорого для 6 человек ")
    assert (deal.stage, deal.loss_reason, deal.loss_text) == (
        "lost",
        "commercial",
        "Дорого для 6 человек",
    )
    assert "Дорого" not in str(changes())
    with pytest.raises(DealClosedError):
        lose(sales, deal.id, "commercial", "снова")
    with pytest.raises(DealClosedError):
        update_fields(sales, deal.id, {"title": "Новое"})
    with pytest.raises(DealClosedError):
        reassign(sales, deal.id, staff().pk)


def test_database_keeps_loss_and_closed_consistent() -> None:
    deal = new(staff())
    with pytest.raises(IntegrityError), transaction.atomic():
        Deal.objects.filter(pk=deal.pk).update(loss_reason="commercial")
    with pytest.raises(IntegrityError), transaction.atomic():
        Deal.objects.filter(pk=deal.pk).update(stage="won")


# --- правка и ответственный ---


def test_update_logs_only_changed_field_names() -> None:
    sales = staff()
    deal = new(sales)
    same = update_fields(sales, deal.id, {"title": "ООО «Пример»", "amount": "12499"})
    assert same.events.count() == 1
    deal = update_fields(sales, deal.id, {"contact_phone": "+7 900 999-00-11", "amount": None})
    assert (deal.phone_digits, deal.amount) == ("79009990011", None)
    assert changes()[-1] == {"change": "fields", "fields": ["amount", "contact_phone"]}
    with pytest.raises(DealRuleError, match="Неизвестные"):
        update_fields(sales, deal.id, {"owner": "x"})


def test_reassign_to_live_sales_or_lead() -> None:
    sales, other = staff(), staff()
    deal = new(sales)
    assert reassign(sales, deal.id, sales.pk).events.count() == 1
    deal = reassign(sales, deal.id, other.pk)
    assert deal.owner == other
    assert changes()[-1] == {"change": "owner", "from": str(sales.pk), "to": str(other.pk)}
    with pytest.raises(DealRuleError):
        reassign(other, deal.id, staff(StaffRole.ENGINEER).pk)


def test_blocked_owner_deals_wait_for_the_lead_and_can_be_reassigned() -> None:
    sales, lead = staff(), staff(StaffRole.LEAD)
    deal, done = new(sales), new(sales)
    move(sales, done.id, "won")
    assert list(without_active_owner()) == []
    staff_admin.set_blocked(staff(StaffRole.ADMIN), sales.pk, blocked=True)
    assert list(without_active_owner()) == [deal]
    reassign(lead, deal.id, lead.pk)
    assert list(without_active_owner()) == []


def test_role_change_refused_while_deals_are_open() -> None:
    admin, sales = staff(StaffRole.ADMIN), staff()
    new(sales)
    with pytest.raises(staff_admin.StaffRuleError, match="открытые сделки: 1"):
        staff_admin.update_staff(admin, sales.pk, staff_admin.StaffChanges(role=StaffRole.OPERATOR))
    assert open_deals_of(sales).count() == 1
    # Руководитель тоже может быть ответственным: переход sales ↔ lead сделкам не мешает.
    lead = staff_admin.update_staff(admin, sales.pk, staff_admin.StaffChanges(role=StaffRole.LEAD))
    assert lead.role == StaffRole.LEAD and open_deals_of(lead).count() == 1


# --- срок хранения ---


def test_lost_deals_lose_contact_after_retention(settings: Any) -> None:
    settings.DEAL_LOST_RETENTION_DAYS = 365
    sales = staff()
    now = timezone.now()
    old, fresh, won = new(sales), new(sales), new(sales)
    person = new(sales, inn="500100732259")
    lose(sales, person.id, "timing", "ИП", now=now - timedelta(days=400))
    lose(sales, old.id, "timing", "Перезвонить Ивану", now=now - timedelta(days=366))
    lose(sales, fresh.id, "timing", "позже", now=now - timedelta(days=10))
    move(sales, won.id, "won", now=now - timedelta(days=900))
    assert anonymize_expired(now) == 2
    old.refresh_from_db()
    person.refresh_from_db()
    assert (person.inn, old.inn) == ("", "7701234567")
    assert (
        old.contact_name,
        old.contact_phone,
        old.phone_digits,
        old.contact_email,
        old.loss_text,
    ) == ("",) * 5
    assert old.anonymized_at == now and old.title == "ООО «Пример»"
    assert old.events.filter(kind="anonymized").count() == 1
    won.refresh_from_db()
    assert won.contact_email == "ivan@example.test"
    entry = AuditEntry.objects.get(action=AuditAction.DEALS_ANONYMIZED)
    assert (entry.actor_id, entry.details) == (None, {"count": 2})
    assert anonymize_expired(now) == 0
    assert anonymize_expired_deals_task() == 0
