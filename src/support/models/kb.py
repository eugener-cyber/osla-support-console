"""Статьи базы знаний: инструкции по продукту OSLA для сотрудников поддержки (ADR-0017)."""

from __future__ import annotations

from django.db import models


class KbSource(models.TextChoices):
    """Откуда статья: zip-пакет или справочный центр ASU (#255). Показывается один источник."""

    PACKAGE = "package", "Пакет"
    HELP = "help", "Справочный центр ASU"


class KbArticle(models.Model):
    """Статья базы знаний. Только чтение в консоли.

    У пакета (``import_kb``) номер ``OSLA-KB-NNN``; у справочного центра (#255) — UUID статьи HELP
    в нижнем регистре, номера нет. Какой источник видят сотрудники, задаёт ``KB_SOURCE``.

    Персональных данных нет, поэтому изменения не журналируются построчно: в журнал пишется
    сам импорт пакета (``kb_imported``).
    """

    id = models.CharField("Номер", max_length=40, primary_key=True)
    source = models.CharField(
        "Источник", max_length=16, choices=KbSource.choices, default=KbSource.PACKAGE
    )
    number = models.PositiveIntegerField("Порядковый номер", null=True, blank=True)
    title = models.CharField("Заголовок", max_length=300)
    type = models.CharField("Тип", max_length=100)
    module = models.CharField("Модуль", max_length=100)
    path = models.CharField("Где в системе", max_length=500)
    category = models.CharField("Категория справочного центра", max_length=255, blank=True)
    category_order = models.PositiveSmallIntegerField("Порядок категории", default=0)
    module_order = models.PositiveSmallIntegerField(
        "Порядок модуля",
        default=0,
        help_text="Место модуля статьи пакета в списке: из sections.json пакета (#298); 0 — не задан",
    )
    tags = models.JSONField("Теги справочного центра", default=list)
    roles = models.JSONField("Роли", default=list)
    keywords = models.JSONField("Ключевые слова", default=list)
    questions = models.JSONField("Как спрашивают", default=list)
    related = models.JSONField("Похожие статьи", default=list)
    review_flags = models.JSONField("Пометки на доработку", default=list)
    body = models.TextField("Текст")
    search_text = models.TextField("Текст для поиска")
    imported_at = models.DateTimeField("Загружена")
    removed_at = models.DateTimeField(
        "Снята с публикации", null=True, blank=True, help_text="Скрыта: удалена или черновик в HELP"
    )
    replaced_by = models.CharField(
        "Заменена статьёй",
        max_length=40,
        blank=True,
        default="",
        help_text="Номер основной статьи: дубль скрыт, его адрес открывает основную (#290)",
    )

    class Meta:
        verbose_name = "Статья базы знаний"
        verbose_name_plural = "Статьи базы знаний"
        ordering = ("number",)
        constraints = [
            # Номер — только у статей пакета; у справочного центра его нет.
            models.UniqueConstraint(
                fields=["number"],
                condition=models.Q(number__isnull=False),
                name="kbarticle_number_unique",
            ),
            # Статья не заменяет сама себя (#290).
            models.CheckConstraint(
                condition=~models.Q(replaced_by=models.F("id")),
                name="kbarticle_not_replaced_by_self",
            ),
        ]
        indexes = [models.Index(fields=["source", "removed_at"], name="kbarticle_visible")]


class KbImage(models.Model):
    """Снимок экрана из пакета статей (#263). Хранится в базе: объём — единицы мегабайт.

    Имя — путь в пакете, ``img/<имя>``. Снимки, которых нет в новом пакете, не удаляются.
    """

    name = models.CharField("Имя в пакете", max_length=100, primary_key=True)
    content = models.BinaryField("Содержимое")
    content_type = models.CharField("Тип", max_length=20)
    size = models.PositiveIntegerField("Размер, байт")
    sha256 = models.CharField("SHA-256 содержимого", max_length=64)
    imported_at = models.DateTimeField("Загружен")

    class Meta:
        verbose_name = "Снимок базы знаний"
        verbose_name_plural = "Снимки базы знаний"
