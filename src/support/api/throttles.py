"""Лимиты частоты (решения Архитектора 20.12.2026, #148).

Счётчики живут в Redis из ``CACHES``: без Redis лимит не проверить, и запрос падает, как у
приёма заявок с сайта. Режима «без лимита при сбое» нет (docs/deploy.md). Считаются все
запросы, дошедшие до проверки, в том числе отклонённые потом с 400. Пороги — в настройках
(``DEFAULT_THROTTLE_RATES``), порог входа задаётся ``STAFF_LOGIN_RATE`` (docs/deploy.md).
"""

from __future__ import annotations

from typing import Any

from rest_framework.request import Request
from rest_framework.settings import api_settings
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView


class _SettingsRate(SimpleRateThrottle):
    """Порог из ``REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]`` в момент запроса (#151).

    ``SimpleRateThrottle.THROTTLE_RATES`` вычисляется при импорте и подмену настроек не видит.
    """

    def get_rate(self) -> str | None:
        # Значения — строки «20/min» из настроек; в заглушках типов DRF они числа.
        return str(api_settings.DEFAULT_THROTTLE_RATES[str(self.scope)])


class StaffLoginThrottle(_SettingsRate):
    """Начало входа и возврат от Яндекса — вместе, с одного адреса (по умолчанию 20 в минуту).

    Адрес — ``get_ident``: за ingress его даёт ``X-Forwarded-For`` при ``NUM_PROXIES`` по
    числу доверенных прокси. При 0 за ingress лимит общий на всю службу (docs/deploy.md).
    Проверяется вручную в начале view: превышение — редирект на страницу входа, без журнала
    и сессии.
    """

    scope = "staff_login"

    def get_cache_key(self, request: Request, view: APIView) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class ClientTicketThrottle(_SettingsRate):
    """Новые обращения клиента — 20 в час на пользователя OSLA (по всем его компаниям)."""

    scope = "client_tickets"

    def get_cache_key(self, request: Request, view: APIView) -> str:
        client = request.client_user  # type: ignore[attr-defined]
        return self.cache_format % {"scope": self.scope, "ident": client.pk}


class ContactMessageThrottle(_SettingsRate):
    """«Написать пользователю» — 30 писем в час на сотрудника."""

    scope = "contact_messages"

    def get_cache_key(self, request: Request, view: APIView) -> str:
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class DealCompanyMatchThrottle(_SettingsRate):
    """Подсказка компании по ИНН сделки — 30 в час на сотрудника (#193, ADR-0018)."""

    scope = "deal_company_match"

    def get_cache_key(self, request: Request, view: APIView) -> str:
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


def post_only(request: Request, throttle: type[SimpleRateThrottle]) -> list[Any]:
    """Лимит только на создание: списки читаются без счёта."""
    return [throttle()] if request.method == "POST" else []
