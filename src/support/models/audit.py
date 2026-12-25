"""Журнал доступа консоли: только добавление, цепочка хешей (ТЗ «Безопасность», ADR-0003).

В хеш входит каждая колонка, кроме самих ``seq``, ``prev_hash`` и ``hash``: запись для хеша
строит один метод ``chain_record()`` — и при записи, и при проверке. В записях только
идентификаторы и метаданные, без персональных данных и содержимого объектов клиентов.
"""

from __future__ import annotations

import unicodedata
from datetime import UTC, datetime
from typing import Any, NoReturn

from django.db import models

from support.services.audit_chain import ChainEntry, JsonValue

# Колонки, которые описывают саму цепочку и в запись не входят.
CHAIN_COLUMNS = frozenset({"seq", "prev_hash", "hash"})


class AuditAction(models.TextChoices):
    COMPANY_VIEWED = "company_viewed", "Просмотр данных компании"
    PORTFOLIO_VIEWED = "portfolio_viewed", "Просмотр портфеля"
    EXPORT = "export", "Выгрузка"
    ASSIGNMENT_CHANGED = "assignment_changed", "Смена закрепления"
    SUBSTITUTION_CHANGED = "substitution_changed", "Замещение"
    ESCALATION_CHANGED = "escalation_changed", "Эскалация"
    STAFF_CHANGED = "staff_changed", "Сотрудник"
    EVENT_RETRIED = "event_retried", "Повторная обработка события"
    TICKET_QUEUE_VIEWED = "ticket_queue_viewed", "Просмотр очереди обращений"
    TICKET_VIEWED = "ticket_viewed", "Просмотр обращения"
    TICKET_CHANGED = "ticket_changed", "Изменение обращения"
    TICKET_REPLIED = "ticket_replied", "Ответ на обращение"
    TICKET_BULK_CHANGED = "ticket_bulk_changed", "Групповое изменение обращений"
    CONTACTS_VIEWED = "contacts_viewed", "Просмотр контактов компании"
    FEED_VIEWED = "feed_viewed", "Просмотр ленты пользователя"
    DASHBOARD_VIEWED = "dashboard_viewed", "Просмотр дашборда"
    CONTACT_ADDED = "contact_added", "Контакт или заметка"
    COMPANY_STAGE_CHANGED = "company_stage_changed", "Отметка этапа компании"
    STAFF_LOGIN = "staff_login", "Вход сотрудника"
    STAFF_LOGIN_DENIED = "staff_login_denied", "Отказ во входе"
    NETWORK_DENIED = "network_denied", "Запрос не из сети OSLA"
    STAFF_LOGOUT = "staff_logout", "Выход сотрудника"
    STAFF_BOUND = "staff_bound", "Привязка аккаунта Яндекса"
    STAFF_BLOCKED_BY_360 = "staff_blocked_by_360", "Блокировка по Яндекс 360"
    APPLICATIONS_VIEWED = "applications_viewed", "Просмотр списка заявок"
    APPLICATION_VIEWED = "application_viewed", "Просмотр заявки"
    APPLICATION_CHANGED = "application_changed", "Изменение заявки"
    APPLICATIONS_DELETED = "applications_deleted", "Удаление заявок по сроку"
    APPLICATION_LINKED = "application_linked", "Связь заявки с компанией"
    AUDIT_VIEWED = "audit_viewed", "Просмотр журнала доступа"
    WORK_HOURS_CHANGED = "work_hours_changed", "Смена рабочих часов"
    FEEDBACK_CHANGED = "feedback_changed", "Замечание о SupDesk"
    FEEDBACK_VIEWED = "feedback_viewed", "Просмотр снимка замечания"
    KB_IMPORTED = "kb_imported", "Загрузка статей базы знаний"
    KB_SYNCED = "kb_synced", "Сверка базы знаний со справочным центром"
    MODULE_TOGGLED = "module_toggled", "Включение или выключение модуля SupDesk"
    DEALS_VIEWED = "deals_viewed", "Просмотр списка сделок"
    DEAL_VIEWED = "deal_viewed", "Просмотр сделки"
    DEAL_CONTACT_VIEWED = "deal_contact_viewed", "Просмотр контакта сделки"
    DEAL_CHANGED = "deal_changed", "Изменение сделки"
    DEALS_ANONYMIZED = "deals_anonymized", "Обезличивание сделок по сроку"
    DEAL_COMPANY_MATCHED = "deal_company_matched", "Подсказка компании по ИНН сделки"
    SECTION_CHANGED = "section_changed", "Справочник разделов продукта"
    PROBLEM_CHANGED = "problem_changed", "Проблема продукта"
    PROBLEM_VIEWED = "problem_viewed", "Просмотр проблемы продукта"
    INCIDENT_CHANGED = "incident_changed", "Инцидент SEV"
    INCIDENT_VIEWED = "incident_viewed", "Просмотр инцидента SEV"
    TICKET_ROUTING_CHANGED = "ticket_routing_changed", "Смена правил очередей"
    MACRO_CHANGED = "macro_changed", "Макрос"


class AuditBypassError(RuntimeError):
    """Попытка изменить журнал или журналируемые данные в обход журнала."""


class AppendOnlyQuerySet(models.QuerySet["AuditEntry"]):
    def update(self, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Журнал нельзя изменять")

    def delete(self) -> NoReturn:
        raise AuditBypassError("Журнал нельзя удалять")

    def bulk_update(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Журнал нельзя изменять")

    def bulk_create(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Записи журнала добавляет только support.audit.record()")


def normalize(value: JsonValue) -> JsonValue:
    """Строки на любой глубине — в NFC: одинаковый на вид текст даёт одинаковый хеш."""
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, dict):
        return {unicodedata.normalize("NFC", k): normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize(item) for item in value]
    return value


def iso_utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


class AuditEntry(models.Model):
    seq = models.BigIntegerField("Номер", primary_key=True)
    prev_hash = models.CharField("Хеш предыдущей", max_length=64)
    hash = models.CharField("Хеш", max_length=64, unique=True)
    occurred_at = models.DateTimeField("Когда")
    actor_id = models.UUIDField("Сотрудник", null=True, blank=True, help_text="Пусто — система")
    actor_role = models.CharField("Роль", max_length=16)
    action = models.CharField("Действие", max_length=32, choices=AuditAction.choices)
    company_id = models.UUIDField("Компания Core", null=True, blank=True, db_index=True)
    object_type = models.CharField("Тип объекта", max_length=64, blank=True)
    object_id = models.CharField("Объект", max_length=64, blank=True)
    details = models.JSONField("Подробности", default=dict, blank=True)

    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        verbose_name = "Запись журнала доступа"
        verbose_name_plural = "Журнал доступа"
        base_manager_name = "objects"
        constraints = [
            models.CheckConstraint(condition=models.Q(seq__gte=1), name="audit_seq_positive"),
            models.CheckConstraint(
                condition=models.Q(prev_hash__regex=r"^[0-9a-f]{64}$")
                & models.Q(hash__regex=r"^[0-9a-f]{64}$"),
                name="audit_hashes_are_sha256",
            ),
        ]

    def chain_record(self) -> dict[str, JsonValue]:
        """Всё, что хешируется: каждая колонка, кроме колонок цепочки."""
        return {
            "occurred_at": iso_utc(self.occurred_at),
            "actor_id": str(self.actor_id) if self.actor_id else None,
            "actor_role": normalize(self.actor_role),
            "action": normalize(self.action),
            "company_id": str(self.company_id) if self.company_id else None,
            "object_type": normalize(self.object_type),
            "object_id": normalize(self.object_id),
            "details": normalize(self.details),
        }

    def chain_entry(self) -> ChainEntry:
        return ChainEntry(self.seq, self.prev_hash, self.hash, self.chain_record())

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise AuditBypassError("Запись журнала нельзя изменить")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise AuditBypassError("Запись журнала нельзя удалить")
