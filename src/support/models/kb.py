"""Статьи базы знаний: инструкции по продукту OSLA для сотрудников поддержки (ADR-0017)."""

from __future__ import annotations

from django.db import models


class KbArticle(models.Model):
    """Статья из пакета. Только чтение в консоли; загружается командой ``import_kb``.

    Персональных данных нет, поэтому изменения не журналируются построчно: в журнал пишется
    сам импорт пакета (``kb_imported``).
    """

    id = models.CharField("Номер", max_length=16, primary_key=True)
    number = models.PositiveIntegerField("Порядковый номер", unique=True)
    title = models.CharField("Заголовок", max_length=300)
    type = models.CharField("Тип", max_length=100)
    module = models.CharField("Модуль", max_length=100)
    path = models.CharField("Где в системе", max_length=500)
    roles = models.JSONField("Роли", default=list)
    keywords = models.JSONField("Ключевые слова", default=list)
    questions = models.JSONField("Как спрашивают", default=list)
    related = models.JSONField("Похожие статьи", default=list)
    review_flags = models.JSONField("Пометки на доработку", default=list)
    body = models.TextField("Текст")
    search_text = models.TextField("Текст для поиска")
    imported_at = models.DateTimeField("Загружена")

    class Meta:
        verbose_name = "Статья базы знаний"
        verbose_name_plural = "Статьи базы знаний"
        ordering = ("number",)
