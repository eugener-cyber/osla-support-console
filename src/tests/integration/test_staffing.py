"""Закрепления компаний и замещения руководителя (#128, ADR-0002)."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone

from support import staffing as ops
from support.applications import candidates
from support.models import AuditEntry, CompanyAssignment, Substitution, Ticket
from support.scope import application_filter, scope_for
from support.services.tickets import CLOSE_REASONS
from support.services.visibility import StaffRole, can_see
from support.staff_admin import StaffRuleError, role_blockers
from support.tickets import assignee_for
from tests.integration.test_application_link import free, owner_of
from tests.integration.test_applications_service import company_of, staff
from tests.integration.test_contacts import member

pytestmark = pytest.mark.django_db

DAY = timedelta(days=1)


def audit(action: str) -> list[AuditEntry]:
    return list(AuditEntry.objects.filter(action=action).order_by("seq"))


# --- закрепление и передача ---


def test_lead_assigns_a_free_company_from_now() -> None:
    lead, am = staff(StaffRole.LEAD), staff()
    company = free()
    result = ops.assign_company(lead, company.id, am.pk)
    assert result.moved_tickets == 0 and owner_of(company) == am
    assert result.assignment.starts_at <= timezone.now()
    [entry] = audit("assignment_changed")
    assert entry.actor_id == lead.pk and entry.company_id == company.id


def test_transfer_closes_the_old_assignment_and_moves_open_tickets() -> None:
    lead, old, new = staff(StaffRole.LEAD), staff(), staff()
    company = company_of(old)
    user = member(company)
    open_ticket = Ticket.objects.create(company=company, author=user, subject="a",
                                        type="technical", assignee=old)  # fmt: skip
    closed = Ticket.objects.create(company=company, author=user, subject="b", type="technical",
                                   assignee=old, status="closed", close_reason=CLOSE_REASONS[0],
                                   resolved_at=timezone.now())  # fmt: skip

    result = ops.assign_company(lead, company.id, new.pk)

    assert result.moved_tickets == 1 and owner_of(company) == new
    assert {t.pk: t.assignee for t in Ticket.objects.all()} == {open_ticket.pk: new, closed.pk: old}
    [moved] = audit("ticket_changed")
    assert moved.details == {"assignee": str(new.pk), "from": str(old.pk), "reason": "transfer"}
    previous = CompanyAssignment.objects.get(company_id=company.id, operator=old)
    assert previous.ends_at is not None
    assert len(audit("assignment_changed")) == 3  # создание в тесте, закрытие, новое


def test_assign_rules() -> None:
    lead, am = staff(StaffRole.LEAD), staff()
    company = company_of(am)
    with pytest.raises(StaffRuleError, match="уже закреплена"):
        ops.assign_company(lead, company.id, am.pk)
    with pytest.raises(StaffRuleError, match="не найдена"):
        ops.assign_company(lead, uuid4(), am.pk)
    for target in (staff(StaffRole.ENGINEER), staff(is_blocked=True)):
        with pytest.raises(StaffRuleError, match="действующий аккаунт-менеджер"):
            ops.assign_company(lead, company.id, target.pk)
    planned = free(inn=None)
    CompanyAssignment.objects.create(company_id=planned.id, operator=am,
                                     starts_at=timezone.now() + DAY)  # fmt: skip
    with pytest.raises(StaffRuleError, match="запланировано"):
        ops.assign_company(lead, planned.id, staff().pk)


@pytest.mark.parametrize("role", [StaffRole.OPERATOR, StaffRole.ADMIN, StaffRole.ENGINEER])
def test_only_an_active_lead_manages(role: StaffRole) -> None:
    actor = staff(role)
    with pytest.raises(ops.NotLeadError):
        ops.assign_company(actor, free().id, staff().pk)
    blocked = staff(StaffRole.LEAD, is_blocked=True)
    with pytest.raises(ops.NotLeadError):
        ops.create_substitution(blocked, staff().pk, staff().pk, timezone.now(),
                                timezone.now() + DAY)  # fmt: skip


# --- замещения ---


def test_lead_creates_a_future_substitution() -> None:
    lead, absent, substitute = staff(StaffRole.LEAD), staff(), staff()
    start = timezone.now() + DAY
    made = ops.create_substitution(lead, absent.pk, substitute.pk, start, start + DAY)
    assert (made.absent, made.substitute, made.cancelled_at) == (absent, substitute, None)
    [entry] = audit("substitution_changed")
    assert entry.actor_id == lead.pk


def test_substitution_rules() -> None:
    lead, a, b = staff(StaffRole.LEAD), staff(), staff()
    now = timezone.now()
    cases = [
        ((a, a, now, now + DAY), "сам себя"),
        ((a, b, now + DAY, now), "позже начала"),
        ((a, b, now - DAY, now + DAY), "задним числом"),
        ((a, staff(StaffRole.ENGINEER), now, now + DAY), "той же роли"),
        ((staff(StaffRole.ENGINEER), a, now, now + DAY), "той же роли"),
        ((staff(StaffRole.COMMERCIAL), a, now, now + DAY), "той же роли"),
        ((lead, staff(StaffRole.LEAD), now, now + DAY), "аккаунт-менеджеры, инженеры и коммерческие"),
        ((staff(StaffRole.ENGINEER), staff(StaffRole.ENGINEER, is_blocked=True), now, now + DAY),
         "действующий сотрудник"),
    ]  # fmt: skip
    for (absent, substitute, start, end), message in cases:
        with pytest.raises(StaffRuleError, match=message):
            ops.create_substitution(lead, absent.pk, substitute.pk, start, end)


@pytest.mark.parametrize("role", [StaffRole.ENGINEER, StaffRole.COMMERCIAL])
def test_same_role_substitutes_each_other(role: StaffRole) -> None:
    lead, absent, substitute = staff(StaffRole.LEAD), staff(role), staff(role)
    now = timezone.now()

    made = ops.create_substitution(lead, absent.pk, substitute.pk, now, now + DAY)

    assert (made.absent, made.substitute) == (absent, substitute)


def test_overlaps_are_refused_in_every_order() -> None:
    lead, a, b, c = staff(StaffRole.LEAD), staff(), staff(), staff()
    start = timezone.now() + DAY
    ops.create_substitution(lead, a.pk, b.pk, start, start + 3 * DAY)  # B замещает A
    with pytest.raises(StaffRuleError, match="уже есть замещение"):
        ops.create_substitution(lead, a.pk, c.pk, start + DAY, start + 2 * DAY)
    with pytest.raises(StaffRuleError, match="Замещающий сам отсутствует"):
        ops.create_substitution(lead, c.pk, a.pk, start + DAY, start + 2 * DAY)
    # Обратный порядок (ревью плана #128): отпуск B, пока B замещает A, — клиенты A без присмотра.
    with pytest.raises(StaffRuleError, match="сам замещает другого"):
        ops.create_substitution(lead, b.pk, c.pk, start + DAY, start + 2 * DAY)
    # Непересекающиеся даты — можно.
    after = start + 3 * DAY
    assert ops.create_substitution(lead, b.pk, c.pk, after, after + DAY).pk


def test_end_running_and_cancel_future_substitutions() -> None:
    lead, a, b = staff(StaffRole.LEAD), staff(), staff()
    now = timezone.now()
    running = Substitution.objects.create(absent=a, substitute=b, starts_at=now - DAY,
                                          ends_at=now + DAY)  # fmt: skip
    ended = ops.end_substitution(lead, running.pk)
    assert ended.cancelled_at is None and ended.ends_at <= timezone.now()

    future = ops.create_substitution(lead, a.pk, b.pk, now + DAY, now + 2 * DAY)
    cancelled = ops.end_substitution(lead, future.pk)
    assert cancelled.cancelled_at is not None and cancelled.ends_at == now + 2 * DAY
    # Отменённое не мешает новому на те же даты.
    assert ops.create_substitution(lead, a.pk, b.pk, now + DAY, now + 2 * DAY).pk
    for done in (ended, cancelled):
        with pytest.raises(StaffRuleError, match="закончилось или отменено"):
            ops.end_substitution(lead, done.pk)


def test_substitution_starting_exactly_now_is_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    lead, a, b = staff(StaffRole.LEAD), staff(), staff()
    moment = timezone.now() + DAY
    made = ops.create_substitution(lead, a.pk, b.pk, moment, moment + DAY)
    monkeypatch.setattr("support.staffing.timezone.now", lambda: moment)
    ended = ops.end_substitution(lead, made.pk)
    assert ended.cancelled_at == moment and ended.ends_at == moment + DAY


# --- отменённые замещения нигде не учитываются ---


def test_cancelled_substitution_is_ignored_everywhere() -> None:
    lead, absent, substitute = staff(StaffRole.LEAD), staff(), staff()
    company = company_of(absent)
    now = timezone.now()
    live = Substitution.objects.create(absent=absent, substitute=substitute,
                                       starts_at=now - DAY, ends_at=now + DAY)  # fmt: skip
    assert can_see(scope_for(substitute, now), company.id)
    assert assignee_for(company.id, now) == substitute
    assert absent.pk not in {c.id for c in candidates(now)}
    assert role_blockers(absent, now, set()) == ["закрепления компаний: 1", "замещения: 1"]
    assert application_filter(substitute, now) is not None

    # Та же картина с отменённым замещением — как будто его нет. Отменить можно только до начала,
    # поэтому отменённое делаем будущим и смотрим на момент внутри его периода.
    ops.end_substitution(lead, live.pk)
    later = now + 2 * DAY
    future = ops.create_substitution(lead, absent.pk, substitute.pk, later, later + DAY)
    inside = later + timedelta(hours=1)
    assert can_see(scope_for(substitute, inside), company.id)
    assert assignee_for(company.id, inside) == substitute
    ops.end_substitution(lead, future.pk)

    assert not can_see(scope_for(substitute, inside), company.id)
    assert assignee_for(company.id, inside) == absent
    assert absent.pk in {c.id for c in candidates(inside)}
    assert role_blockers(absent, inside, set()) == ["закрепления компаний: 1"]
    q = application_filter(substitute, inside)
    assert q is not None and str(absent.pk) not in str(q)


def test_database_refuses_cancelling_after_start() -> None:
    from django.core.exceptions import ValidationError

    a, b = staff(), staff()
    now = timezone.now()
    with pytest.raises(ValidationError, match="substitution_cancelled_before_start"):
        Substitution.objects.create(absent=a, substitute=b, starts_at=now - DAY, ends_at=now + DAY,
                                    cancelled_at=now)  # fmt: skip
