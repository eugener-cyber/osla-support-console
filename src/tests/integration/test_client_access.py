"""Доступ к клиентскому API из браузера и для пользователей, которых нет в копии Core (#305).

Без ``pytestmark``: тестам с потоками нужна база через ``allow_test_flush``.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from django.core.cache import cache
from django.db import connection, transaction
from rest_framework.test import APIClient

from support.core import on_demand
from support.locks import advisory_lock
from support.models import ClientCompany, ClientUser, CompanyMembership, StaffMember, Ticket
from support.services.visibility import StaffRole
from tests.integration.fake_core import FakeCore
from tests.integration.fake_core import company as core_company
from tests.integration.fake_core import membership as core_membership
from tests.integration.fake_core import organization
from tests.integration.fake_core import user as core_user
from tests.integration.test_client_tickets_api import (
    LIST,
    NEW,
    client_user,
    company,
    jwt_client,
)

APP = "https://app.osla.example"


@pytest.fixture
def core(monkeypatch: pytest.MonkeyPatch) -> FakeCore:
    fake = FakeCore()
    monkeypatch.setattr(on_demand, "CoreGateway", fake.gateway)
    return fake


def known(core: FakeCore, user: ClientUser, *companies: UUID, **over: Any) -> None:
    """Состояние пользователя копии, каким его сейчас отдаёт Core."""
    core.add("users", core_user(*map(str, companies), **over) | {"id": str(user.id)})


# --- доступ ---------------------------------------------------------------------------------


@pytest.mark.django_db
def test_new_user_of_a_new_company_opens_a_ticket(core: FakeCore) -> None:
    org = core.add("organizations", organization())
    home = core.add("companies", core_company(main_organization_id=org["id"]))
    person = core.add("users", core_user(home["id"]))
    client = jwt_client(person["id"], home["id"])

    assert client.get(LIST).status_code == 200
    assert client.post(LIST, NEW, format="json").status_code == 201

    ticket = Ticket.objects.get()
    assert (str(ticket.author_id), str(ticket.company_id)) == (person["id"], home["id"])
    assert ClientCompany.objects.get().inn == org["itn"]
    calls = len(core.requests)
    assert client.get(LIST).status_code == 200
    assert len(core.requests) == calls == 3  # действующий доступ в Core не ходит


@pytest.mark.django_db
def test_membership_added_after_the_copy(core: FakeCore) -> None:
    first, second = company(), company()
    user = client_user(first)
    known(core, user, first.id, second.id)

    assert jwt_client(user.id, second.id).get(LIST).status_code == 200


@pytest.mark.django_db
def test_membership_returned_after_removal(core: FakeCore) -> None:
    home = company()
    user = client_user(home)
    link = CompanyMembership.objects.get(user=user)
    CompanyMembership.objects.filter(id=link.id).update(removed_at=link.core_created_at)
    core.add(
        "users",
        core_user(company_users=[core_membership(str(home.id), id=str(link.id))])
        | {"id": str(user.id)},
    )

    assert jwt_client(user.id, home.id).get(LIST).status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("was", [{"is_blocked": True}, {"is_active": False}])
def test_user_unblocked_in_core(core: FakeCore, was: dict[str, bool]) -> None:
    home = company()
    user = client_user(home, **was)
    known(core, user, home.id)
    CompanyMembership.objects.all().delete()  # у Core свой id членства

    assert jwt_client(user.id, home.id).get(LIST).status_code == 200


@pytest.mark.django_db
def test_refusal_is_remembered_per_company(core: FakeCore) -> None:
    home, other = company(), company()
    user = client_user(None)
    known(core, user, home.id, is_blocked=True)
    client = jwt_client(user.id, home.id)

    assert [client.get(LIST).status_code for _ in range(3)] == [403, 403, 403]
    assert len(core.requests) == 1
    assert jwt_client(user.id, other.id).get(LIST).status_code == 403
    assert len(core.requests) == 2


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["anonymous", "staff", "no-company", "bad-id"])
def test_requests_without_a_client_identity_never_reach_core(core: FakeCore, who: str) -> None:
    client = APIClient()
    if who == "staff":
        client.force_authenticate(
            user=StaffMember.objects.create(  # type: ignore[arg-type]
                full_name="Оператор", yandex_login="op@osla.example", role=StaffRole.OPERATOR
            )
        )
    elif who == "no-company":
        client = jwt_client(uuid4(), None)
    elif who == "bad-id":
        client = jwt_client("not-a-uuid", uuid4())

    assert client.get(LIST).status_code in {401, 403}
    assert core.requests == []


@pytest.mark.django_db
def test_core_down_is_503_and_shared_by_everyone(core: FakeCore) -> None:
    core.fail = 500
    home = company()

    refused = jwt_client(uuid4(), home.id).get(LIST)

    assert refused.status_code == 503 and "повторите" in refused.json()["detail"]
    assert jwt_client(uuid4(), home.id).get(LIST).status_code == 503
    assert len(core.requests) == 1
    assert jwt_client(client_user(home).id, home.id).get(LIST).status_code == 200
    cache.delete(on_demand.DOWN_KEY)
    core.fail = None
    assert jwt_client(uuid4(), home.id).get(LIST).status_code == 403


@pytest.mark.django_db
def test_core_down_while_reading_the_company(core: FakeCore) -> None:
    core.fail = 500
    user = client_user(None)
    missing = uuid4()
    CompanyMembership.objects.create(
        company_id=missing,
        user=user,
        type="USER",
        core_created_at=user.core_created_at,
        core_updated_at=user.core_created_at,
    )

    response = jwt_client(user.id, missing).post(LIST, NEW, format="json")

    assert response.status_code == 503 and not Ticket.objects.exists()


@pytest.mark.django_db
def test_broken_answer_affects_only_that_user(core: FakeCore) -> None:
    home = core.add("companies", core_company())
    broken = core.add("users", core_user(home["id"], is_active="да"))
    fine = core.add("users", core_user(home["id"]))

    client = jwt_client(broken["id"], home["id"])
    assert [client.get(LIST).status_code for _ in range(2)] == [503, 503]
    assert len(core.requests) == 1
    assert jwt_client(fine["id"], home["id"]).get(LIST).status_code == 200


@pytest.mark.django_db
def test_budget_is_shared_by_all_core_calls(core: FakeCore) -> None:
    """Каждый вызов ограничен остатком общего срока: на компанию остаётся меньше, чем было."""
    org = core.add("organizations", organization())
    home = core.add("companies", core_company(main_organization_id=org["id"]))
    person = core.add("users", core_user(home["id"]))
    core.on_request = lambda _: time.sleep(0.1)

    response = jwt_client(person["id"], home["id"]).post(LIST, NEW, format="json")

    assert response.status_code == 201
    limits = [request.extensions["timeout"]["read"] for request in core.requests]
    assert len(limits) == 3
    for spent, limit in enumerate(limits):
        assert 0 < limit <= on_demand.BUDGET_SECONDS - spent * 0.1


@pytest.mark.django_db
def test_no_core_call_after_the_budget(core: FakeCore, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(on_demand, "BUDGET_SECONDS", 0)

    assert jwt_client(uuid4(), uuid4()).get(LIST).status_code == 503
    assert core.requests == []


def _get(user_id: str, company_id: str) -> int:
    try:
        return int(jwt_client(user_id, company_id).get(LIST).status_code)
    finally:
        connection.close()


@pytest.mark.parametrize(
    ("answer", "expected"), [("member", 200), ("stranger", 403), ("down", 503), ("broken", 503)]
)
def test_parallel_requests_make_one_core_call(
    restore_truncate_guard: None,
    allow_test_flush: None,
    core: FakeCore,
    answer: str,
    expected: int,
) -> None:
    home = str(uuid4())
    person = core.add("users", core_user(str(uuid4()) if answer == "stranger" else home))
    if answer == "broken":
        person["is_active"] = "да"
    core.fail = 500 if answer == "down" else None
    reading = threading.Event()

    def slow(_: Any) -> None:
        reading.set()
        time.sleep(0.5)

    core.on_request = slow
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(_get, person["id"], home)
        assert reading.wait(5)
        second = pool.submit(_get, person["id"], home)
        assert (first.result(10), second.result(10)) == (expected, expected)
    assert len(core.requests) == 1


def test_busy_lock_is_503_without_marking_core_down(
    restore_truncate_guard: None,
    allow_test_flush: None,
    core: FakeCore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(on_demand, "LOCK_SECONDS", 1)
    user_id = uuid4()
    with ThreadPoolExecutor(max_workers=1) as pool, transaction.atomic():
        advisory_lock("user", user_id)
        assert pool.submit(_get, str(user_id), str(uuid4())).result(10) == 503
    assert core.requests == [] and not cache.get(on_demand.DOWN_KEY)


# --- CORS -----------------------------------------------------------------------------------


@pytest.fixture
def app_origin(settings: Any) -> None:
    settings.CORS_ALLOWED_ORIGINS = (APP,)


def preflight(path: str, origin: str) -> Any:
    return APIClient().options(
        path,
        HTTP_ORIGIN=origin,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization,content-type",
    )


@pytest.mark.django_db
def test_preflight_from_the_app(app_origin: None) -> None:
    response = preflight(LIST, APP)

    assert response.status_code == 204
    assert response["Access-Control-Allow-Origin"] == APP
    assert response["Access-Control-Allow-Methods"] == "GET, POST, OPTIONS"
    assert response["Access-Control-Allow-Headers"] == "Authorization, Content-Type"
    assert "Origin" in response["Vary"]
    assert not response.has_header("Access-Control-Allow-Credentials")


@pytest.mark.django_db
def test_app_can_read_answers_and_refusals(app_origin: None, core: FakeCore) -> None:
    home = company()
    member = jwt_client(client_user(home).id, home.id)
    stranger = jwt_client(uuid4(), home.id)

    for client, code in ((member, 200), (stranger, 403), (APIClient(), 401)):
        response = client.get(LIST, HTTP_ORIGIN=APP)
        assert response.status_code == code
        assert response["Access-Control-Allow-Origin"] == APP


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("path", "origin"),
    [(LIST, "https://evil.example"), (LIST, "null"), (LIST, ""), ("/api/v1/tickets/", APP)],
)
def test_no_cors_for_other_origins_and_paths(app_origin: None, path: str, origin: str) -> None:
    for response in (preflight(path, origin), APIClient().get(path, HTTP_ORIGIN=origin)):
        assert not response.has_header("Access-Control-Allow-Origin")
    if path == LIST:
        assert "Origin" in response["Vary"]


@pytest.mark.django_db
def test_cors_is_off_by_default() -> None:
    assert not preflight(LIST, APP).has_header("Access-Control-Allow-Origin")
