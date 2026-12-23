"""Копия статьи HELP: одна операция «перечитать статью из HELP» (#255, ADR-0007, ADR-0017).

Её вызывают обработчик события ``HELP_GUIDE_CHANGED`` и сверка ``help_sync``. Событие тонкое:
порядок и повторы не важны, записывается последнее прочитанное состояние. Снятая с публикации
или удалённая статья не удаляется, а скрывается (``removed_at``); вернувшаяся — снова видна.
"""

from __future__ import annotations

from collections import Counter
from enum import StrEnum
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from support.audit import SYSTEM, acting_as, record
from support.help.gateway import HelpContractError, HelpGateway, HelpGuide, HelpUnavailable
from support.kb import normalize
from support.locks import advisory_lock
from support.models import AuditAction, KbArticle, KbSource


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


def _refresh_named(guide_id: UUID, gateway: HelpGateway) -> Result:
    """``refresh_guide`` для сверки: в ошибке — id статьи, на которой сверка прервалась."""
    try:
        return refresh_guide(guide_id, gateway=gateway)
    except (HelpContractError, HelpUnavailable) as error:
        raise type(error)(f"статья {guide_id}: {error}") from error


def sync_all(gateway: HelpGateway) -> Counter[Result]:
    """Сверка копии со списком HELP (ADR-0007): каждая статья списка перечитывается через H-1.

    Статьи копии, которых нет в списке, перечитываются по одной и скрываются, только если
    H-1 подтвердил 404 или черновик. Сбой страницы списка — исключение до этого шага: ничего
    не скрывается, а уже перечитанные статьи остаются обновлёнными. Запись ``kb_synced`` — только
    у завершённой сверки.
    """
    require_configured()
    done: Counter[Result] = Counter()
    seen: set[str] = set()
    kept = KbArticle.objects.filter(source=KbSource.HELP, removed_at__isnull=True)
    for guide_id, status in gateway.guides():
        if str(guide_id) in seen:
            continue
        seen.add(str(guide_id))
        if status != "ACTIVE" and not kept.filter(id=str(guide_id)).exists():
            done[Result.ABSENT] += 1  # черновик, которого в видимой копии нет: читать незачем
            continue
        done[_refresh_named(guide_id, gateway)] += 1
    for missing in kept.exclude(id__in=seen).values_list("id", flat=True):
        done[_refresh_named(UUID(missing), gateway)] += 1
    visible = KbArticle.objects.filter(source=KbSource.HELP, removed_at__isnull=True).count()
    with acting_as(SYSTEM):
        record(
            AuditAction.KB_SYNCED,
            details={
                "saved": done[Result.SAVED],
                "removed": done[Result.REMOVED],
                "absent": done[Result.ABSENT],
                "visible": visible,
            },
        )
    return done
