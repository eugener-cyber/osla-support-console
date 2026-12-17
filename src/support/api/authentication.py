"""Аутентификация staff API сессией консоли (ADR-0002)."""

from __future__ import annotations

from typing import Final

from django.conf import settings
from django.http import HttpRequest
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import BaseAuthentication, CSRFCheck
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request

from support.models import StaffMember

SESSION_STAFF_KEY: Final = "staff_id"


def session_staff(request: HttpRequest) -> StaffMember | None:
    """Действующий сотрудник из сессии; заблокированный — ``None`` (проверка на каждом запросе)."""
    session = getattr(request, "session", None)
    staff_id = session.get(SESSION_STAFF_KEY) if session is not None else None
    if not staff_id:
        return None
    return StaffMember.objects.filter(id=staff_id, is_blocked=False).first()


class StaffSessionAuthentication(BaseAuthentication):
    """Сотрудник из сессии консоли; изменяющие запросы — только с CSRF-токеном.

    Как ``SessionAuthentication`` DRF: ``APIView`` снимает CSRF-проверку, и без неё сессия на
    куке открыта подделке запросов. JWT ASU этот класс не принимает: в staff API он даёт 401.
    """

    def authenticate(self, request: Request) -> tuple[StaffMember, None] | None:
        staff = session_staff(request._request)
        if staff is None:
            return None
        # Тот же приём, что в SessionAuthentication.enforce_csrf DRF.
        check = CSRFCheck(lambda _request: None)  # type: ignore[arg-type]
        check.process_request(request._request)
        reason = check.process_view(request._request, None, (), {})  # type: ignore[arg-type]
        if reason:
            raise PermissionDenied(f"CSRF: {reason}")
        return staff, None

    def authenticate_header(self, request: Request) -> str:
        # Есть заголовок — значит, без сессии DRF ответит 401, а не 403.
        return 'Session realm="osla-console"'


class StaffSessionScheme(OpenApiAuthenticationExtension):  # type: ignore[no-untyped-call]
    """Схема OpenAPI для сессии консоли: кука ``osla_console_session``."""

    target_class = "support.api.authentication.StaffSessionAuthentication"
    name = "consoleSession"

    def get_security_definition(self, auto_schema: object) -> dict[str, str]:
        return {"type": "apiKey", "in": "cookie", "name": settings.SESSION_COOKIE_NAME}
