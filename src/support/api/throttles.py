"""Лимиты частоты (решения Архитектора 20.12.2026, #148).

Счётчики живут в Redis из ``CACHES``: без Redis лимит не проверить, и запрос падает, как у
приёма заявок с сайта. Режима «без лимита при сбое» нет (docs/deploy.md). Считаются все
запросы, дошедшие до проверки, в том числе отклонённые потом с 400.
"""

from __future__ import annotations

from typing import Any

from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView


class StaffLoginThrottle(SimpleRateThrottle):
    """Начало входа и возврат от Яндекса — 20 запросов в минуту с одного адреса, вместе.

    Адрес — ``get_ident``: за ingress его даёт ``X-Forwarded-For`` при ``NUM_PROXIES`` по
    числу доверенных прокси. При 0 за ingress лимит общий на всю службу (docs/deploy.md).
    Проверяется вручную в начале view: превышение — редирект на страницу входа, без журнала
    и сессии.
    """

    scope = "staff_login"
    rate = "20/min"

    def get_cache_key(self, request: Request, view: APIView) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class ClientTicketThrottle(SimpleRateThrottle):
    """Новые обращения клиента — 20 в час на пользователя OSLA (по всем его компаниям)."""

    scope = "client_tickets"
    rate = "20/hour"

    def get_cache_key(self, request: Request, view: APIView) -> str:
        client = request.client_user  # type: ignore[attr-defined]
        return self.cache_format % {"scope": self.scope, "ident": client.pk}


class ContactMessageThrottle(SimpleRateThrottle):
    """«Написать пользователю» — 30 писем в час на сотрудника."""

    scope = "contact_messages"
    rate = "30/hour"

    def get_cache_key(self, request: Request, view: APIView) -> str:
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


def post_only(request: Request, throttle: type[SimpleRateThrottle]) -> list[Any]:
    """Лимит только на создание: списки читаются без счёта."""
    return [throttle()] if request.method == "POST" else []
