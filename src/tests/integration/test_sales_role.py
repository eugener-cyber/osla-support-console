"""Роль «Менеджер продаж» не видит данных клиентов вне сделок (#193, ADR-0018).

Обход всех маршрутов сотрудника, а не список вручную: новый маршрут попадает в проверку сам.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone
from rest_framework.test import APIClient

from support.models import (
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    StaffMember,
    Ticket,
    TicketMessage,
)
from support.scope import scope_for
from support.services.tickets import TicketType
from support.services.visibility import NOTHING, StaffRole
from tests.integration.test_applications_service import create

pytestmark = pytest.mark.django_db

# То, чего менеджер продаж не должен увидеть ни в одном ответе.
SECRETS = ("Монолит", "7701234567", "Ромашка", "Иванова", "Петров", "Не загружается")


def staff(role: StaffRole) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role}", role=role, yandex_login=f"{uuid4().hex[:8]}@osla.example"
    )


def walk(patterns: list[URLPattern | URLResolver], prefix: str) -> list[str]:
    found: list[str] = []
    for p in patterns:
        route = prefix + str(p.pattern)
        found += walk(p.url_patterns, route) if isinstance(p, URLResolver) else [route]
    return found


def staff_routes() -> list[str]:
    routes = (r for r in walk(get_resolver().url_patterns, "/") if r.startswith("/api/v1/"))
    return sorted(r for r in routes if not r.startswith(("/api/v1/client/", "/api/v1/schema/")))


@pytest.fixture
def world() -> dict[str, str]:
    """Компания аккаунт-менеджера с пользователем, обращением и заявкой."""
    now = timezone.now()
    operator = staff(StaffRole.OPERATOR)
    company = ClientCompany.objects.create(
        id=uuid4(), name="СК Монолит", type="CUSTOMER", inn="7701234567",
        core_created_at=now, core_updated_at=now,
    )  # fmt: skip
    CompanyAssignment.objects.create(
        company_id=company.id, operator=operator, starts_at=now - timedelta(days=1)
    )
    user = ClientUser.objects.create(
        id=uuid4(), full_name="Петров Пётр", email="p@example.test", is_active=True,
        is_blocked=False, core_created_at=now,
    )  # fmt: skip
    ticket = Ticket.objects.create(
        company=company, author=user, subject="Не загружается файл",
        type=TicketType.TECHNICAL, context={"role": "USER"},
    )  # fmt: skip
    TicketMessage.objects.create(ticket=ticket, sender="user", user=user, text="Ошибка")
    application = create(by=operator)
    return {
        "company_id": str(company.id), "ticket_id": str(ticket.id),
        "application_id": str(application.id), "user_id": str(user.id),
        "staff_id": str(operator.id), "substitution_id": str(uuid4()),
        "feedback_id": str(uuid4()), "number": "1", "article_id": "x", "key": "crm",
        "deal_id": str(uuid4()), "task_id": str(uuid4()), "escalation_id": str(uuid4()),
        "code": "disk", "problem_id": str(uuid4()), "incident_id": str(uuid4()), "name": "a.png",
        "macro_id": str(uuid4()),
    }  # fmt: skip


def fill(route: str, values: dict[str, str]) -> str:
    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        assert name in values, f"неизвестный параметр {name} в {route}: добавьте его в world"
        return values[name]

    return re.sub(r"<\w+:(\w+)>", value, route)


def test_sales_scope_is_nothing() -> None:
    assert scope_for(staff(StaffRole.SALES), timezone.now()) is NOTHING


def test_sales_sees_no_client_data_on_any_route(world: dict[str, str]) -> None:
    api = APIClient()
    api.force_authenticate(user=staff(StaffRole.SALES))  # type: ignore[arg-type]
    for route in staff_routes():
        url = fill(route, world)
        response = api.get(url)
        if response.status_code in (403, 404, 405):
            continue
        assert response.status_code == 200, f"{url}: {response.status_code}"
        # Потоковый ответ (выгрузка журнала) менеджеру продаж не положен: .content на нём упадёт.
        text = response.content.decode()
        leaked = [secret for secret in SECRETS if secret in text]
        assert not leaked, f"{url} показывает менеджеру продаж {leaked}"


def test_world_is_visible_to_its_account_manager(world: dict[str, str]) -> None:
    """Проверка самой проверки: те же данные видны тому, кому положено."""
    operator = StaffMember.objects.get(pk=world["staff_id"])
    api = APIClient()
    api.force_authenticate(user=operator)  # type: ignore[arg-type]
    assert "Монолит" in api.get(f"/api/v1/companies/{world['company_id']}/").content.decode()
    assert "Не загружается" in api.get(f"/api/v1/tickets/{world['ticket_id']}/").content.decode()
    assert "Ромашка" in api.get(f"/api/v1/applications/{world['application_id']}/").content.decode()


def test_admin_can_make_a_sales_manager() -> None:
    api = APIClient()
    api.force_authenticate(user=staff(StaffRole.ADMIN))  # type: ignore[arg-type]
    response = api.post(
        "/api/v1/staff/",
        {"fullName": "Ветрова Ольга", "yandexLogin": "vetrova@osla.example", "role": "sales"},
        format="json",
    )
    assert response.status_code == 201, response.content
    assert StaffMember.objects.get(yandex_login="vetrova@osla.example").role == "sales"
