"""Приём заявок с сайта osla.ru от сервера сайта по сервисному токену (ADR-0015, #118).

Точка только создаёт заявку и ничего не читает. Вызывает её сервер сайта, а не браузер
посетителя: CORS, сессий и CSRF нет. Тело запроса и заголовки консоль не сохраняет.
"""

from __future__ import annotations

import hmac
import json
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed, ParseError, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from support import applications as ops
from support.audit import SYSTEM, acting_as, record
from support.models import AuditAction
from support.services.applications import ApplicationRuleError, ApplicationSource

MAX_BODY_BYTES = 16 * 1024


class SiteToken:
    """Вошедший «сервер сайта»: номер токена из настройки, сам токен не хранится."""

    is_authenticated = True

    def __init__(self, index: int) -> None:
        self.index = index


class SiteTokenAuthentication(BaseAuthentication):
    """``Authorization: Bearer <токен>``; сравнение побайтно со всеми токенами, без раннего выхода."""

    def authenticate(self, request: Request) -> tuple[SiteToken, int]:
        header = request._request.META.get("HTTP_AUTHORIZATION", "")
        scheme, _, given = header.partition(" ")
        if scheme != "Bearer" or not given:
            raise AuthenticationFailed("Нужен сервисный токен сайта")
        # Байты, а не строки: compare_digest падает на не-ASCII строке, а это 500 вместо 401.
        given_bytes = given.encode()
        matches = [
            hmac.compare_digest(given_bytes, token.encode())
            for token in settings.SITE_INTAKE_TOKENS
        ]
        if not any(matches):
            raise AuthenticationFailed("Нужен сервисный токен сайта")
        index = matches.index(True)
        return SiteToken(index), index

    def authenticate_header(self, request: Request) -> str:
        return "Bearer"


class IsSiteServer(BasePermission):
    """Только сервер сайта: права сотрудников консоли здесь не действуют."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        return isinstance(request.user, SiteToken)


class SiteIntakeThrottle(SimpleRateThrottle):
    """30 заявок в минуту на токен — на случай его утечки; от спама защищается сам сайт.

    Ключ — номер токена, а не IP: за ингрессом IP — адрес прокси. Запрос с неверным токеном
    получает 401 до этой проверки и в счёт не идёт: подобрать токен от 32 символов нельзя.
    """

    scope = "site_intake"
    rate = "30/min"

    def get_cache_key(self, request: Request, view: APIView) -> str:
        return f"throttle_site_intake_{request.auth}"


def _text(max_length: int, **kwargs: Any) -> serializers.CharField:
    # Свои сообщения: стандартные тексты DRF могут повторять присланное значение.
    messages: dict[str, Any] = {
        "invalid": "Ожидается строка",
        "blank": "Поле не заполнено",
        "required": "Обязательное поле",
        "null": "Поле не заполнено",
        "max_length": f"Не длиннее {max_length} символов",
    }
    return serializers.CharField(max_length=max_length, error_messages=messages, **kwargs)


class SiteApplicationSerializer(serializers.Serializer[Any]):
    organization = _text(255)
    inn = _text(20)
    contactName = _text(150)
    contactPhone = _text(32, required=False, allow_blank=True)
    contactEmail = serializers.EmailField(
        max_length=254, required=False, allow_blank=True,
        error_messages={"invalid": "Неверный адрес почты", "max_length": "Не длиннее 254 символов"},
    )  # fmt: skip
    services = _text(2000, required=False, allow_blank=True)
    consentVersion = _text(32)
    consentAt = serializers.DateTimeField(
        error_messages={"invalid": "Ожидается дата и время ISO 8601", "required": "Обязательное поле",
                        "null": "Поле не заполнено"},
    )  # fmt: skip
    siteRequestId = _text(64)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        extra = sorted(set(self.initial_data) - set(self.fields))
        if extra:
            raise ValidationError({name: "Неизвестное поле" for name in extra})
        return attrs


# Поля модели → поля запроса: ошибки full_clean называют поля так, как их прислал сайт.
_FIELDS = {
    "organization": "organization",
    "inn": "inn",
    "contact_name": "contactName",
    "contact_phone": "contactPhone",
    "contact_email": "contactEmail",
    "services": "services",
    "consent_version": "consentVersion",
    "consent_at": "consentAt",
}


def _body(request: Request) -> Any:
    """JSON тела не больше ``MAX_BODY_BYTES``: длина проверяется до чтения, читается лимит + 1."""
    declared = request._request.META.get("CONTENT_LENGTH") or "0"
    if not (declared.isascii() and declared.isdigit()):  # «²».isdigit() — тоже True
        raise ParseError("Неверная длина тела")
    if int(declared) > MAX_BODY_BYTES:
        raise TooLarge
    raw = request._request.read(MAX_BODY_BYTES + 1)
    if len(raw) > MAX_BODY_BYTES:
        raise TooLarge
    try:
        return json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ParseError("Тело — не JSON") from None
    except RecursionError:
        # «[[[[…» укладывается в 16 КиБ, но json.loads не справляется с такой глубиной.
        raise ParseError("Слишком глубокая вложенность JSON") from None


class TooLarge(Exception):
    """Тело больше лимита: ответ 413."""


class SiteApplicationsView(APIView):
    """``POST /api/intake/v1/applications/``: заявка с сайта; ответ — только номер."""

    authentication_classes = [SiteTokenAuthentication]
    permission_classes = [IsSiteServer]
    throttle_classes = [SiteIntakeThrottle]
    parser_classes: list[type] = []

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        if not settings.SITE_INTAKE_TOKENS:
            raise Http404  # приём выключен: точки как будто нет
        super().initial(request, *args, **kwargs)

    # Не в схеме API консоли: она только для /api/v1/, как и у вебхуков. Формат точки — в записке
    # для разработчика сайта (docs/site-intake.md).
    @extend_schema(exclude=True)
    def post(self, request: Request) -> Response:
        try:
            payload = _body(request)
        except TooLarge:
            return Response(
                {"detail": f"Тело больше {MAX_BODY_BYTES} байт"},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )
        if not isinstance(payload, dict):
            raise ValidationError({"detail": "Ожидается JSON-объект"})
        body = SiteApplicationSerializer(data=payload)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        new = ops.NewApplication(
            source=ApplicationSource.SITE,
            received_at=timezone.now(),  # сайт может передать заявку с задержкой
            organization=data["organization"],
            inn=data["inn"],
            contact_name=data["contactName"],
            contact_phone=data.get("contactPhone", ""),
            contact_email=data.get("contactEmail", ""),
            services=data.get("services", ""),
            consent_version=data["consentVersion"],
            consent_at=data["consentAt"],
            site_request_id=data["siteRequestId"],
        )
        try:
            with transaction.atomic():
                intake = ops.receive_site_application(new)
                app = intake.application
                if intake.created:
                    with acting_as(SYSTEM):
                        record(
                            AuditAction.APPLICATION_CHANGED,
                            object_type="support.application",
                            object_id=str(app.id),
                            details={"number": app.number, "action": "created", "source": "site",
                                     "assignee": str(app.assignee_id) if app.assignee_id else None},
                        )  # fmt: skip
        except ApplicationRuleError as error:
            raise ValidationError({"detail": str(error)}) from None
        except DjangoValidationError as error:
            raise ValidationError({
                _FIELDS.get(name, "detail"): [str(message) for message in messages]
                for name, messages in error.message_dict.items()
            }) from None  # fmt: skip
        return Response({"number": app.number}, status=status.HTTP_201_CREATED)
