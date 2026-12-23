"""Подсказки из базы знаний в карточке обращения (#196). Статьи — придуманные."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from support.audit import acting_as
from support.kb_suggest import STEMS_MAX, TEXT_MAX, stem, stems, suggest
from support.models import (
    AuditEntry,
    ClientCompany,
    ClientUser,
    CompanyAssignment,
    Escalation,
    KbArticle,
    StaffMember,
    Ticket,
    TicketMessage,
)
from support.services.tickets import TicketType
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db


def article(number: int, title: str, **over: Any) -> KbArticle:
    fields: dict[str, Any] = {
        "id": f"OSLA-KB-{number:03d}", "number": number, "title": title, "type": "Инструкция",
        "module": "Производство", "path": "Раздел › Пункт", "roles": [], "keywords": [],
        "questions": [], "related": [], "review_flags": [], "body": "Текст",
        "search_text": title.lower(), "imported_at": timezone.now(),
    } | over  # fmt: skip
    return KbArticle.objects.create(**fields)


def staff(role: StaffRole) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role}", role=role, yandex_login=f"{uuid4().hex[:8]}@osla.example"
    )


def client_for(member: StaffMember) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=member)  # type: ignore[arg-type]
    return api


def make_ticket(subject: str, text: str | None) -> Ticket:
    now = timezone.now()
    company = ClientCompany.objects.create(
        id=uuid4(), name="СК", type="CUSTOMER", core_created_at=now, core_updated_at=now
    )
    user = ClientUser.objects.create(
        id=uuid4(), full_name="Пользователь", email="u@example.test", is_active=True,
        is_blocked=False, core_created_at=now,
    )  # fmt: skip
    ticket = Ticket.objects.create(
        company=company, author=user, subject=subject, type=TicketType.TECHNICAL, context={}
    )
    if text is not None:
        TicketMessage.objects.create(ticket=ticket, sender="user", user=user, text=text)
    return ticket


def url(ticket: Ticket) -> str:
    return f"/api/v1/tickets/{ticket.id}/kb-suggestions/"


# --- основа слова ---


@pytest.mark.parametrize(
    ("words", "expected"),
    [(["файл", "файла", "файлы"], "файл"), (["загрузка", "загрузки", "загрузить"], "загруз")],
)
def test_forms_of_a_word_share_a_stem(words: list[str], expected: str) -> None:
    assert {stem(word) for word in words} == {expected}


def test_stems_skip_short_and_stop_words_and_read_yo_as_e() -> None:
    assert stems("Здравствуйте! Не могу ещё загрузить ФАЙЛ, ошибка") == {"могу", "загруз", "файл"}


def test_stems_are_capped_by_text_and_count() -> None:
    many = " ".join(f"{n:03d}слово" for n in range(200))
    assert len(stems(many)) == STEMS_MAX
    assert stems(". " * (TEXT_MAX // 2) + " договор") == set()


# --- подбор ---


def test_weights_order_and_limit() -> None:
    article(1, "Журнал работ", keywords=["файлы"])
    article(2, "Как загрузить файл")
    article(3, "Отчёты", questions=["Где загрузка файла?"])
    article(4, "Пропуска", path="Доступ › Файлы")
    article(5, "Заявки")
    found = [a.id for a in suggest("Не получается загрузить файлы в журнал")]
    # 2: загруз ×3 + файл ×3; 1: журн ×3 + файл ×2; 3: загруз ×2 + файл ×2; 4: файл ×1.
    assert found == ["OSLA-KB-002", "OSLA-KB-001", "OSLA-KB-003", "OSLA-KB-004"]
    assert [a.id for a in suggest("Не получается загрузить файлы в журнал", limit=2)] == found[:2]


def test_equal_weight_goes_by_number() -> None:
    article(7, "Печать файла")
    article(3, "Отправка файла")
    assert [a.number for a in suggest("файл")] == [3, 7]


def test_nothing_to_match() -> None:
    assert suggest("файл") == []
    article(1, "Журнал работ")
    assert suggest("") == []
    assert suggest("здравствуйте, спасибо") == []
    assert suggest("договор") == []


def test_at_most_five() -> None:
    for number in range(1, 9):
        article(number, f"Файл {number}")
    assert len(suggest("файл")) == 5


# --- маршрут ---


def test_operator_gets_suggestions_by_subject_and_first_message() -> None:
    article(1, "Как загрузить файл", review_flags=["проверить шаги"])
    article(2, "Журнал работ")
    operator = staff(StaffRole.OPERATOR)
    ticket = make_ticket("Помогите", "Не могу загрузить файл")
    TicketMessage.objects.create(ticket=ticket, sender="user", user=ticket.author, text="журнал")
    CompanyAssignment.objects.create(
        company_id=ticket.company_id, operator=operator,
        starts_at=timezone.now() - timedelta(days=1),
    )  # fmt: skip
    before = AuditEntry.objects.count()
    response = client_for(operator).get(url(ticket))
    assert response.status_code == 200
    assert response.json() == [
        {"id": "OSLA-KB-001", "title": "Как загрузить файл", "type": "Инструкция",
         "module": "Производство", "path": "Раздел › Пункт", "category": "", "tags": [],
         "flagged": True},
    ]  # fmt: skip
    assert AuditEntry.objects.count() == before


def test_ticket_without_user_message_uses_subject() -> None:
    article(1, "Как загрузить файл")
    ticket = make_ticket("Загрузка файла", None)
    assert [a["id"] for a in client_for(staff(StaffRole.LEAD)).get(url(ticket)).json()] == [
        "OSLA-KB-001"
    ]


def test_engineer_with_escalation_sees_suggestions() -> None:
    lead, engineer = staff(StaffRole.LEAD), staff(StaffRole.ENGINEER)
    ticket = make_ticket("Файл", None)
    now = timezone.now()
    with acting_as(lead):
        Escalation.objects.create(
            company_id=ticket.company_id, engineer=engineer, opened_by=lead,
            opened_at=now - timedelta(hours=1), due_at=now + timedelta(days=1),
        )  # fmt: skip
    assert client_for(engineer).get(url(ticket)).status_code == 200


@pytest.mark.parametrize(
    "role", [StaffRole.OPERATOR, StaffRole.ENGINEER, StaffRole.ADMIN, StaffRole.AUDITOR,
             StaffRole.SALES],
)  # fmt: skip
def test_ticket_out_of_scope_is_404(role: StaffRole) -> None:
    ticket = make_ticket("Файл", None)
    assert client_for(staff(role)).get(url(ticket)).status_code == 404


def test_unknown_ticket_is_404() -> None:
    response = client_for(staff(StaffRole.LEAD)).get(f"/api/v1/tickets/{uuid4()}/kb-suggestions/")
    assert response.status_code == 404
