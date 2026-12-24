"""Сотрудники, ограничения БД, область видимости и доступ к данным компаний (ADR-0002)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from support.models import CompanyAssignment, Escalation, StaffMember, Substitution
from support.scope import ensure_visible, filter_by_scope, scope_for
from support.services.visibility import ALL_COMPANIES, NOTHING, StaffRole

pytestmark = pytest.mark.django_db

HOUR = timedelta(hours=1)
MakeStaff = Callable[..., StaffMember]


@pytest.fixture
def now() -> datetime:
    return timezone.now()


@pytest.fixture
def make_staff() -> MakeStaff:
    def make(role: StaffRole = StaffRole.OPERATOR, **extra: Any) -> StaffMember:
        uid = uuid4().hex[:8]
        return StaffMember.objects.create(
            full_name=f"Сотрудник {uid}", yandex_login=f"{uid}@osla.example", role=role, **extra
        )

    return make


def bulk(model: type[Any], **fields: Any) -> None:
    """Сохранить мимо ``full_clean`` и журнала: проверяем ограничения самой БД."""
    with transaction.atomic():
        models.Model.save(model(**fields))


# --- сотрудники -----------------------------------------------------------------------------


def test_blocked_flag_and_date_go_together(make_staff: MakeStaff, now: datetime) -> None:
    assert make_staff(is_blocked=True, blocked_at=now).is_blocked
    with pytest.raises(ValidationError):
        make_staff(is_blocked=True)
    with pytest.raises(IntegrityError):
        bulk(StaffMember, full_name="x", yandex_login="x@osla.example", role="lead", blocked_at=now)


def test_yandex_login_and_uid_are_unique(make_staff: MakeStaff) -> None:
    first = make_staff(yandex_uid="1001")
    with pytest.raises(ValidationError):
        make_staff(yandex_uid="1001")
    with pytest.raises(ValidationError):
        StaffMember.objects.create(full_name="x", yandex_login=first.yandex_login, role="lead")


def test_staff_member_acts_as_authenticated_request_user(make_staff: MakeStaff) -> None:
    lead = make_staff(StaffRole.LEAD)

    assert lead.is_authenticated is True
    assert str(lead) == f"{lead.full_name} (lead)"


def test_unknown_role_is_rejected() -> None:
    with pytest.raises(ValidationError):
        StaffMember.objects.create(full_name="x", yandex_login="r@osla.example", role="superuser")


# --- закрепления ----------------------------------------------------------------------------


def test_company_has_one_operator_at_a_time(make_staff: MakeStaff, now: datetime) -> None:
    company = uuid4()
    CompanyAssignment.objects.create(company_id=company, operator=make_staff(), starts_at=now)

    with pytest.raises(ValidationError):
        CompanyAssignment.objects.create(company_id=company, operator=make_staff(), starts_at=now)
    with pytest.raises(IntegrityError):
        bulk(CompanyAssignment, company_id=company, operator=make_staff(), starts_at=now + HOUR)


def test_overlapping_fixed_term_assignments_are_rejected(
    make_staff: MakeStaff, now: datetime
) -> None:
    company = uuid4()
    CompanyAssignment.objects.create(
        company_id=company, operator=make_staff(), starts_at=now, ends_at=now + 2 * HOUR
    )

    with pytest.raises(IntegrityError):
        bulk(
            CompanyAssignment,
            company_id=company,
            operator=make_staff(),
            starts_at=now + HOUR,
            ends_at=now + 3 * HOUR,
        )


def test_back_to_back_assignments_and_other_companies_are_allowed(
    make_staff: MakeStaff, now: datetime
) -> None:
    company, operator = uuid4(), make_staff()
    CompanyAssignment.objects.create(
        company_id=company, operator=operator, starts_at=now - HOUR, ends_at=now
    )
    CompanyAssignment.objects.create(company_id=company, operator=make_staff(), starts_at=now)
    CompanyAssignment.objects.create(company_id=uuid4(), operator=operator, starts_at=now - HOUR)

    assert CompanyAssignment.objects.count() == 3


def test_empty_assignment_period_is_rejected(make_staff: MakeStaff, now: datetime) -> None:
    with pytest.raises(IntegrityError):
        bulk(
            CompanyAssignment, company_id=uuid4(), operator=make_staff(), starts_at=now, ends_at=now
        )


@pytest.mark.parametrize("role", [r for r in StaffRole if r is not StaffRole.OPERATOR])
def test_only_operator_can_be_assigned(
    make_staff: MakeStaff, now: datetime, role: StaffRole
) -> None:
    with pytest.raises(ValidationError, match="аккаунт-менеджером"):
        CompanyAssignment.objects.create(
            company_id=uuid4(), operator=make_staff(role), starts_at=now
        )


# --- замещения ------------------------------------------------------------------------------


def test_substitution_rules(make_staff: MakeStaff, now: datetime) -> None:
    absent, sub = make_staff(), make_staff()
    Substitution.objects.create(absent=absent, substitute=sub, starts_at=now, ends_at=now + HOUR)

    with pytest.raises(IntegrityError):  # второй замещающий на тот же период
        bulk(
            Substitution, absent=absent, substitute=make_staff(), starts_at=now, ends_at=now + HOUR
        )
    with pytest.raises(IntegrityError):  # сам себя
        bulk(Substitution, absent=sub, substitute=sub, starts_at=now, ends_at=now + HOUR)
    with pytest.raises(IntegrityError):  # пустой период
        bulk(Substitution, absent=sub, substitute=absent, starts_at=now, ends_at=now)


@pytest.mark.parametrize("side", ["absent", "substitute"])
def test_substitution_only_between_operators(
    make_staff: MakeStaff, now: datetime, side: str
) -> None:
    people = {"absent": make_staff(), "substitute": make_staff()}
    people[side] = make_staff(StaffRole.LEAD)

    with pytest.raises(ValidationError, match="аккаунт-менеджеры, инженеры и коммерческие"):
        Substitution.objects.create(**people, starts_at=now, ends_at=now + HOUR)


@pytest.mark.parametrize("side", ["absent", "substitute"])
def test_substitution_within_one_role(make_staff: MakeStaff, now: datetime, side: str) -> None:
    people = {"absent": make_staff(), "substitute": make_staff()}
    people[side] = make_staff(StaffRole.ENGINEER)

    with pytest.raises(ValidationError, match="той же роли"):
        Substitution.objects.create(**people, starts_at=now, ends_at=now + HOUR)


def test_engineers_may_substitute_each_other(make_staff: MakeStaff, now: datetime) -> None:
    pair = {"absent": make_staff(StaffRole.ENGINEER), "substitute": make_staff(StaffRole.ENGINEER)}

    assert Substitution.objects.create(**pair, starts_at=now, ends_at=now + HOUR).pk


# --- эскалации ------------------------------------------------------------------------------


def test_escalation_rules(make_staff: MakeStaff, now: datetime) -> None:
    engineer, operator = make_staff(StaffRole.ENGINEER), make_staff()
    fields = dict(company_id=uuid4(), engineer=engineer, opened_by=operator, opened_at=now)

    Escalation.objects.create(**fields, due_at=now + HOUR)
    with pytest.raises(IntegrityError):
        bulk(Escalation, **fields, due_at=now)
    with pytest.raises(IntegrityError):
        bulk(Escalation, **fields, due_at=now + HOUR, closed_at=now - HOUR)
    with pytest.raises(ValidationError, match="L3"):
        Escalation.objects.create(**{**fields, "engineer": operator}, due_at=now + HOUR)


# --- область видимости из БД ----------------------------------------------------------------


def test_scope_for_operator_with_substitution(make_staff: MakeStaff, now: datetime) -> None:
    me, absent, other = make_staff(), make_staff(), make_staff()
    mine, theirs, foreign, old = uuid4(), uuid4(), uuid4(), uuid4()
    CompanyAssignment.objects.create(company_id=mine, operator=me, starts_at=now - HOUR)
    CompanyAssignment.objects.create(company_id=theirs, operator=absent, starts_at=now - HOUR)
    CompanyAssignment.objects.create(company_id=foreign, operator=other, starts_at=now - HOUR)
    CompanyAssignment.objects.create(
        company_id=old, operator=me, starts_at=now - 2 * HOUR, ends_at=now - HOUR
    )
    Substitution.objects.create(
        absent=absent, substitute=me, starts_at=now - HOUR, ends_at=now + HOUR
    )
    Substitution.objects.create(  # закончилось — не даёт компаний other
        absent=other, substitute=me, starts_at=now - 2 * HOUR, ends_at=now - HOUR
    )

    assert scope_for(me, now) == frozenset({mine, theirs})


def test_scope_for_engineer(make_staff: MakeStaff, now: datetime) -> None:
    me, operator = make_staff(StaffRole.ENGINEER), make_staff()
    open_one, overdue, closed = uuid4(), uuid4(), uuid4()
    base = dict(engineer=me, opened_by=operator, opened_at=now - 2 * HOUR)
    Escalation.objects.create(company_id=open_one, due_at=now + HOUR, **base)
    Escalation.objects.create(company_id=overdue, due_at=now - HOUR, **base)
    Escalation.objects.create(company_id=closed, due_at=now + HOUR, closed_at=now - HOUR, **base)

    assert scope_for(me, now) == frozenset({open_one})


def test_scope_for_lead_and_non_staff(make_staff: MakeStaff, now: datetime) -> None:
    assert scope_for(make_staff(StaffRole.LEAD), now) is ALL_COMPANIES
    assert scope_for(make_staff(StaffRole.LEAD, is_blocked=True, blocked_at=now), now) == NOTHING
    assert scope_for(None, now) == NOTHING


def test_filter_by_scope(make_staff: MakeStaff, now: datetime) -> None:
    a, b = uuid4(), uuid4()
    for company in (a, b):
        CompanyAssignment.objects.create(company_id=company, operator=make_staff(), starts_at=now)
    rows = CompanyAssignment.objects.all()

    assert filter_by_scope(rows, ALL_COMPANIES).count() == 2
    assert list(filter_by_scope(rows, frozenset({a})).values_list("company_id", flat=True)) == [a]
    assert filter_by_scope(rows, NOTHING).count() == 0


def test_ensure_visible_answers_404_for_foreign_company() -> None:
    from django.http import Http404

    company = uuid4()
    ensure_visible(frozenset({company}), company)
    with pytest.raises(Http404):
        ensure_visible(frozenset({company}), uuid4())


# --- доступ через API (IDOR) ----------------------------------------------------------------

urls = pytest.mark.urls("tests.integration.staff_urls")


def get(client: APIClient, company: UUID) -> int:
    return client.get(f"/companies/{company}/").status_code


def as_staff(member: StaffMember) -> APIClient:
    client = APIClient()
    # Сотрудник — не пользователь django.contrib.auth; DRF принимает любой объект (ADR-0002).
    client.force_authenticate(user=member)  # type: ignore[arg-type]
    return client


@urls
def test_operator_sees_own_company_and_gets_404_for_foreign(
    make_staff: MakeStaff, now: datetime
) -> None:
    me = make_staff()
    mine = uuid4()
    CompanyAssignment.objects.create(company_id=mine, operator=me, starts_at=now - HOUR)
    CompanyAssignment.objects.create(
        company_id=(foreign := uuid4()), operator=make_staff(), starts_at=now - HOUR
    )
    client = as_staff(me)

    assert get(client, mine) == 200
    assert get(client, foreign) == 404
    assert get(client, uuid4()) == 404  # несуществующая — тот же ответ


@urls
def test_engineer_sees_only_escalated_company(make_staff: MakeStaff, now: datetime) -> None:
    me = make_staff(StaffRole.ENGINEER)
    company = uuid4()
    Escalation.objects.create(
        company_id=company,
        engineer=me,
        opened_by=make_staff(),
        opened_at=now - HOUR,
        due_at=now + HOUR,
    )
    client = as_staff(me)

    assert get(client, company) == 200
    assert get(client, uuid4()) == 404


@urls
@pytest.mark.parametrize("role", [StaffRole.ADMIN, StaffRole.AUDITOR])
def test_admin_and_auditor_get_404_for_any_company(make_staff: MakeStaff, role: StaffRole) -> None:
    assert get(as_staff(make_staff(role)), uuid4()) == 404


@urls
def test_lead_sees_any_company(make_staff: MakeStaff) -> None:
    assert get(as_staff(make_staff(StaffRole.LEAD)), uuid4()) == 200


@urls
def test_staff_blocked_after_login_loses_access_on_next_request(
    make_staff: MakeStaff, now: datetime
) -> None:
    lead = make_staff(StaffRole.LEAD)
    client = as_staff(lead)  # в «сессии» остаётся объект до блокировки
    assert get(client, uuid4()) == 200

    blocked = StaffMember.objects.get(pk=lead.pk)
    blocked.is_blocked, blocked.blocked_at = True, now
    blocked.save()

    assert get(client, uuid4()) == 403


@urls
def test_asu_jwt_without_console_session_is_401(make_staff: MakeStaff) -> None:
    token = AccessToken()
    token["user_id"] = str(uuid4())
    token["company_id"] = str(uuid4())
    client = APIClient()

    response = client.get(f"/companies/{uuid4()}/", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


@urls
def test_request_without_token_is_401() -> None:
    assert get(APIClient(), uuid4()) == 401


@urls
def test_probes_stay_open_with_deny_by_default() -> None:
    client = APIClient()

    assert client.get("/health/").status_code == 200
    assert client.get("/ready/").status_code == 200
