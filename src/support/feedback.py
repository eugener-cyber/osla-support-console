"""Замечания сотрудников о консоли: правила (#172, ADR-0016).

Кто что видит и меняет:

* разбирают все замечания руководитель и администратор («разбирающий»);
* остальные видят только свои; чужое замечание — как несуществующее;
* статусы и приоритет двигает разбирающий; автор только принимает исправленное
  или возвращает его в работу с комментарием;
* комментировать можно своё замечание или любое — разбирающему.

Всё, что прислал браузер, проверяется здесь заново: журнал браузера ещё раз очищается от почт,
длинных номеров и строк запроса, длины ограничены, тип снимка — по сигнатуре файла.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from support.models import (
    Feedback,
    FeedbackEvent,
    FeedbackKind,
    FeedbackPriority,
    FeedbackScreenshot,
    FeedbackStatus,
    StaffMember,
)
from support.models.feedback import TEXT_MAX, TEXT_MIN
from support.services.visibility import StaffRole

MANAGER_ROLES: Final = frozenset({StaffRole.LEAD, StaffRole.ADMIN})
LOG_LINES: Final = 40
LOG_LINE_MAX: Final = 300
ROUTE: Final = re.compile(r"^/[A-Za-z0-9/:_-]{0,199}$")
PLATFORM_MAX: Final = 120
VERSION_MAX: Final = 40
SCREENSHOT_MAX: Final = 900 * 1024
# Сигнатуры: JPEG начинается с FF D8 FF, PNG — с восьми байт заголовка.
_SIGNATURES: Final = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"))
_EMAIL: Final = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_QUERY: Final = re.compile(r"\?\S*")
_NUMBER: Final = re.compile(r"\d{6,}")
# Российский номер с разделителями: +7/8 и группы 3-3-2-2 (#186). Узкий формат не задевает
# даты и время; номер без разделителей ловит и ``_NUMBER``. То же правило — в capture.ts.
_PHONE: Final = re.compile(r"(?<!\d)(?:\+7|8)[ (-]*\d{3}[ )-]*\d{3}[ -]*\d{2}[ -]*\d{2}(?!\d)")


class FeedbackError(Exception):
    """Нарушено правило замечаний: ``field`` — поле формы или ``detail``."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


class NotAllowedError(FeedbackError):
    """Действие не по роли: замечание видно, но менять его так нельзя (403)."""

    def __init__(self, message: str) -> None:
        super().__init__("detail", message)


def manages(staff: StaffMember) -> bool:
    """Разбирает все замечания: руководитель и администратор."""
    return staff.role in MANAGER_ROLES


def visible(staff: StaffMember) -> Q:
    """Какие замечания видит сотрудник: разбирающий — все, остальные — свои."""
    return Q() if manages(staff) else Q(author=staff)


def scrub(line: str) -> str:
    """Строка журнала браузера без строки запроса, почт, телефонов и номеров от 6 цифр."""
    line = _QUERY.sub("?…", line)
    line = _EMAIL.sub("<email>", line)
    line = _PHONE.sub("<phone>", line)  # до номеров: иначе хвост телефона станет <num>
    return _NUMBER.sub("<num>", line)


def clean_log(raw: str) -> str:
    """Журнал браузера: не больше 40 строк по 300 символов, очищенный заново."""
    lines = raw.splitlines() if raw else []
    if len(lines) > LOG_LINES:
        raise FeedbackError("clientLog", f"Журнал браузера — не больше {LOG_LINES} строк")
    if any(len(line) > LOG_LINE_MAX for line in lines):
        raise FeedbackError("clientLog", f"Строка журнала — не длиннее {LOG_LINE_MAX} символов")
    return "\n".join(scrub(line) for line in lines)


def screenshot_type(data: bytes) -> str:
    """Тип снимка по сигнатуре: JPEG или PNG; иначе — ошибка."""
    if len(data) > SCREENSHOT_MAX:
        raise FeedbackError("screenshot", "Снимок слишком большой — отправьте без снимка")
    for signature, content_type in _SIGNATURES:
        if data.startswith(signature):
            return content_type
    raise FeedbackError("screenshot", "Снимок — только JPEG или PNG")


@dataclass(frozen=True, slots=True)
class Draft:
    """Новое замечание, как его прислал браузер."""

    kind: str
    text: str
    route: str = ""
    app_version: str = ""
    platform: str = ""
    client_log: str = ""
    screenshot: bytes | None = None


def _check(draft: Draft) -> None:
    if draft.kind not in FeedbackKind.values:
        raise FeedbackError("kind", "Неизвестный вид замечания")
    if not TEXT_MIN <= len(draft.text.strip()) <= TEXT_MAX:
        raise FeedbackError("text", f"Текст — от {TEXT_MIN} до {TEXT_MAX} символов")
    if draft.route and not ROUTE.fullmatch(draft.route):
        raise FeedbackError("route", "Неверный путь экрана")
    if len(draft.platform) > PLATFORM_MAX:
        raise FeedbackError("platform", f"Платформа — не длиннее {PLATFORM_MAX} символов")
    if len(draft.app_version) > VERSION_MAX:
        raise FeedbackError("appVersion", f"Версия — не длиннее {VERSION_MAX} символов")


def create(staff: StaffMember, draft: Draft) -> Feedback:
    """Сохранить замечание со снимком; автор — текущий сотрудник (``acting_as`` снаружи)."""
    _check(draft)
    log = clean_log(draft.client_log)
    content_type = None if draft.screenshot is None else screenshot_type(draft.screenshot)
    with transaction.atomic():
        item = Feedback(
            kind=draft.kind,
            text=draft.text.strip(),
            author=staff,
            route=draft.route,
            app_version=draft.app_version,
            platform=draft.platform,
            client_log=log,
            has_screenshot=content_type is not None,
        )
        item.save()
        if draft.screenshot is not None and content_type is not None:
            FeedbackScreenshot.objects.create(
                feedback=item, content_type=content_type, data=draft.screenshot
            )
    return item


def _comment_text(text: str | None) -> str:
    body = (text or "").strip()
    if len(body) > TEXT_MAX:
        raise FeedbackError("comment", f"Комментарий — не длиннее {TEXT_MAX} символов")
    return body


@dataclass(frozen=True, slots=True)
class Change:
    """Изменение замечания: только переданные поля (``None`` — не менять)."""

    status: str | None = None
    priority: str | None = None
    note: str | None = None
    comment: str | None = None


def change(staff: StaffMember, item: Feedback, patch: Change) -> Feedback:
    """Статус, приоритет, заметка и комментарий одним действием, с историей."""
    comment = _comment_text(patch.comment)
    manager = manages(staff)
    author = item.author_id == staff.pk
    events: list[FeedbackEvent] = []
    if patch.status is not None and patch.status != item.status:
        if patch.status not in FeedbackStatus.values:
            raise FeedbackError("status", "Неизвестный статус")
        if not manager:
            accepts = author and item.status == FeedbackStatus.TESTING
            if not (accepts and patch.status in (FeedbackStatus.DONE, FeedbackStatus.WORK)):
                raise NotAllowedError("Статус меняет руководитель или администратор")
            if patch.status == FeedbackStatus.WORK and not comment:
                raise FeedbackError("comment", "Напишите, что осталось не так")
        events.append(
            FeedbackEvent(feedback=item, kind=FeedbackEvent.Kind.STATUS, staff=staff,
                          old=item.status, new=patch.status)  # fmt: skip
        )
        item.status = patch.status
    if patch.priority is not None and patch.priority != item.priority:
        if not manager:
            raise NotAllowedError("Приоритет меняет руководитель или администратор")
        if patch.priority not in FeedbackPriority.values:
            raise FeedbackError("priority", "Неизвестный приоритет")
        events.append(
            FeedbackEvent(feedback=item, kind=FeedbackEvent.Kind.PRIORITY, staff=staff,
                          old=item.priority, new=patch.priority)  # fmt: skip
        )
        item.priority = patch.priority
    if patch.note is not None:
        if not manager:
            raise NotAllowedError("Заметку пишет руководитель или администратор")
        if len(patch.note) > TEXT_MAX:
            raise FeedbackError("note", f"Заметка — не длиннее {TEXT_MAX} символов")
        item.note = patch.note.strip()
    if comment:
        if not (manager or author):
            raise NotAllowedError("Комментировать можно своё замечание")  # pragma: no cover
        events.append(
            FeedbackEvent(feedback=item, kind=FeedbackEvent.Kind.COMMENT, staff=staff, text=comment)
        )
    with transaction.atomic():
        try:
            item.save()
        except ValidationError as error:  # pragma: no cover - поля проверены выше
            raise FeedbackError("detail", "; ".join(error.messages)) from error
        for event in events:
            event.save()
    return item


def attention(staff: StaffMember) -> list[tuple[Feedback, str]]:
    """Что ждёт сотрудника: свои «Исправлено» и вопросы к нему; разбирающему — новые."""
    found: list[tuple[Feedback, str]] = []
    own = Feedback.objects.filter(author=staff).exclude(
        status__in=[FeedbackStatus.DONE, FeedbackStatus.REJECT]
    )
    for item in own.prefetch_related("events"):
        events = list(item.events.all())
        if item.status == FeedbackStatus.TESTING:
            found.append((item, "fixed"))
        elif (
            events
            and events[-1].kind == FeedbackEvent.Kind.COMMENT
            and (events[-1].staff_id != staff.pk)
        ):
            found.append((item, "question"))
    if manages(staff):
        fresh = Feedback.objects.filter(status=FeedbackStatus.NEW).exclude(author=staff)
        found += [(item, "new") for item in fresh]
    return found
