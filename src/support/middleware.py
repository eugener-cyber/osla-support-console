"""Middleware консоли: автор действий в журнале (замечание ревью #53, ADR-0003) и CORS
клиентского API (#305)."""

from __future__ import annotations

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_vary_headers

from support.api.authentication import session_staff
from support.audit import acting_as


class StaffActorMiddleware:
    """Весь запрос сотрудника выполняется в ``acting_as(сотрудник)``; без сессии — без автора."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        staff = session_staff(request)
        if staff is None:
            return self.get_response(request)
        with acting_as(staff):
            return self.get_response(request)


class ClientCorsMiddleware:
    """CORS только для клиентского API: чат вызывает приложение OSLA с другого адреса (#305).

    Доступ — по JWT в ``Authorization``, поэтому ``Allow-Credentials`` не отдаётся: с ним чужая
    страница могла бы пользоваться кукой сотрудника.
    """

    PREFIX = "/api/v1/client/"
    # Сколько браузер помнит разрешение и не повторяет preflight, с.
    MAX_AGE_SECONDS = 600

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not request.path.startswith(self.PREFIX):
            return self.get_response(request)
        origin = request.headers.get("Origin", "")
        allowed = origin in settings.CORS_ALLOWED_ORIGINS
        preflight = request.method == "OPTIONS" and (
            "Access-Control-Request-Method" in request.headers
        )
        if allowed and preflight:
            response = HttpResponse(status=204)
            response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            response["Access-Control-Max-Age"] = str(self.MAX_AGE_SECONDS)
        else:
            response = self.get_response(request)
        if allowed:
            response["Access-Control-Allow-Origin"] = origin
        patch_vary_headers(response, ["Origin"])
        return response
