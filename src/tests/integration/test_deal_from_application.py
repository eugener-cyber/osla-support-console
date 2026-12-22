"""Сделка из заявки на подключение (#212). Данные придуманные."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from support import applications as apps
from support.deals import deal_from_application
from support.models import Application, AuditEntry, Deal, ModuleKey, StaffMember
from support.modules import toggle
from support.services.applications import ApplicationStatus, RejectReason
from support.services.deals import DealConflictError, DealForbiddenError, DealRuleError
from support.services.visibility import StaffRole
from tests.integration.test_applications_service import INN, company_of, create, staff

pytestmark = pytest.mark.django_db

S = ApplicationStatus


def test_lead_creates_a_deal_with_the_application_contact() -> None:
    lead, sales = staff(StaffRole.LEAD), staff(StaffRole.SALES)
    app = create()

    deal = deal_from_application(lead, app.pk, sales.pk)

    assert (deal.title, deal.inn, deal.owner, deal.pipeline, deal.stage) == (
        "ООО «Ромашка»", INN, sales, "workspace", "new",
    )  # fmt: skip
    assert (deal.contact_name, deal.contact_email, deal.phone_digits) == (
        "Иванова Анна", "anna@example.test", "79001234567",
    )  # fmt: skip
    assert deal.source == "Заявка на подключение" and deal.application == app
    created = deal.events.get(kind="created")
    assert created.details["application"] == str(app.number)
    assert app.events.get(kind="deal").details == {"deal": str(deal.number)}
    journal = str(list(AuditEntry.objects.values_list("details", flat=True)))
    assert "from_application" in journal
    for secret in ("Иванова", "anna@", "123-45-67", "1234567"):
        assert secret not in journal
    assert deal_from_application(lead, create(inn="500100732259").pk, None).owner == lead


def test_one_deal_per_application_and_closed_statuses() -> None:
    lead = staff(StaffRole.LEAD)
    app = create()
    deal = deal_from_application(lead, app.pk, None)
    with pytest.raises(DealConflictError, match=f"D-{deal.number}"):
        deal_from_application(lead, app.pk, None)
    spam = create(inn="500100732259")
    apps.change_status(spam.pk, lead, S.SPAM)
    rejected = create(inn="7707083893")
    apps.change_status(rejected.pk, lead, S.REJECTED, reason=list(RejectReason)[0])
    for closed in (spam, rejected):
        with pytest.raises(DealConflictError, match="не создают"):
            deal_from_application(lead, closed.pk, None)
    with pytest.raises(Application.DoesNotExist):
        deal_from_application(lead, Application.objects.model().pk, None)


def test_only_lead_and_owner_rules() -> None:
    app = create()
    for role in (StaffRole.SALES, StaffRole.OPERATOR, StaffRole.ADMIN):
        with pytest.raises(DealForbiddenError):
            deal_from_application(staff(role), app.pk, None)
    with pytest.raises(DealRuleError):
        deal_from_application(staff(StaffRole.LEAD), app.pk, staff(StaffRole.OPERATOR).pk)
    assert not Deal.objects.exists()


def test_linked_application_links_the_deal_to_the_company() -> None:
    lead, am = staff(StaffRole.LEAD), staff()
    company = company_of(am)
    app = create()
    apps.link_application(app.pk, company.id, lead)

    deal = deal_from_application(lead, app.pk, None)

    assert deal.company_id == company.id


def test_deal_survives_deletion_of_a_later_rejected_application() -> None:
    lead = staff(StaffRole.LEAD)
    app = create()
    deal = deal_from_application(lead, app.pk, None)
    apps.change_status(app.pk, lead, S.REJECTED, reason=list(RejectReason)[0])
    later = timezone.now() + timedelta(days=3650)

    apps.delete_expired_applications(later)

    deal.refresh_from_db()
    assert not Application.objects.filter(pk=app.pk).exists()
    assert deal.application is None and deal.contact_name == "Иванова Анна"


def client(member: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=member)  # type: ignore[arg-type]
    return api


def test_api() -> None:
    lead = staff(StaffRole.LEAD)
    app = create()
    url = f"/api/v1/applications/{app.pk}/deal/"
    assert client(lead).post(url, {}, format="json").status_code == 404  # модуль выключен
    toggle(staff(StaffRole.ADMIN), ModuleKey.CRM, True)
    assert client(staff(StaffRole.SALES)).post(url, {}, format="json").status_code == 403
    made = client(lead).post(url, {}, format="json")
    assert made.status_code == 201, made.content
    assert made.json()["application"] == {"id": str(app.pk), "number": app.number}
    assert client(lead).post(url, {}, format="json").status_code == 409
    missing = f"/api/v1/applications/{Application.objects.model().pk}/deal/"
    assert client(lead).post(missing, {}, format="json").status_code == 404
    bad = client(lead).post(f"/api/v1/applications/{create(inn='7707083893').pk}/deal/",
                            {"ownerId": "x"}, format="json")  # fmt: skip
    assert bad.status_code == 400
