"""Автор действий в журнале — сотрудник из сессии консоли (замечание ревью #53, ADR-0003)."""

from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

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
