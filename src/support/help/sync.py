"""Копия статьи HELP: одна операция «перечитать статью из HELP» (#255, ADR-0007, ADR-0017).

Её вызывают обработчик события ``HELP_GUIDE_CHANGED`` и сверка ``help_sync``. Событие тонкое:
порядок и повторы не важны, записывается последнее прочитанное состояние. Снятая с публикации
или удалённая статья не удаляется, а скрывается (``removed_at``); вернувшаяся — снова видна.
"""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from support.help.gateway import HelpGateway, HelpGuide
from support.kb import normalize
from support.locks import advisory_lock
from support.models import KbArticle, KbSource


class HelpNotConfigured(RuntimeError):
    """Не задан ``ASU_S_HELP_HOST``: событие получает ошибку и ждёт ``webhook_retry``."""

    def __init__(self) -> None:
        super().__init__("ASU_S_HELP_HOST не задан: событие HELP не обработано")


class Result(StrEnum):
    SAVED = "saved"
    REMOVED = "removed"
    ABSENT = "absent"
    """В HELP статьи нет или она не опубликована, а в копии её и не было."""


def require_configured() -> None:
    """Проверить адрес HELP до транзакции и блокировки: без него запрос не уйдёт."""
    if not settings.ASU_S_HELP_HOST:
        raise HelpNotConfigured


def search_text(guide: HelpGuide) -> str:
    """Поиск по статье HELP: заголовок, категория и теги (план #255, R10)."""
    return normalize(" ".join([guide.title, guide.category, *guide.tags]).strip())


def _save(guide: HelpGuide) -> None:
    KbArticle.objects.update_or_create(
        id=str(guide.id),
        defaults={
            "source": KbSource.HELP,
            "number": None,
            "title": guide.title,
            "type": "",
            "module": "",
            "path": "",
            "category": guide.category,
            "category_order": guide.category_order,
            "tags": list(guide.tags),
            "roles": [],
            "keywords": [],
            "questions": [],
            "related": list(guide.related),
            "review_flags": [],
            "body": guide.content,
            "search_text": search_text(guide),
            "imported_at": timezone.now(),
            "removed_at": None,
        },
    )


def refresh_guide(guide_id: UUID, *, gateway: HelpGateway) -> Result:
    """Перечитать статью из HELP и записать в копию; ошибка HELP — исключение, копия не меняется.

    Вызывающий отвечает за ``require_configured()``; транзакция — своя или вызывающего.
    """
    with transaction.atomic():
        advisory_lock("help", guide_id)
        guide = gateway.guide(guide_id)
        if guide is not None and guide.published:
            _save(guide)
            return Result.SAVED
        hidden = KbArticle.objects.filter(
            id=str(guide_id), source=KbSource.HELP, removed_at__isnull=True
        ).update(removed_at=timezone.now())
        exists = KbArticle.objects.filter(id=str(guide_id), source=KbSource.HELP).exists()
        return Result.REMOVED if hidden or exists else Result.ABSENT
