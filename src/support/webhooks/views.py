"""Точка приёма вебхуков SDK — без хранения системного токена ASU.

Представление SDK (``WebhookEventView``) сохраняет в ``WebhookEvent.headers`` все заголовки
запроса, включая ``Authorization: Token …``. Этот токен — зашифрованный общий ``SECRET_KEY`` без
срока действия, то есть системный доступ ко всей ASU. Поэтому консоль принимает вебхуки своим
представлением: то же поведение, но заголовки с учётными данными не сохраняются (ADR-0008).
"""

from __future__ import annotations

from typing import Any

from asu_s_sdk.django.webhooks.api.v1.views.event import WebhookEventView
from asu_s_sdk.utils.rest_framework.auth.authentication import AsuInternalTokenAuthentication
from cryptography.fernet import InvalidToken
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

# Заголовки с учётными данными: в базу не попадают ни в каком регистре.
SECRET_HEADERS = frozenset({"authorization", "cookie", "proxy-authorization", "x-api-key"})


class InternalTokenAuthentication(AsuInternalTokenAuthentication):  # type: ignore[misc]
    """Внутренний токен ASU. Нет токена или он не расшифровывается — 401 (в SDK — 403 и 500)."""

    def authenticate(self, request: Request) -> Any:
        try:
            return super().authenticate(request)
        except InvalidToken:
            raise AuthenticationFailed("Неверный внутренний токен") from None

    def authenticate_header(self, request: Request) -> str:
        # Без WWW-Authenticate DRF превращает отказ во входе в 403.
        return "Token"


class SafeWebhookEventView(WebhookEventView):  # type: ignore[misc]
    """``POST /api/internal/v1/webhooks/events/``: сохраняет событие и ставит обработку в Celery."""

    authentication_classes = [InternalTokenAuthentication]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)  # аутентификация — до очистки заголовков
        django_request = request._request
        meta = django_request.META
        for key in [k for k in meta if k.startswith("HTTP_")]:
            if key[5:].replace("_", "-").lower() in SECRET_HEADERS:
                del meta[key]
        # request.headers — cached_property над META: если его уже прочитали, кеш содержит токен.
        django_request.__dict__.pop("headers", None)
