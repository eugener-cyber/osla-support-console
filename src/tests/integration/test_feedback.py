"""Замечания сотрудников о консоли (#172, ADR-0016)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from support import feedback as ops
from support.audit import acting_as
from support.feedback import scrub
from support.models import AuditAction, AuditEntry, Feedback, FeedbackEvent, StaffMember
from support.services.visibility import StaffRole

pytestmark = pytest.mark.django_db

URL = "/api/v1/feedback/"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


@pytest.fixture(autouse=True)
def enabled(settings: Any) -> Iterator[None]:
    settings.FEEDBACK_ENABLED = True
    yield


def member(role: StaffRole) -> StaffMember:
    return StaffMember.objects.create(
        full_name=f"Сотрудник {role.value}",
        yandex_login=f"{uuid4().hex[:8]}@osla.example",
        role=role,
    )


def as_(staff: StaffMember) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=staff)  # type: ignore[arg-type]
    return client


def send(staff: StaffMember, **over: Any) -> Any:
    form: dict[str, Any] = {"kind": "bug", "text": "Кнопка не нажимается", "route": "/tickets/:id"}
    form.update(over)
    return as_(staff).post(URL, form, format="multipart")


def shot(data: bytes, name: str = "shot.jpg") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, data, content_type="image/jpeg")


def item_of(staff: StaffMember, **over: Any) -> Feedback:
    with acting_as(staff):
        return ops.create(staff, ops.Draft(kind="bug", text="Не работает", **over))


@pytest.fixture
def operator() -> StaffMember:
    return member(StaffRole.OPERATOR)


@pytest.fixture
def lead() -> StaffMember:
    return member(StaffRole.LEAD)


# --- создание --------------------------------------------------------------------------------


def test_staff_reports_finding_with_screenshot(operator: StaffMember) -> None:
    response = send(
        operator,
        screenshot=shot(JPEG),
        appVersion="1.2.3",
        platform="Linux · Chrome · 1280×800",
        clientLog="10:00:00 error boom",
    )

    assert response.status_code == 201, response.data
    data = response.data
    assert data["status"] == "new" and data["priority"] == "normal"
    assert data["hasScreenshot"] is True and data["mine"] is True
    assert data["author"]["id"] == str(operator.id)
    item = Feedback.objects.get(pk=data["id"])
    assert item.screenshot.content_type == "image/jpeg"
    assert bytes(item.screenshot.data) == JPEG
    entry = AuditEntry.objects.filter(action=AuditAction.FEEDBACK_CHANGED).last()
    assert entry is not None and entry.actor_id == operator.id
    assert entry.details["op"] == "created"


def test_numbers_grow(operator: StaffMember) -> None:
    first, second = send(operator).data, send(operator).data

    assert second["number"] == first["number"] + 1


def test_png_is_accepted_without_trusting_the_header(operator: StaffMember) -> None:
    response = send(operator, screenshot=shot(PNG, "shot.jpg"))

    assert response.status_code == 201
    assert Feedback.objects.get(pk=response.data["id"]).screenshot.content_type == "image/png"


@pytest.mark.parametrize(
    "data",
    [b"GIF89a" + b"0" * 10, b"<svg onload=alert(1)>", b"\xff\xd8"],
    ids=["gif", "svg", "short"],
)
def test_only_jpeg_or_png(operator: StaffMember, data: bytes) -> None:
    response = send(operator, screenshot=shot(data))

    assert response.status_code == 400
    assert "screenshot" in response.data
    assert not Feedback.objects.exists()


def test_screenshot_over_900_kb_is_refused(operator: StaffMember) -> None:
    big = JPEG + b"0" * (ops.SCREENSHOT_MAX - len(JPEG) + 1)

    response = send(operator, screenshot=shot(big))

    assert response.status_code == 400
    assert response.data["screenshot"] == ["Снимок слишком большой — отправьте без снимка"]


def test_screenshot_limit_is_checked_in_rules_too(operator: StaffMember) -> None:
    with pytest.raises(ops.FeedbackError):
        ops.screenshot_type(JPEG + b"0" * ops.SCREENSHOT_MAX)


def test_screenshot_of_exact_limit_is_accepted(operator: StaffMember) -> None:
    exact = JPEG + b"0" * (ops.SCREENSHOT_MAX - len(JPEG))

    assert send(operator, screenshot=shot(exact)).status_code == 201


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("kind", "spam"),
        ("text", "ab"),
        ("text", "x" * 4001),
        ("text", "   "),
        ("route", "/tickets?id=1"),
        ("route", "tickets"),
        ("route", "/" + "a" * 200),
        ("platform", "x" * 121),
        ("appVersion", "x" * 41),
        ("clientLog", "\n".join(["line"] * 41)),
        ("clientLog", "x" * 301),
    ],
)
def test_every_field_from_the_browser_is_checked(
    operator: StaffMember, field: str, value: str
) -> None:
    response = send(operator, **{field: value})

    assert response.status_code == 400, field
    assert field in response.data
    assert not Feedback.objects.exists()


def test_browser_log_is_scrubbed_again(operator: StaffMember) -> None:
    log = "10:00:00 nav /tickets?id=secret\n10:00:01 error anna@example.test 1234567 ok 12345"

    data = send(operator, clientLog=log).data

    assert data["clientLog"] == ("10:00:00 nav /tickets?…\n10:00:01 error <email> <num> ok 12345")


# Тот же список — в frontend/src/widgets/feedback/capture.test.ts.
PHONE_CASES = [
    ("звонить +7 999 123-45-67", "звонить <phone>"),
    ("тел. 8 (999) 123-45-67.", "тел. <phone>."),
    ("+7(999)1234567", "<phone>"),
    ("+7 999 1234567", "<phone>"),
    ("2026-12-21 13:12:21", "2026-12-21 13:12:21"),
    ("v1.2.3", "v1.2.3"),
    ("id 8 123", "id 8 123"),
    ("18 999 123-45-67", "18 999 123-45-67"),
]


@pytest.mark.parametrize(("line", "expected"), PHONE_CASES)
def test_phones_with_separators_are_scrubbed(line: str, expected: str) -> None:
    assert scrub(line) == expected


def test_limits_are_inclusive(operator: StaffMember) -> None:
    response = send(
        operator,
        text="x" * 4000,
        platform="p" * 120,
        appVersion="v" * 40,
        clientLog="\n".join(["l" * 300] * 40),
        route="/" + "a" * 199,
    )

    assert response.status_code == 201, response.data


def test_eleventh_report_in_ten_minutes_is_throttled(operator: StaffMember) -> None:
    codes = [send(operator).status_code for _ in range(11)]

    assert codes == [201] * 10 + [429]


def test_throttle_is_per_staff(operator: StaffMember, lead: StaffMember) -> None:
    for _ in range(10):
        send(operator)

    assert send(lead).status_code == 201


# --- кто что видит --------------------------------------------------------------------------


def test_staff_sees_only_own(operator: StaffMember) -> None:
    other = member(StaffRole.OPERATOR)
    item_of(operator)
    item_of(other)

    data = as_(operator).get(URL).data

    assert [i["author"]["id"] for i in data["items"]] == [str(operator.id)]
    assert data["total"] == 1 and data["manage"] is False
    assert data["counts"]["new"] == 1


@pytest.mark.parametrize("role", [StaffRole.LEAD, StaffRole.ADMIN])
def test_manager_sees_all(operator: StaffMember, role: StaffRole) -> None:
    item_of(operator)
    item_of(member(StaffRole.ENGINEER))

    data = as_(member(role)).get(URL).data

    assert data["total"] == 2 and data["manage"] is True


def test_list_filters(operator: StaffMember, lead: StaffMember) -> None:
    item_of(operator)
    idea = item_of(operator)
    idea.kind = "idea"
    with acting_as(lead):
        idea.save()

    client = as_(lead)
    assert client.get(URL, {"kind": "idea"}).data["total"] == 1
    assert client.get(URL, {"status": "work"}).data["total"] == 0
    assert client.get(URL, {"status": "new"}).data["counts"]["new"] == 2
    assert client.get(URL, {"status": "nope"}).status_code == 400
    assert client.get(URL, {"kind": "nope"}).status_code == 400


def test_foreign_item_is_not_found(operator: StaffMember) -> None:
    item = item_of(member(StaffRole.OPERATOR))
    client = as_(operator)

    for path in ("", "screenshot/"):
        assert client.get(f"{URL}{item.id}/{path}").status_code == 404
    assert client.patch(f"{URL}{item.id}/", {"comment": "x"}, format="json").status_code == 404
    assert client.post(f"{URL}{item.id}/comments/", {"text": "x"}, format="json").status_code == 404


def test_missing_item_is_not_found(lead: StaffMember) -> None:
    assert as_(lead).get(f"{URL}{uuid4()}/").status_code == 404


def test_card(operator: StaffMember, lead: StaffMember) -> None:
    item = item_of(operator, platform="macOS", app_version="1.0", client_log="a")

    data = as_(lead).get(f"{URL}{item.id}/").data

    assert data["platform"] == "macOS" and data["appVersion"] == "1.0"
    assert data["clientLog"] == "a" and data["events"] == []
    assert data["manage"] is True and data["mine"] is False


# --- снимок ----------------------------------------------------------------------------------


def test_screenshot_is_served_safely_and_journaled(
    operator: StaffMember, lead: StaffMember
) -> None:
    item = item_of(operator, screenshot=PNG)

    response = as_(lead).get(f"{URL}{item.id}/screenshot/")

    assert response.status_code == 200
    assert response.content == PNG
    assert response["Content-Type"] == "image/png"
    assert response["Content-Security-Policy"] == "sandbox; default-src 'none'"
    assert response["Content-Disposition"] == "inline"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Cache-Control"] == "no-store"
    entry = AuditEntry.objects.filter(action=AuditAction.FEEDBACK_VIEWED).get()
    assert entry.actor_id == lead.id and entry.object_id == str(item.id)


def test_no_screenshot_is_not_found(operator: StaffMember) -> None:
    item = item_of(operator)

    assert as_(operator).get(f"{URL}{item.id}/screenshot/").status_code == 404
    assert not AuditEntry.objects.filter(action=AuditAction.FEEDBACK_VIEWED).exists()


# --- статусы ---------------------------------------------------------------------------------


def patch(staff: StaffMember, item: Feedback, **body: Any) -> Any:
    return as_(staff).patch(f"{URL}{item.id}/", body, format="json")


def test_manager_moves_status_and_history_is_kept(operator: StaffMember, lead: StaffMember) -> None:
    item = item_of(operator)

    assert patch(lead, item, status="work", priority="high", note="Смотрю").status_code == 200
    data = patch(lead, item, status="testing").data

    assert data["status"] == "testing" and data["priority"] == "high" and data["note"] == "Смотрю"
    assert [(e["kind"], e["from"], e["to"]) for e in data["events"]] == [
        ("status", "new", "work"),
        ("priority", "normal", "high"),
        ("status", "work", "testing"),
    ]
    changed = AuditEntry.objects.filter(action=AuditAction.FEEDBACK_CHANGED, actor_id=lead.id)
    assert {"status", "priority", "note"} <= set(changed.first().details["fields"])  # type: ignore[union-attr]


def test_same_status_adds_no_event(operator: StaffMember, lead: StaffMember) -> None:
    item = item_of(operator)

    data = patch(lead, item, status="new", priority="normal").data

    assert data["events"] == []


@pytest.mark.parametrize("body", [{"status": "work"}, {"priority": "high"}, {"note": "x"}])
def test_author_cannot_manage(operator: StaffMember, body: dict[str, str]) -> None:
    response = patch(operator, item_of(operator), **body)

    assert response.status_code == 403


def test_author_accepts_fix(operator: StaffMember, lead: StaffMember) -> None:
    item = item_of(operator)
    patch(lead, item, status="testing")

    data = patch(operator, item, status="done").data

    assert data["status"] == "done"


def test_author_returns_to_work_only_with_comment(operator: StaffMember, lead: StaffMember) -> None:
    item = item_of(operator)
    patch(lead, item, status="testing")

    refused = patch(operator, item, status="work")
    returned = patch(operator, item, status="work", comment="Всё ещё падает")

    assert refused.status_code == 400 and "comment" in refused.data
    assert returned.status_code == 200
    assert returned.data["events"][-1]["text"] == "Всё ещё падает"


def test_author_cannot_reject_fix(operator: StaffMember, lead: StaffMember) -> None:
    item = item_of(operator)
    patch(lead, item, status="testing")

    assert patch(operator, item, status="reject").status_code == 403


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"status": "nope"}, "status"),
        ({"priority": "nope"}, "priority"),
        ({"note": "x" * 4001}, "note"),
        ({"comment": "x" * 4001}, "comment"),
    ],
)
def test_bad_change_is_refused(
    operator: StaffMember, lead: StaffMember, body: dict[str, str], field: str
) -> None:
    response = patch(lead, item_of(operator), **body)

    assert response.status_code == 400 and field in response.data


# --- переписка и внимание ---------------------------------------------------------------------


def comment(staff: StaffMember, item: Feedback, text: str) -> Any:
    return as_(staff).post(f"{URL}{item.id}/comments/", {"text": text}, format="json")


def test_comments(operator: StaffMember, lead: StaffMember) -> None:
    item = item_of(operator)

    assert comment(lead, item, "Какой браузер?").status_code == 201
    data = comment(operator, item, "Chrome").data

    assert [(e["staff"]["id"], e["text"]) for e in data["events"]] == [
        (str(lead.id), "Какой браузер?"),
        (str(operator.id), "Chrome"),
    ]
    assert FeedbackEvent.objects.filter(kind="comment").count() == 2


@pytest.mark.parametrize("text", ["   ", "x" * 4001])
def test_bad_comment(operator: StaffMember, text: str) -> None:
    assert comment(operator, item_of(operator), text).status_code == 400


def test_attention(operator: StaffMember, lead: StaffMember) -> None:
    fixed, asked, quiet = item_of(operator), item_of(operator), item_of(operator)
    patch(lead, fixed, status="testing")
    comment(lead, asked, "Уточните экран")
    comment(operator, quiet, "Дополню")
    patch(lead, item_of(operator), status="done")

    mine = as_(operator).get(f"{URL}attention/").data
    theirs = as_(lead).get(f"{URL}attention/").data

    assert {(i["number"], i["kind"]) for i in mine["items"]} == {
        (fixed.number, "fixed"),
        (asked.number, "question"),
    }
    assert mine["badge"] == 2
    assert {i["number"] for i in theirs["items"]} == {asked.number, quiet.number}
    assert {i["kind"] for i in theirs["items"]} == {"new"}


def test_manager_own_new_item_needs_no_attention(lead: StaffMember) -> None:
    item_of(lead)

    assert as_(lead).get(f"{URL}attention/").data["badge"] == 0


# --- выключенный модуль ----------------------------------------------------------------------


@pytest.mark.parametrize("path", ["", "attention/", "{id}/", "{id}/screenshot/"])
def test_disabled_module_is_not_found(settings: Any, operator: StaffMember, path: str) -> None:
    item = item_of(operator, screenshot=JPEG)
    settings.FEEDBACK_ENABLED = False

    response = as_(operator).get(URL + path.format(id=item.id))

    assert response.status_code == 404


def test_disabled_module_still_requires_staff(settings: Any) -> None:
    settings.FEEDBACK_ENABLED = False

    assert APIClient().get(URL).status_code in (401, 403)


@pytest.mark.parametrize("flag", [True, False])
def test_me_tells_the_interface_whether_to_show_the_button(
    settings: Any, operator: StaffMember, flag: bool
) -> None:
    settings.FEEDBACK_ENABLED = flag

    assert as_(operator).get("/api/v1/me/").data["feedback"] is flag
