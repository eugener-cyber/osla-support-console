"""Клиентский API обращений, назначение исполнителя и ночной автоответ (WP8d, #63)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from support import tickets
from support.core import on_demand
from support.models import (
    CalendarDayCopy,
    CalendarYear,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    CompanyMembership,
    StaffMember,
    Substitution,
    Ticket,
    TicketMessage,
)
from support.services.production_calendar import year_days
from support.services.tickets import CLOSE_REASONS, TicketStatus, TicketType
from support.services.visibility import StaffRole
from tests.integration.fake_core import FakeCore
from tests.integration.fake_core import user as core_user

pytestmark = pytest.mark.django_db

S = TicketStatus
REASON = CLOSE_REASONS[0]
T0 = datetime(2026, 12, 1, tzinfo=UTC)
MSK = ZoneInfo("Europe/Moscow")
LIST = "/api/v1/client/tickets/"
NEW = {"subject": "Не загружается файл", "type": "technical", "text": "Ошибка 500"}


def url(ticket_id: str, tail: str = "") -> str:
    return f"{LIST}{ticket_id}/{tail}"


def company() -> ClientCompany:
    return ClientCompany.objects.create(
        id=uuid4(), name="СК Монолит", type="CUSTOMER", core_created_at=T0, core_updated_at=T0
    )


def client_user(at: ClientCompany | None, **over: Any) -> ClientUser:
    user = ClientUser.objects.create(
        **({"id": uuid4(), "full_name": "Петров Пётр", "email": "p@example.test",
            "is_active": True, "is_blocked": False, "core_created_at": T0} | over)
    )  # fmt: skip
    if at is not None:
        CompanyMembership.objects.create(
            company_id=at.id, user=user, type="USER", core_created_at=T0, core_updated_at=T0
        )
    return user


def jwt_client(user_id: UUID | str, company_id: UUID | str | None, **claims: Any) -> APIClient:
    token = AccessToken()
    token["user_id"] = str(user_id)
    if company_id is not None:
        token["company_id"] = str(company_id)
    for name, value in claims.items():
        token[name] = value
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_USER_AGENT="Mozilla/5.0 Test")
    return client


@pytest.fixture
def home() -> ClientCompany:
    return company()


@pytest.fixture
def me(home: ClientCompany) -> ClientUser:
    return client_user(home)


@pytest.fixture
def api(me: ClientUser, home: ClientCompany) -> APIClient:
    return jwt_client(me.id, home.id, role="Администратор")


@pytest.fixture(autouse=True)
def core(monkeypatch: pytest.MonkeyPatch) -> FakeCore:
    """Отказ по копии перепроверяется в Core (#305): если тест не задал иное, в нём никого нет."""
    fake = FakeCore()
    monkeypatch.setattr(on_demand, "CoreGateway", lambda **_: fake.gateway())
    return fake


@pytest.fixture(autouse=True)
def calendar() -> None:
    for year in (2026, 2027):
        CalendarYear.objects.create(year=year, calendar_id=uuid4(), version=1)
        CalendarDayCopy.objects.bulk_create(
            CalendarDayCopy(day=d, is_working=v.is_working, shortened_minutes=v.shortened_minutes)
            for d, v in year_days(year, {}).items()
        )


# --- доступ --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "who",
    ["anonymous", "staff", "unknown-user", "removed", "blocked", "inactive", "other-company",
     "left-company", "no-company-claim", "bad-user-id"],
)  # fmt: skip
def test_only_members_of_the_token_company(home: ClientCompany, who: str) -> None:
    other = company()
    client: APIClient
    match who:
        case "anonymous":
            client = APIClient()
        case "staff":
            client = APIClient()
            member = StaffMember.objects.create(
                full_name="Оператор", yandex_login="op@osla.example", role=StaffRole.OPERATOR
            )
            client.force_authenticate(user=member)  # type: ignore[arg-type]
        case "unknown-user":
            client = jwt_client(uuid4(), home.id)
        case "removed" | "blocked" | "inactive":
            flags: dict[str, dict[str, Any]] = {
                "removed": {"removed_at": T0},
                "blocked": {"is_blocked": True},
                "inactive": {"is_active": False},
            }
            field = flags[who]
            client = jwt_client(client_user(home, **field).id, home.id)
        case "other-company":
            client = jwt_client(client_user(other).id, home.id)
        case "left-company":
            user = client_user(home)
            CompanyMembership.objects.filter(user=user).update(removed_at=T0)
            client = jwt_client(user.id, home.id)
        case "no-company-claim":
            client = jwt_client(client_user(home).id, None)
        case _:
            client = jwt_client("not-a-uuid", home.id)

    response = client.post(LIST, NEW, format="json")

    assert response.status_code in {401, 403}
    assert not Ticket.objects.exists()


def test_staff_api_refuses_a_client_token(api: APIClient) -> None:
    assert api.get("/api/v1/tickets/").status_code == 401


def test_someone_elses_ticket_is_404(api: APIClient, home: ClientCompany) -> None:
    neighbour = jwt_client(client_user(home, email="n@example.test").id, home.id)
    theirs = neighbour.post(LIST, NEW, format="json").json()["id"]

    assert api.get(url(theirs)).status_code == 404
    assert api.post(url(theirs, "reply/"), {"text": "Я тоже"}, format="json").status_code == 404
    assert api.post(url(theirs, "rating/"), {"value": 5}, format="json").status_code == 404
    assert api.get(LIST).json() == []
    # Только сообщения людей: вне рабочего времени система добавляет автоответ.
    written = TicketMessage.objects.exclude(sender=TicketMessage.Sender.SYSTEM)
    assert written.filter(ticket_id=theirs).count() == 1


def test_company_not_yet_copied(me: ClientUser) -> None:
    missing = uuid4()
    CompanyMembership.objects.create(
        company_id=missing, user=me, type="USER", core_created_at=T0, core_updated_at=T0
    )

    response = jwt_client(me.id, missing).post(LIST, NEW, format="json")

    assert response.status_code == 400 and "ещё не подключена" in response.json()["detail"]


# --- создание ------------------------------------------------------------------------------


def test_create_in_working_hours(
    api: APIClient, home: ClientCompany, me: ClientUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    operator = StaffMember.objects.create(
        full_name="Оператор", yandex_login="op@osla.example", role=StaffRole.OPERATOR
    )
    CompanyAssignment.objects.create(company_id=home.id, operator=operator, starts_at=T0)
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 12, 17, 12, tzinfo=MSK))

    response = api.post(
        LIST,
        # Консультация — очередь аккаунт-менеджера (#285): исполнитель по закреплению.
        NEW | {"type": "consultation", "context": {"role": "Бог"}, "assignee": str(uuid4())},
        format="json",
    )

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"id", "number", "subject", "type", "status", "createdAt",
                         "closeReason", "rating", "mergedInto", "messages"}  # fmt: skip
    assert [(m["mine"], m["author"], m["text"]) for m in body["messages"]] == [
        (True, "Петров Пётр", "Ошибка 500")
    ]
    ticket = Ticket.objects.get(id=body["id"])
    assert ticket.assignee == operator and ticket.company == home and ticket.author == me
    assert ticket.context == {"role": "Администратор", "device": "Mozilla/5.0 Test", "events": []}
    assert ticket.first_response_due_at == datetime(2026, 12, 17, 16, tzinfo=MSK)
    assert ticket.arrived_after_hours is False


def test_create_at_night_gets_an_autoreply(api: APIClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 12, 18, 22, tzinfo=MSK))

    body = api.post(LIST, NEW, format="json").json()

    ticket = Ticket.objects.get(id=body["id"])
    assert ticket.arrived_after_hours is True and ticket.assignee is None
    assert body["messages"][-1] == body["messages"][-1] | {
        "mine": False,
        "author": "Поддержка OSLA",
        "text": "Мы получили ваше обращение. Сейчас нерабочее время службы поддержки: "
        "ответим 21.12.2026 с 10:00 (MSK).",
    }


def test_new_years_eve_without_next_year_still_creates_the_ticket(
    api: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 12, 31, 22, tzinfo=MSK))

    response = api.post(LIST, NEW, format="json")

    assert response.status_code == 201
    ticket = Ticket.objects.get(id=response.json()["id"])
    assert ticket.arrived_after_hours is True and ticket.first_response_due_at is None
    assert response.json()["messages"][-1]["text"].endswith("ответим в ближайшее рабочее время.")


def test_role_falls_back_to_membership_and_device_is_cut(
    me: ClientUser, home: ClientCompany
) -> None:
    client = jwt_client(me.id, home.id)
    client.credentials(
        HTTP_AUTHORIZATION=client._credentials["HTTP_AUTHORIZATION"],  # type: ignore[attr-defined]
        HTTP_USER_AGENT="x" * 1000,
    )

    body = client.post(LIST, NEW, format="json").json()

    context = Ticket.objects.get(id=body["id"]).context
    assert context["role"] == "USER" and len(context["device"]) == 300


@pytest.mark.parametrize(
    "bad",
    [{"subject": "  "}, {"text": ""}, {"type": "urgent"}, {"subject": "x" * 201},
     {"text": "x" * 10_001}],
)  # fmt: skip
def test_bad_new_ticket(api: APIClient, bad: dict[str, Any]) -> None:
    assert api.post(LIST, NEW | bad, format="json").status_code == 400
    assert not Ticket.objects.exists()


# --- переписка и оценка --------------------------------------------------------------------


def test_reply_reopen_and_rate(api: APIClient) -> None:
    ticket_id = api.post(LIST, NEW, format="json").json()["id"]
    operator = StaffMember.objects.create(
        full_name="Иванова Анна", yandex_login="a@osla.example", role=StaffRole.OPERATOR
    )
    tickets.operator_reply(UUID(ticket_id), operator, "Проверьте формат файла")
    tickets.change_status(UUID(ticket_id), S.RESOLVED, REASON)

    rated = api.post(url(ticket_id, "rating/"), {"value": 4}, format="json").json()
    reopened = api.post(url(ticket_id, "reply/"), {"text": "Не помогло"}, format="json").json()

    assert rated["rating"] == 4 and rated["closeReason"] == REASON
    assert reopened["status"] == "in_progress" and reopened["rating"] is None
    authors = [m["author"] for m in reopened["messages"]]
    assert "Иванова Анна" not in authors and "Поддержка OSLA" in authors
    assert [t["id"] for t in api.get(LIST).json()] == [ticket_id]
    assert api.get(url(ticket_id)).json()["messages"][-1]["text"] == "Не помогло"


def test_rating_and_reply_rules(api: APIClient) -> None:
    ticket_id = api.post(LIST, NEW, format="json").json()["id"]

    early = api.post(url(ticket_id, "rating/"), {"value": 5}, format="json")
    out_of_range = api.post(url(ticket_id, "rating/"), {"value": 6}, format="json")
    tickets.change_status(UUID(ticket_id), S.CLOSED, REASON)
    closed = api.post(url(ticket_id, "reply/"), {"text": "Ещё"}, format="json")
    blank = api.post(url(ticket_id, "reply/"), {"text": "   "}, format="json")

    assert early.status_code == 400 and "только решённое" in early.json()["detail"]
    assert out_of_range.status_code == blank.status_code == 400
    assert closed.status_code == 400 and "в новом обращении" in closed.json()["detail"]


# --- назначение ----------------------------------------------------------------------------


def test_assignee_rules(home: ClientCompany) -> None:
    now = datetime(2026, 12, 17, 12, tzinfo=UTC)

    def op(name: str, **extra: Any) -> StaffMember:
        return StaffMember.objects.create(
            full_name=name, yandex_login=f"{name}@osla.example", role=StaffRole.OPERATOR, **extra
        )

    assert tickets.assignee_for(home.id, now) is None
    main = op("main")
    CompanyAssignment.objects.create(company_id=home.id, operator=main, starts_at=T0)
    assert tickets.assignee_for(home.id, now) == main

    sub = op("sub")
    Substitution.objects.create(
        absent=main,
        substitute=sub,
        starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(days=1),
    )
    assert tickets.assignee_for(home.id, now) == sub
    assert tickets.assignee_for(home.id, now + timedelta(days=2)) == main

    sub.is_blocked, sub.blocked_at = True, now
    sub.save()
    assert tickets.assignee_for(home.id, now) is None


# --- область пропуска (#147) ---


def test_ticket_of_another_company_is_hidden_under_this_company_pass(home: ClientCompany) -> None:
    other = company()
    user = client_user(home)
    CompanyMembership.objects.create(
        company_id=other.id, user=user, type="USER", core_created_at=T0, core_updated_at=T0
    )
    in_other = jwt_client(user.id, other.id).post(LIST, NEW, format="json").json()
    here = jwt_client(user.id, home.id)

    assert here.get(url(in_other["id"])).status_code == 404
    assert (
        here.post(url(in_other["id"], "reply/"), {"text": "ещё"}, format="json").status_code == 404
    )
    assert here.post(url(in_other["id"], "rating/"), {"value": 5}, format="json").status_code == 404
    assert here.get(LIST).json() == []
    assert Ticket.objects.get(id=in_other["id"]).company_id == other.id

    there = jwt_client(user.id, other.id)
    assert there.get(url(in_other["id"])).status_code == 200
    assert [t["id"] for t in there.get(LIST).json()] == [in_other["id"]]


def test_leaving_a_company_closes_its_tickets_under_another_pass(
    home: ClientCompany, core: FakeCore
) -> None:
    other = company()
    user = client_user(home)
    membership = CompanyMembership.objects.create(
        company_id=other.id, user=user, type="USER", core_created_at=T0, core_updated_at=T0
    )
    in_other = jwt_client(user.id, other.id).post(LIST, NEW, format="json").json()
    membership.removed_at = timezone.now()
    membership.save()
    core.add("users", core_user(str(home.id)) | {"id": str(user.id)})

    assert jwt_client(user.id, other.id).get(url(in_other["id"])).status_code == 403
    assert jwt_client(user.id, home.id).get(url(in_other["id"])).status_code == 404
