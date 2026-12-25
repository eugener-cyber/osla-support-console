"""Пересчёт дат этапов по событиям и чтение дат для портфеля (ADR-0012)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from django.db import connection

from support.funnel import stages
from support.funnel.stages import (
    company_stage_dates,
    stage_by_number,
    update_stages,
)
from support.locks import FUNNEL_LOCK
from support.models import (
    ClientCompany,
    CompanyStage,
    CompanyUserActivity,
    FunnelCursor,
    ProductEvent,
)
from support.services.funnel import Stage
from support.tasks import update_company_stages_task

pytestmark = pytest.mark.django_db

T0 = datetime(2026, 12, 7, 9, tzinfo=UTC)
COMPANY, OTHER = uuid4(), uuid4()
A, B, C = uuid4(), uuid4(), uuid4()


def at(hours: float) -> datetime:
    return T0 + timedelta(hours=hours)


def event(type_: str, user: UUID, hours: float, company: UUID = COMPANY, **data: Any) -> None:
    ProductEvent.objects.create(
        event_id=uuid4(), type=type_, occurred_at=at(hours), company_id=company, user_id=user,
        platform=data.pop("platform", None), data=data,
    )  # fmt: skip


def login(user: UUID, hours: float, platform: str = "web", company: UUID = COMPANY) -> None:
    event("user_login", user, hours, company, platform=platform)


def step(user: UUID, hours: float, status: str = "completed") -> None:
    event("scenario_step", user, hours, scenario="disk", step="upload_file", status=status)


def stored(company: UUID = COMPANY) -> dict[Stage, datetime]:
    rows = CompanyStage.objects.filter(company_id=company).values_list("stage", "reached_at")
    return {Stage(stage): reached_at for stage, reached_at in rows}


def received(hours_ago: float) -> None:
    """Сдвинуть время приёма всех событий в прошлое."""
    moment = datetime.now(UTC) - timedelta(hours=hours_ago)
    ProductEvent.objects.update(received_at=moment)


def test_logins_and_steps_become_stage_dates() -> None:
    login(A, 0)
    step(A, 1, status="started")
    step(A, 2)
    login(B, 3, company=OTHER)

    assert update_stages() == 2

    assert stored() == {Stage.ADMIN_LOGGED_IN: at(0), Stage.FIRST_VALUE: at(2)}
    assert stored(OTHER) == {Stage.ADMIN_LOGGED_IN: at(3)}
    assert set(CompanyStage.objects.values_list("source", flat=True)) == {"events"}


def test_activity_keeps_first_and_last_login_with_its_platform() -> None:
    login(A, 5, "web")
    login(A, 1, "mobile")
    login(A, 9, "mobile")
    login(A, 7, "web")

    update_stages()

    activity = CompanyUserActivity.objects.get(company_id=COMPANY, user_id=A)
    assert (activity.first_login_at, activity.last_login_at, activity.last_platform) == (
        at(1), at(9), "mobile")  # fmt: skip


def test_team_connected_survives_deleted_login_events() -> None:
    # Ревью плана #84, п. 1: первый вход старше срока хранения событий.
    login(A, 0)
    update_stages()
    ProductEvent.objects.all().delete()
    login(B, 2000)
    login(C, 2001)

    update_stages()

    assert stored()[Stage.TEAM_CONNECTED] == at(2001)
    assert stored()[Stage.ADMIN_LOGGED_IN] == at(0)


def test_rerun_without_new_events_changes_nothing() -> None:
    login(A, 0)
    update_stages()
    received(1)
    cursor = FunnelCursor.objects.get()

    assert update_stages() == 0

    assert FunnelCursor.objects.get().received_until == cursor.received_until


def test_events_within_the_overlap_are_counted_again_safely() -> None:
    login(A, 0)
    update_stages()

    assert update_stages() == 1
    assert stored() == {Stage.ADMIN_LOGGED_IN: at(0)}


def test_late_event_moves_an_automatic_date_earlier_but_never_later() -> None:
    step(A, 5)
    update_stages()
    received(1)
    step(B, 3)
    step(C, 8)

    update_stages()

    assert stored()[Stage.FIRST_VALUE] == at(3)


def test_recount_only_touches_companies_with_new_events() -> None:
    login(A, 0, company=OTHER)
    update_stages()
    received(1)
    CompanyStage.objects.filter(company_id=OTHER).delete()
    login(B, 1)

    assert update_stages() == 1
    assert stored(OTHER) == {}


def test_manual_mark_is_never_changed_by_the_recount() -> None:
    CompanyStage.objects.create(
        company_id=COMPANY, stage=Stage.ADMIN_LOGGED_IN, reached_at=at(10), source="manual"
    )
    login(A, 0)

    update_stages()

    assert stored()[Stage.ADMIN_LOGGED_IN] == at(10)


def test_events_without_company_or_user_are_skipped() -> None:
    ProductEvent.objects.create(
        event_id=uuid4(), type="user_login", occurred_at=at(0), platform="web", data={}
    )
    event("user_login", None, 0, platform="web")  # type: ignore[arg-type]

    assert update_stages() == 1
    assert not CompanyUserActivity.objects.exists()


def test_a_running_recount_makes_the_second_one_skip() -> None:
    other = connection.copy()
    try:
        with other.cursor() as db:
            db.execute("SELECT pg_advisory_lock(%s)", [FUNNEL_LOCK])
        login(A, 0)
        with connection.cursor() as db:
            # Замок держит сам тест: пересчёт, который ждёт, а не пропускает, упадёт, а не повиснет.
            db.execute("SET LOCAL lock_timeout = '2s'")

        assert update_stages() is None
        assert not CompanyStage.objects.exists()
    finally:
        with other.cursor() as db:
            db.execute("SELECT pg_advisory_unlock(%s)", [FUNNEL_LOCK])
        other.close()


def test_task_runs_the_recount() -> None:
    login(A, 0)

    assert update_company_stages_task() == 1


def test_new_company_without_events_is_on_space_ready() -> None:
    # Ревью плана #84, п. 3: этап 3 — дата создания в Core, а не событие.
    company = ClientCompany.objects.create(
        id=COMPANY, name="Новая", type="CUSTOMER", core_created_at=at(-5), core_updated_at=at(-5)
    )
    CompanyStage.objects.create(
        company_id=COMPANY, stage=Stage.APPLICATION_SUBMITTED, reached_at=at(-48),
        source="manual",
    )  # fmt: skip

    assert company_stage_dates(company) == {
        Stage.APPLICATION_SUBMITTED: at(-48), Stage.SPACE_READY: at(-5)}  # fmt: skip


@pytest.mark.parametrize(
    ("number", "stage"),
    [(1, Stage.APPLICATION_SUBMITTED), (2, Stage.ORGANIZATION_VERIFIED),
     (9, Stage.REGULAR_WORK), (0, None), (10, None), (-1, None)],
)  # fmt: skip
def test_stage_numbers_are_one_based(number: int, stage: Stage | None) -> None:
    assert stage_by_number(number) == stage
