"""Правила сделок раздела «Продажи (CRM)» (#193, ADR-0018).

Чистые функции без БД: операции над моделями — в ``support.deals``. Воронки и стадии — как в
прототипе консоли, кроме «Trial идёт» → «Подключение» (в ASU нет Trial).
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Final

WON: Final = "won"
LOST: Final = "lost"
FINAL_STAGES: Final = frozenset({WON, LOST})


class Pipeline(StrEnum):
    WORKSPACE = "workspace"
    SALES = "sales"


PIPELINE_LABELS: Final = {Pipeline.WORKSPACE: "Workspace", Pipeline.SALES: "Управляемые продажи"}

STAGES: Final[dict[Pipeline, tuple[tuple[str, str], ...]]] = {
    Pipeline.WORKSPACE: (
        ("new", "Новая заявка"),
        ("qualification", "Квалификация"),
        ("verification", "Проверка компании (ИНН)"),
        ("onboarding", "Подключение"),
        ("activated", "Активирована"),
        ("purchase", "Выбор тарифа / счёт"),
        (WON, "Оплачено"),
        (LOST, "Отказ"),
    ),
    Pipeline.SALES: (
        ("new", "Новая возможность"),
        ("qualification", "Квалификация"),
        ("demo", "Демо / пилот"),
        ("proposal", "КП / расчёт"),
        ("approval", "Согласование"),
        ("contract", "Договор и счёт"),
        (WON, "Договор подписан"),
        (LOST, "Отказ"),
    ),
}

ALL_STAGES: Final = frozenset(key for stages in STAGES.values() for key, _ in stages)


class LossReason(StrEnum):
    """Причины отказа — справочник прототипа."""

    PRODUCT = "product"
    UX = "ux"
    TECHNICAL = "technical"
    COMMERCIAL = "commercial"
    ORGANIZATIONAL = "organizational"
    MIGRATION = "migration"
    TIMING = "timing"
    TRUST = "trust"
    VERIFICATION = "verification"
    NO_NEED = "no_need"
    DUPLICATE = "duplicate"
    UNKNOWN = "unknown"


class DealRuleError(ValueError):
    """Действие со сделкой нарушает правила; текст — для сотрудника, без персональных данных."""


class DealForbiddenError(PermissionError):
    """Менеджер продаж поручает сделку другому только свою; руководитель — любую (ответ 403)."""


class DealConflictError(DealRuleError):
    """Действие противоречит текущему состоянию (ответ 409)."""


class DealClosedError(DealConflictError):
    """Сделка закрыта: переходов и правок нет (ответ 409)."""


def stage_keys(pipeline: Pipeline) -> list[str]:
    return [key for key, _ in STAGES[pipeline]]


def stage_label(pipeline: Pipeline, stage: str) -> str:
    return dict(STAGES[pipeline])[stage]


def check_open(stage: str) -> None:
    if stage in FINAL_STAGES:
        raise DealClosedError("Сделка закрыта: повторно её не открывают, заведите новую")


def check_move(pipeline: Pipeline, current: str, target: str) -> None:
    """Только вперёд; на «выиграно» — с любой открытой стадии. Отказ — через ``close``."""
    check_open(current)
    keys = stage_keys(pipeline)
    if target not in keys:
        raise DealRuleError("Нет такой стадии в воронке")
    if target == LOST:
        raise DealRuleError("Отказ оформляется с причиной и пояснением")
    if target != WON and keys.index(target) <= keys.index(current):
        raise DealRuleError("Назад по воронке нельзя: сделку двигают только вперёд")


def check_loss(reason: str, text: str) -> None:
    if reason not in LossReason.__members__.values():
        raise DealRuleError("Причина отказа — из справочника")
    if not text.strip():
        raise DealRuleError("Нужно пояснение к отказу")


_NOT_DIGIT = re.compile(r"\D")


def phone_digits(phone: str) -> str:
    """Телефон для точного поиска: только цифры, ведущая 8 у 11 цифр → 7."""
    digits = _NOT_DIGIT.sub("", phone)
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    return digits


def mask_phone(phone: str) -> str:
    """На доске и в списках: видны только две последние цифры."""
    digits = _NOT_DIGIT.sub("", phone)
    return f"*** **-{digits[-2:]}" if len(digits) >= 2 else ("***" if phone else "")


def mask_email(email: str) -> str:
    """Первая буква имени и домен: ``a***@example.ru``."""
    name, at, domain = email.partition("@")
    if not at:
        return "***" if email else ""
    return f"{name[:1]}***@{domain}"
