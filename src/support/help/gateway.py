"""Шлюз к внутреннему API ASU-S-HELP: статья справочного центра (#255).

Контракт H-1 — запрос консоли к ASU (``docs/help-sync.md``): у HELP пока есть только клиентский
API. Ответ разбирается строго. Нет ``status`` или он неизвестен — ``HelpContractError``, а не
«опубликована»: черновик не должен показаться сотрудникам.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from asu_s_sdk.connectors.asu_s.abstract import AsuAbstractConnector

from support.asu_gateway import AsuGateway, ContractError, Fields, ServiceUnavailable

GUIDES: Final = "/api/internal/v1/guides/guide/"
GUIDE: Final = GUIDES + "{id}/"
PAGE_SIZE: Final = 200
STATUSES: Final = frozenset({"DRAFT", "ACTIVE"})
BODY_MAX: Final = 64 * 1024
"""Предел текста статьи в байтах UTF-8, как у файла пакета (ADR-0017)."""
TITLE_MAX: Final = 300
CATEGORY_MAX: Final = 255


class HelpConnector(AsuAbstractConnector):  # type: ignore[misc]
    """Коннектор HELP: в SDK 0.3.19 его нет. Адрес задаёт шлюз из ``ASU_S_HELP_HOST``."""


class HelpUnavailable(ServiceUnavailable):
    """HELP не ответил или ответил ошибкой: копию не менять, повторить позже."""


class HelpContractError(ContractError):
    """Ответ HELP не совпал с ожидаемой схемой."""


@dataclass(frozen=True, slots=True)
class HelpGuide:
    """Статья HELP в том виде, в каком её хранит консоль."""

    id: UUID
    title: str
    content: str
    status: str
    category: str
    category_order: int
    tags: tuple[str, ...]
    related: tuple[str, ...]

    @property
    def published(self) -> bool:
        return self.status == "ACTIVE"


def _fields(raw: object, where: str) -> Fields:
    return Fields(HelpContractError, raw, where)


def _limited(fields: Fields, name: str, limit: int) -> str:
    value = fields.text(name)
    if len(value) > limit:
        raise HelpContractError(f"{fields.where}.{name}: длиннее {limit} символов")
    return value


def _category(fields: Fields) -> tuple[str, int]:
    """Категории может не быть (``null`` или нет поля): пустая строка и порядок 0."""
    if fields.raw.get("category") is None:
        return "", 0
    category = _fields(fields.raw["category"], "guide.category")
    order = category.raw.get("order", 0)
    if isinstance(order, bool) or not isinstance(order, int) or not 0 <= order <= 32767:
        raise HelpContractError("guide.category.order: ожидалось целое от 0 до 32767")
    return _limited(category, "name", CATEGORY_MAX).strip(), order


def _tags(fields: Fields) -> tuple[str, ...]:
    """Названия тегов без пробелов по краям, без пустых и без повторов без учёта регистра."""
    seen: dict[str, str] = {}
    for index, item in enumerate(fields.items("tags")):
        name = _limited(_fields(item, f"guide.tags[{index}]"), "name", 255).strip()
        if name:
            seen.setdefault(name.casefold(), name)
    return tuple(seen.values())


def _related(fields: Fields) -> tuple[str, ...]:
    """Исходные id связанных статей: фильтр по видимым — при чтении (ADR-0017)."""
    found = (
        str(_fields(item, f"guide.related_guides[{index}]").uuid("id"))
        for index, item in enumerate(fields.items("related_guides"))
    )
    return tuple(dict.fromkeys(found))


def parse_guide(raw: object, requested: UUID) -> HelpGuide:
    """Статья из ответа H-1; ``id`` должен совпасть с запрошенным."""
    f = _fields(raw, "guide")
    guide_id = f.uuid("id")
    if guide_id != requested:
        raise HelpContractError(f"guide.id: пришла статья {guide_id} вместо {requested}")
    status = f.text("status")
    if status not in STATUSES:
        raise HelpContractError(f"guide.status: неизвестное значение {status!r}")
    content = f.text("content")
    if len(content.encode()) > BODY_MAX:
        raise HelpContractError(f"guide.content: больше {BODY_MAX // 1024} КиБ")
    title = _limited(f, "title", TITLE_MAX).strip()
    if not title:
        raise HelpContractError("guide.title: пустой заголовок")
    category, order = _category(f)
    return HelpGuide(
        id=guide_id,
        title=title,
        content=content,
        status=status,
        category=category,
        category_order=order,
        tags=_tags(f),
        related=_related(f),
    )


def parse_row(raw: object, index: int) -> tuple[UUID, str]:
    """Строка списка H-2: ``id`` и ``status``; остальное берётся из H-1."""
    f = _fields(raw, f"guides[{index}]")
    status = f.text("status")
    if status not in STATUSES:
        raise HelpContractError(f"{f.where}.status: неизвестное значение {status!r}")
    return f.uuid("id"), status


class HelpGateway(AsuGateway):
    """Чтение статей HELP по внутреннему токену ASU."""

    service = "HELP"
    host_setting = "ASU_S_HELP_HOST"
    unavailable = HelpUnavailable

    def guide(self, guide_id: UUID) -> HelpGuide | None:
        """Статья целиком; ``None`` — HELP ответил 404 (статья удалена)."""
        raw = self._call(self._connector(HelpConnector), GUIDE.format(id=guide_id))
        return None if raw is None else parse_guide(raw, guide_id)

    def guides(self) -> Iterator[tuple[UUID, str]]:
        """Все статьи HELP постранично (H-2): ``(id, status)``. Сбой страницы — исключение."""
        connector = self._connector(HelpConnector)
        offset = 0
        while True:
            params = {"limit": PAGE_SIZE, "offset": offset, "ordering": "created_at"}
            raw = self._call(connector, GUIDES, params)
            if raw is None:
                raise HelpContractError(f"{GUIDES}: список ответил 404")
            page = _fields(raw, GUIDES)
            results = page.items("results")
            for index, item in enumerate(results):
                yield parse_row(item, offset + index)
            offset += len(results)
            if not results or page.raw.get("next") is None:
                return
