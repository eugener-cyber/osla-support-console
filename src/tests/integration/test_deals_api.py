"""API сделок CRM (#193, ADR-0018): модуль раньше прав, роли, маски, журнал, поиск."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone
from rest_framework.test import APIClient

from support import staff_admin
from support.models import (
    AuditAction,
    AuditEntry,
    ClientCompany,
    CompanyAssignment,
    ModuleKey,
    StaffMember,
)
from support.modules import toggle
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

LIST = "/api/v1/deals/"
BODY = {"pipeline": "workspace", "title": "ООО «Пример»", "inn": "7701234567",
        "contactName": "Иван Петров", "contactPhone": "8 (900) 111-22-33",
        "contactEmail": "ivan@example.test", "amount": "12499"}  # fmt: skip


def staff(role: StaffRole) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role}", role=role, yandex_login=f"{uuid4().hex[:8]}@osla.example"
    )


def client_for(member: StaffMember | None) -> APIClient:
    api = APIClient()
    if member is not None:
        api.force_authenticate(user=member)  # type: ignore[arg-type]
    return api


def crm_on() -> None:
    toggle(staff(StaffRole.ADMIN), ModuleKey.CRM, True)


def crm_routes() -> list[str]:
    def walk(patterns: list[URLPattern | URLResolver], prefix: str) -> list[str]:
        found: list[str] = []
        for p in patterns:
            route = prefix + str(p.pattern)
            found += walk(p.url_patterns, route) if isinstance(p, URLResolver) else [route]
        return found

    routes = [
        r
        for r in walk(get_resolver().url_patterns, "/")
        if r.startswith("/api/v1/deals/") or r.endswith("/deal/")
    ]  # сделка из заявки (#212)
    return [re.sub(r"<uuid:\w+>", str(uuid4()), r) for r in routes]


def every_method(api: APIClient, url: str) -> list[int]:
    return [
        api.get(url).status_code,
        api.post(url, {}, format="json").status_code,
        api.patch(url, {}, format="json").status_code,
    ]


def test_crm_routes_are_found() -> None:
    assert len(crm_routes()) == 15


@pytest.mark.parametrize("role", list(StaffRole))
def test_module_off_is_404_for_every_role_before_role_check(role: StaffRole) -> None:
    api = client_for(staff(role))
    for url in crm_routes():
        assert every_method(api, url) == [404, 404, 404], url


def test_without_login_it_is_401_as_on_every_staff_route() -> None:
    for url in crm_routes():
        assert every_method(client_for(None), url) == [401, 401, 401], url


@pytest.mark.parametrize(
    "role", [StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.ADMIN, StaffRole.AUDITOR]
)
def test_other_roles_get_403_on_every_method(role: StaffRole) -> None:
    crm_on()
    api = client_for(staff(role))
    for url in crm_routes():
        assert every_method(api, url) == [403, 403, 403], url


def test_full_flow_masks_contact_and_logs_views() -> None:
    crm_on()
    sales, lead = staff(StaffRole.SALES), staff(StaffRole.LEAD)
    api = client_for(sales)
    created = api.post(LIST, BODY, format="json")
    assert created.status_code == 201, created.content
    card = created.json()
    deal = f"{LIST}{card['id']}/"
    assert (card["stage"], card["phone"], card["email"]) == (
        "new",
        "*** **-33",
        "i***@example.test",
    )
    assert card["owner"] == {"id": str(sales.pk), "fullName": sales.full_name, "active": True}
    assert card["contactName"] == "Иван Петров"
    assert "111-22-33" not in str(card) and "1112233" not in str(card)
    assert "ivan@" not in str(card)

    rows = api.get(LIST, {"pipeline": "workspace", "mine": "true"}).json()
    assert [r["number"] for r in rows] == [card["number"]]
    assert "contactName" not in rows[0] and "111-22-33" not in str(rows)
    assert "1112233" not in str(rows)
    assert api.get(LIST, {"pipeline": "sales"}).json() == []

    contact = api.get(f"{deal}contact/").json()
    assert contact == {"contactName": "Иван Петров", "contactPhone": "8 (900) 111-22-33",
                       "contactEmail": "ivan@example.test"}  # fmt: skip
    actions = list(AuditEntry.objects.order_by("seq").values_list("action", flat=True))
    for action in ("deal_changed", "deals_viewed", "deal_contact_viewed"):
        assert action in actions
    assert api.get(deal).status_code == 200
    assert AuditEntry.objects.filter(action=AuditAction.DEAL_VIEWED).count() == 1

    edited = api.patch(deal, {"amount": "24998", "utm": "yandex"}, format="json").json()
    assert edited["amount"] == "24998.00"
    assert api.post(f"{deal}stage/", {"stage": "qualification"}, format="json").status_code == 200
    assert api.post(f"{deal}stage/", {"stage": "new"}, format="json").status_code == 400
    assert api.post(f"{deal}owner/", {"ownerId": str(lead.pk)}, format="json").json()["owner"][
        "id"
    ] == str(lead.pk)
    lost = api.post(f"{deal}lose/", {"reason": "commercial", "text": "Дорого"}, format="json")
    assert lost.json()["stage"] == "lost"
    assert [e["kind"] for e in lost.json()["events"]] == [
        "created",
        "fields",
        "stage",
        "owner",
        "lost",
    ]
    assert api.post(f"{deal}stage/", {"stage": "won"}, format="json").status_code == 409
    assert api.patch(deal, {"title": "Снова"}, format="json").status_code == 409


def test_search_exact_for_contact_and_substring_for_title() -> None:
    crm_on()
    api = client_for(staff(StaffRole.SALES))
    api.post(LIST, BODY, format="json")
    api.post(LIST, BODY | {"title": "Другая", "contactPhone": "", "contactEmail": "x@example.test",
                            "inn": ""}, format="json")  # fmt: skip

    def titles(query: str) -> list[str]:
        return sorted(r["title"] for r in api.get(LIST, {"query": query}).json())

    assert titles("пример") == ["ООО «Пример»"]
    assert titles("770123") == ["ООО «Пример»"]
    assert titles("+7 900 111-22-33") == ["ООО «Пример»"]
    assert titles("900111") == []
    assert titles("IVAN@EXAMPLE.TEST") == ["ООО «Пример»"]
    assert titles("ivan@example") == []
    viewed = AuditEntry.objects.filter(action=AuditAction.DEALS_VIEWED).order_by("-seq").first()
    assert viewed is not None and "ivan" not in str(viewed.details)
    assert viewed.details["query_length"] == len("ivan@example")


def test_ownerless_shows_deals_of_a_blocked_manager() -> None:
    crm_on()
    sales, lead = staff(StaffRole.SALES), staff(StaffRole.LEAD)
    client_for(sales).post(LIST, BODY, format="json")
    api = client_for(lead)
    assert api.get(LIST, {"ownerless": "true"}).json() == []
    staff_admin.set_blocked(staff(StaffRole.ADMIN), sales.pk, blocked=True)
    rows = api.get(LIST, {"ownerless": "true"}).json()
    assert [r["owner"]["active"] for r in rows] == [False]
    owners = api.get(f"{LIST}owners/").json()
    assert owners == [{"id": str(lead.pk), "fullName": lead.full_name}]


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"pipeline": "nope", "title": "Т"}, 400),
        ({"pipeline": "sales", "title": ""}, 400),
        ({"pipeline": "sales", "title": "Т", "ownerId": str(uuid4())}, 400),
        ({"pipeline": "sales", "title": "Т", "amount": "много"}, 400),
        ({"pipeline": "sales", "title": "Т", "ownerId": "x"}, 400),
    ],
)
def test_bad_create(body: dict[str, Any], code: int) -> None:
    crm_on()
    assert client_for(staff(StaffRole.SALES)).post(LIST, body, format="json").status_code == code


def test_bad_bodies_and_unknown_deal() -> None:
    crm_on()
    api = client_for(staff(StaffRole.LEAD))
    deal = api.post(LIST, BODY, format="json").json()["id"]
    assert api.post(LIST, ["список"], format="json").status_code == 400
    assert api.patch(f"{LIST}{deal}/", ["список"], format="json").status_code == 400
    assert (
        api.post(f"{LIST}{deal}/lose/", {"reason": "commercial"}, format="json").status_code == 400
    )
    assert api.post(f"{LIST}{deal}/owner/", {"ownerId": "x"}, format="json").status_code == 400
    assert api.post(f"{LIST}{deal}/stage/", {}, format="json").status_code == 400
    missing = f"{LIST}{uuid4()}/"
    assert api.get(missing).status_code == 404
    assert api.get(f"{missing}contact/").status_code == 404


def test_sales_reassigns_only_own_deals_and_lead_any() -> None:
    crm_on()
    first, second, lead = staff(StaffRole.SALES), staff(StaffRole.SALES), staff(StaffRole.LEAD)
    mine = client_for(first).post(LIST, BODY, format="json").json()["id"]
    other = client_for(second)
    to_self = {"ownerId": str(second.pk)}
    assert other.post(f"{LIST}{mine}/owner/", to_self, format="json").status_code == 200
    back = {"ownerId": str(first.pk)}
    assert other.post(f"{LIST}{mine}/owner/", back, format="json").status_code == 200
    assert other.post(f"{LIST}{mine}/owner/", to_self, format="json").status_code == 200
    assert client_for(first).post(f"{LIST}{mine}/owner/", {"ownerId": str(lead.pk)},
                                  format="json").status_code == 403  # fmt: skip
    for_other = BODY | {"ownerId": str(first.pk)}
    assert other.post(LIST, for_other, format="json").status_code == 403
    assert client_for(lead).post(LIST, for_other, format="json").status_code == 201
    assert client_for(lead).post(f"{LIST}{mine}/owner/", back, format="json").status_code == 200


T0 = datetime(2026, 12, 1, tzinfo=UTC)


def core_company(inn: str, name: str = "СК Монолит", **over: Any) -> ClientCompany:
    return ClientCompany.objects.create(
        id=uuid4(), name=name, type="CUSTOMER", inn=inn, core_created_at=T0, core_updated_at=T0,
        **over,
    )  # fmt: skip


def test_company_match_is_exact_logged_and_throttled(settings: Any) -> None:
    crm_on()
    found = core_company("7701234567")
    core_company("7701234567", name="Удалена", removed_at=T0)
    core_company("770123456799")
    api = client_for(staff(StaffRole.SALES))
    deal = api.post(LIST, BODY, format="json").json()["id"]
    url = f"{LIST}{deal}/company-match/"
    assert api.get(url).json() == {"match": {"id": str(found.pk), "name": "СК Монолит"}}
    api.patch(f"{LIST}{deal}/", {"inn": "500100732259"}, format="json")
    assert api.get(url).json() == {"match": None}
    api.patch(f"{LIST}{deal}/", {"inn": ""}, format="json")
    assert api.get(url).json() == {"match": None}
    logged = AuditEntry.objects.filter(action=AuditAction.DEAL_COMPANY_MATCHED).order_by("seq")
    assert [(e.company_id, e.details) for e in logged] == [
        (found.pk, {"inn": "7701234567", "found": "yes"}),
        (None, {"inn": "person", "found": "no"}),
        (None, {"inn": "", "found": "no"}),
    ]
    assert "500100732259" not in str(list(AuditEntry.objects.values_list("details", flat=True)))
    settings.REST_FRAMEWORK = settings.REST_FRAMEWORK | {
        "DEFAULT_THROTTLE_RATES": settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        | {"deal_company_match": "1/hour"}
    }
    blocked = api.get(url)
    assert blocked.status_code == 429 and "подсказок" in blocked.json()["detail"]


def test_link_company_and_summary_only_for_linked_company() -> None:
    crm_on()
    company = core_company("7701234567")
    am = staff(StaffRole.OPERATOR)
    CompanyAssignment.objects.create(company_id=company.pk, operator=am, starts_at=T0)
    api = client_for(staff(StaffRole.SALES))
    deal = api.post(LIST, BODY, format="json").json()["id"]
    summary = f"{LIST}{deal}/company-summary/"
    assert api.get(summary).status_code == 404
    link = f"{LIST}{deal}/company/"
    card = api.post(link, {"companyId": str(company.pk)}, format="json").json()
    assert card["company"] == {"id": str(company.pk), "name": "СК Монолит"}
    assert card["events"][-1]["kind"] == "company"
    assert (
        api.post(link, {"companyId": str(company.pk)}, format="json").json()["events"]
        == card["events"]
    )
    body = api.get(summary).json()
    assert body["stage"] is not None and body["stage"] < 7
    assert body == {"id": str(company.pk), "name": "СК Монолит", "stage": body["stage"],
                    "activated": False, "signal": body["signal"], "openTickets": 0,
                    "accountManager": am.full_name}  # fmt: skip
    viewed = AuditEntry.objects.filter(action=AuditAction.COMPANY_VIEWED).get()
    assert (viewed.company_id, viewed.object_type) == (company.pk, "deal_company_summary")
    assert api.get(f"{LIST}?query=монолит").json() == []
    unlinked = api.post(link, {"companyId": None}, format="json").json()
    assert unlinked["company"] is None
    assert api.get(summary).status_code == 404


def test_link_company_rejects_unknown_removed_and_closed() -> None:
    crm_on()
    gone = core_company("7701234567", removed_at=T0)
    api = client_for(staff(StaffRole.LEAD))
    deal = api.post(LIST, BODY, format="json").json()["id"]
    link = f"{LIST}{deal}/company/"
    assert api.post(link, {"companyId": str(gone.pk)}, format="json").status_code == 400
    assert api.post(link, {"companyId": str(uuid4())}, format="json").status_code == 400
    assert api.post(link, {}, format="json").status_code == 400
    api.post(f"{LIST}{deal}/stage/", {"stage": "won"}, format="json")
    assert api.post(link, {"companyId": None}, format="json").status_code == 409


def test_summary_hides_company_removed_after_linking() -> None:
    crm_on()
    company = core_company("7701234567")
    api = client_for(staff(StaffRole.SALES))
    deal = api.post(LIST, BODY, format="json").json()["id"]
    api.post(f"{LIST}{deal}/company/", {"companyId": str(company.pk)}, format="json")
    ClientCompany.objects.filter(pk=company.pk).update(removed_at=timezone.now())
    assert api.get(f"{LIST}{deal}/company-summary/").status_code == 404


def test_link_needs_matching_inn_and_inn_change_unlinks() -> None:
    crm_on()
    own, other = core_company("7701234567"), core_company("7709999999", name="Чужая")
    api = client_for(staff(StaffRole.SALES))
    deal = api.post(LIST, BODY, format="json").json()["id"]
    bare = api.post(LIST, BODY | {"inn": ""}, format="json").json()["id"]
    link = f"{LIST}{deal}/company/"
    assert api.post(link, {"companyId": str(other.pk)}, format="json").status_code == 400
    no_inn = api.post(f"{LIST}{bare}/company/", {"companyId": str(own.pk)}, format="json")
    assert (no_inn.status_code, no_inn.json()["detail"]) == (400, "Сначала укажите ИНН сделки")
    api.post(link, {"companyId": str(own.pk)}, format="json")
    summary = f"{LIST}{deal}/company-summary/"
    assert api.get(summary).status_code == 200
    ClientCompany.objects.filter(pk=own.pk).update(inn="7700000000")
    assert api.get(summary).status_code == 404
    ClientCompany.objects.filter(pk=own.pk).update(inn="7701234567")
    api.patch(f"{LIST}{deal}/", {"amount": "1"}, format="json")
    assert api.get(summary).status_code == 200
    card = api.patch(f"{LIST}{deal}/", {"inn": "7709999999"}, format="json").json()
    assert card["company"] is None
    assert [e["kind"] for e in card["events"]][-2:] == ["fields", "company"]
    assert card["events"][-1]["details"] == {"from": str(own.pk), "to": ""}
    assert api.get(summary).status_code == 404
